KINDS = {
    "money": ("💰 Богатство", "u.balance + u.bank", ""),
    "level": ("⭐ Уровень", "u.xp", ""),
    "mined": ("⛏ Добыча",
              "COALESCE(s.value, 0)",
              "LEFT JOIN player_stats s ON s.user_id=u.user_id AND s.key='mined_total'"),
    "business": ("🏪 Бизнес",
                 "COALESCE(b.c, 0)",
                 "LEFT JOIN (SELECT user_id, COUNT(*) c FROM businesses GROUP BY user_id) b ON b.user_id=u.user_id"),
}


def _base(kind: str) -> str:
    _, expr, join = KINDS[kind]
    return (f"SELECT u.user_id, u.first_name, u.username, u.level, {expr} AS value "
            f"FROM users u {join}")


def top(conn, kind: str = "money", limit: int = 10):
    if kind not in KINDS:
        kind = "money"
    return conn.execute(f"{_base(kind)} ORDER BY value DESC, u.user_id ASC LIMIT ?", (limit,)).fetchall()


def rank_of(conn, uid: int, kind: str = "money") -> int:
    base = _base(kind)
    row = conn.execute(f"SELECT value FROM ({base}) WHERE user_id=?", (uid,)).fetchone()
    if row is None:
        return 0
    return conn.execute(f"SELECT COUNT(*)+1 FROM ({base}) WHERE value > ?", (row["value"],)).fetchone()[0]


def world(conn):
    users = conn.execute("SELECT COUNT(*), COALESCE(SUM(balance+bank),0) FROM users").fetchone()
    biz = conn.execute("SELECT COUNT(*) FROM businesses").fetchone()[0]
    return {"players": users[0], "money": users[1], "businesses": biz}
