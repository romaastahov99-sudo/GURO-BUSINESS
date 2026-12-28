"""Обнаружение аномалий. Ничего не банит автоматически: подозрение попадает в очередь проверки (flags)."""
from guro_game_data import FLAG_BIG_GAIN, FLAG_DEDUP_SECONDS, FLAG_RATE_COUNT, GAIN_RULE_PREFIXES

RISKS = ("low", "medium", "high", "critical")


def raise_flag(conn, uid: int, rule: str, risk: str, detail: str, op_id, t: int):
    dup = conn.execute(
        "SELECT 1 FROM flags WHERE user_id=? AND rule=? AND created_at>=?", (uid, rule, t - FLAG_DEDUP_SECONDS)
    ).fetchone()
    if dup:
        return None
    cur = conn.execute(
        "INSERT INTO flags(user_id,rule,risk,detail,op_id,created_at) VALUES(?,?,?,?,?,?)",
        (uid, rule, risk, detail, op_id, t),
    )
    return cur.lastrowid


def check_gain(conn, uid: int, field: str, delta: int, reason: str, op_id: str, t: int) -> None:
    """Вызывается при каждом денежном начислении."""
    if reason.startswith(GAIN_RULE_PREFIXES) and delta >= FLAG_BIG_GAIN:
        risk = "critical" if delta >= FLAG_BIG_GAIN * 20 else "high" if delta >= FLAG_BIG_GAIN * 5 else "medium"
        raise_flag(conn, uid, "big_gain", risk, f"{delta} G из источника «{reason}»", op_id, t)
    n = conn.execute(
        "SELECT COUNT(*) FROM ledger WHERE user_id=? AND delta>0 AND created_at>=?", (uid, t - 60)
    ).fetchone()[0]
    if n >= FLAG_RATE_COUNT:
        raise_flag(conn, uid, "rapid_gains", "high", f"{n} начислений за 60 секунд", op_id, t)


