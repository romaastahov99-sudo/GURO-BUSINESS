from guro_game_economy import now


"""Счётчики реальных действий игрока — основа будущих рейтингов."""


def bump(conn, uid: int, key: str, n: int = 1) -> None:
    if n <= 0:
        return
    conn.execute(
        "INSERT INTO stat_daily(user_id,day,key,value) VALUES(?,?,?,?) ON CONFLICT(user_id,day,key) DO UPDATE SET value=value+excluded.value",
        (uid, int(now() // 86400), key, n),
    )
    conn.execute(
        "INSERT INTO player_stats(user_id,key,value) VALUES(?,?,?) "
        "ON CONFLICT(user_id,key) DO UPDATE SET value=value+excluded.value",
        (uid, key, n),
    )


def all_stats(conn, uid: int) -> dict:
    rows = conn.execute("SELECT key,value FROM player_stats WHERE user_id=?", (uid,)).fetchall()
    return {r["key"]: r["value"] for r in rows}
