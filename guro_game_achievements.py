"""Достижения и задания. Всё считается по реальным данным игрока; каждая награда выдаётся один раз."""
from guro_errors import GameError
import guro_game_counters as counters
import guro_game_credits as credits
import guro_game_reputation as reputation
from guro_game_data import ACHIEVEMENT_SPECS, ACHIEVEMENT_TIERS, DAILY_TASKS, WEEKLY_TASKS
from guro_game_economy import add_money, now, require_user

DAY = 86400


def catalog_list():
    """Все достижения: (id, категория, значок, название, описание, метрика, порог, редкость, G, кредиты)."""
    out = []
    for metric, (cat, icon, title, desc, thresholds) in ACHIEVEMENT_SPECS.items():
        for i, need in enumerate(thresholds):
            rarity, money, cr = ACHIEVEMENT_TIERS[min(i, len(ACHIEVEMENT_TIERS) - 1)]
            roman = ("I", "II", "III", "IV", "V", "VI")[i]
            name = title if len(thresholds) == 1 else f"{title} {roman}"
            out.append((f"{metric}:{need}", cat, icon, name, desc.format(n=f"{need:,}".replace(",", " ")), metric, need, rarity, money, cr))
    return out


def metrics(conn, uid: int) -> dict:
    user = require_user(conn, uid)
    q = lambda sql: conn.execute(sql, (uid,)).fetchone()[0]  # noqa: E731
    data = counters.all_stats(conn, uid)
    data.update({
        "net_worth": user["balance"] + user["bank"],
        "level": user["level"],
        "businesses": q("SELECT COUNT(*) FROM businesses WHERE user_id=?"),
        "assets": q("SELECT COUNT(*) FROM assets WHERE owner_id=?"),
        "cars": q("SELECT COUNT(*) FROM cars WHERE owner_id=?"),
        "event_wins": q("SELECT COUNT(*) FROM hall_of_fame WHERE user_id=? AND category='event_winner'"),
        "corp": q("SELECT COUNT(*) FROM corp_members WHERE user_id=?"),
    })
    return data


def earned(conn, uid: int) -> dict:
    return {r["ach_id"]: r["created_at"] for r in conn.execute("SELECT ach_id, created_at FROM achievements_got WHERE user_id=? AND ach_id NOT LIKE 'set:%'", (uid,))}


def check(conn, uid: int, t=None) -> list:
    """Выдаёт все выполненные и ещё не полученные достижения. Возвращает их список."""
    t = now() if t is None else int(t)
    have = earned(conn, uid)
    data = metrics(conn, uid)
    got = []
    for a in catalog_list():
        aid, cat, icon, name, desc, metric, need, rarity, money, cr = a
        if aid in have or data.get(metric, 0) < need:
            continue
        if conn.execute("INSERT OR IGNORE INTO achievements_got(user_id,ach_id,created_at) VALUES(?,?,?)", (uid, aid, t)).rowcount != 1:
            continue
        add_money(conn, uid, money, f"achievement:{aid}")
        if cr:
            credits.adjust(conn, uid, cr, f"achievement:{aid}")
        got.append(a)
    return got


def week_start_day(t: int) -> int:
    days = int(t) // DAY
    return days - ((days + 3) % 7)


def _progress(conn, uid: int, key: str, day_from: int, day_to: int) -> int:
    return conn.execute("SELECT COALESCE(SUM(value),0) FROM stat_daily WHERE user_id=? AND key=? AND day>=? AND day<?", (uid, key, day_from, day_to)).fetchone()[0]


def tasks(conn, uid: int, t=None) -> list:
    t = now() if t is None else int(t)
    today, week = t // DAY, week_start_day(t)
    out = []
    for kind, table, start, end in (("daily", DAILY_TASKS, today, today + 1), ("weekly", WEEKLY_TASKS, week, week + 7)):
        for tid, (name, key, goal, money, cr) in table.items():
            prog = _progress(conn, uid, key, start, end)
            done = conn.execute("SELECT 1 FROM task_claims WHERE user_id=? AND task=? AND period=?", (uid, tid, start)).fetchone() is not None
            out.append({"id": tid, "kind": kind, "name": name, "progress": min(prog, goal), "goal": goal, "money": money, "credits": cr,
                        "claimed": done, "ready": prog >= goal and not done, "period": start})
    return out


def claim_task(conn, uid: int, task_id: str, t=None) -> dict:
    t = now() if t is None else int(t)
    require_user(conn, uid)
    item = next((x for x in tasks(conn, uid, t) if x["id"] == task_id), None)
    if item is None:
        raise GameError("Неизвестное задание.")
    if item["claimed"]:
        raise GameError("Награда за это задание уже получена.")
    if not item["ready"]:
        raise GameError("Задание ещё не выполнено.")
    conn.execute("INSERT INTO task_claims(user_id,task,period,created_at) VALUES(?,?,?,?)", (uid, task_id, item["period"], t))
    add_money(conn, uid, item["money"], f"task:{task_id}")
    if item["credits"]:
        credits.adjust(conn, uid, item["credits"], f"task:{task_id}")
    return item


def reputation_score(conn, uid: int) -> int:
    return reputation.score(conn, uid)