def integrity_check(conn):
    """Проверка целостности данных. Возвращает список текстов найденных проблем."""
    issues = []
    for r in conn.execute("SELECT user_id,balance,bank,xp FROM users WHERE balance<0 OR bank<0 OR xp<0"):
        issues.append(f"Отрицательные значения у игрока {r['user_id']}")
    for r in conn.execute("SELECT user_id,item,amount FROM inventory WHERE amount<0"):
        issues.append(f"Отрицательное количество {r['item']} у игрока {r['user_id']}")
    for field in ("balance", "bank"):
        rows = conn.execute(
            f"""SELECT u.user_id, u.{field} AS cur, l.balance_after AS last
                FROM users u JOIN ledger l ON l.id=(SELECT MAX(id) FROM ledger WHERE user_id=u.user_id AND field=?)
                WHERE l.balance_after <> u.{field}""", (field,)
        ).fetchall()
        for r in rows:
            issues.append(f"Игрок {r['user_id']}: {field}={r['cur']}, а по журналу должно быть {r['last']}")
    for r in conn.execute(
        """SELECT i.user_id,i.item,i.amount, j.amount_after FROM inventory i
           JOIN item_journal j ON j.id=(SELECT MAX(id) FROM item_journal WHERE user_id=i.user_id AND item_id=i.item)
           WHERE i.amount <> j.amount_after"""
    ):
        issues.append(f"Игрок {r['user_id']}: {r['item']}={r['amount']}, по журналу {r['amount_after']}")
    for r in conn.execute("SELECT user_id,COUNT(*) c FROM loans WHERE status IN ('active','overdue') GROUP BY user_id HAVING c>1"):
        issues.append(f"Несколько активных кредитов у игрока {r['user_id']}")
    for r in conn.execute("SELECT a.id FROM auctions a LEFT JOIN bids b ON b.auction_id=a.id AND b.status='active' "
                          "WHERE a.status='active' AND ((a.current_bidder IS NOT NULL AND (b.id IS NULL OR b.amount<>a.current_bid OR b.user_id<>a.current_bidder)) "
                          "OR (a.current_bidder IS NULL AND b.id IS NOT NULL))"):
        issues.append(f"Лот {r['id']}: ставка и состояние лота не совпадают")
    for r in conn.execute("SELECT b.id FROM bids b JOIN auctions a ON a.id=b.auction_id WHERE b.status='active' AND a.status<>'active'"):
        issues.append(f"Ставка {r['id']} осталась активной у завершённого лота")
    for r in conn.execute("SELECT m.id, m.minted, m.limit_total, (SELECT COUNT(*) FROM cars c WHERE c.model_id=m.id) n FROM car_models m "
                          "WHERE m.limit_total IS NOT NULL AND (m.minted>m.limit_total OR n<>m.minted)"):
        issues.append(f"Серия {r['id']}: выпущено {r['minted']}, экземпляров {r['n']}, лимит {r['limit_total']}")
    for r in conn.execute("SELECT c.id FROM cars c WHERE c.status='listed' AND NOT EXISTS (SELECT 1 FROM car_listings l WHERE l.car_id=c.id AND l.status='active')"):
        issues.append(f"Автомобиль {r['id']} помечен как выставленный без объявления")
    for r in conn.execute("SELECT c.id FROM cars c WHERE c.status='auction' AND NOT EXISTS (SELECT 1 FROM auctions a WHERE a.car_id=c.id AND a.status='active')"):
        issues.append(f"Автомобиль {r['id']} в статусе аукциона без активного лота")
    for r in conn.execute("SELECT t.id, t.minted, t.limit_total, (SELECT COUNT(*) FROM assets a WHERE a.type_id=t.id) n FROM asset_types t "
                          "WHERE t.limit_total IS NOT NULL AND (t.minted>t.limit_total OR n<>t.minted)"):
        issues.append(f"Серия активов {r['id']}: выпущено {r['minted']}, экземпляров {r['n']}, лимит {r['limit_total']}")
    for r in conn.execute("SELECT a.id FROM assets a WHERE a.status='listed' AND NOT EXISTS (SELECT 1 FROM asset_listings l WHERE l.asset_id=a.id AND l.status='active')"):
        issues.append(f"Актив {r['id']} помечен как выставленный без объявления")
    for r in conn.execute("SELECT a.id FROM assets a WHERE a.status='auction' AND NOT EXISTS (SELECT 1 FROM auctions x WHERE x.asset_id=a.id AND x.status='active')"):
        issues.append(f"Актив {r['id']} в статусе аукциона без активного лота")
    for r in conn.execute("SELECT c.id FROM cars c WHERE c.status='travel' AND NOT EXISTS (SELECT 1 FROM trips t WHERE t.car_id=c.id AND t.status='driving')"):
        issues.append(f"Автомобиль {r['id']} в статусе поездки без активной поездки")
    for r in conn.execute("SELECT t.id FROM trips t JOIN cars c ON c.id=t.car_id WHERE t.status='driving' AND c.status<>'travel'"):
        issues.append(f"Поездка {r['id']} идёт, но автомобиль не в статусе поездки")
    for r in conn.execute("SELECT c.id, c.treasury, COALESCE((SELECT SUM(amount) FROM corp_log l WHERE l.corp_id=c.id),0) AS s FROM corporations c WHERE c.status='active' AND c.treasury<>s"):
        issues.append(f"Корпорация {r['id']}: казна {r['treasury']}, а по журналу {r['s']}")
    for r in conn.execute("SELECT u.user_id, u.credits, COALESCE((SELECT SUM(delta) FROM credit_log l WHERE l.user_id=u.user_id),0) AS s FROM users u WHERE u.credits<>s"):
        issues.append(f"Игрок {r['user_id']}: кредитов {r['credits']}, по журналу {r['s']}")
    for r in conn.execute("SELECT d.id FROM deposits d LEFT JOIN users u ON u.user_id=d.user_id WHERE u.user_id IS NULL"):
        issues.append(f"Вклад {r['id']} без владельца")
    return issues
