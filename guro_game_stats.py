def top_by_balance(conn, limit: int = 10):
    return conn.execute(
        "SELECT user_id,first_name,username,level,balance FROM users "
        "ORDER BY balance DESC, user_id ASC LIMIT ?",
        (limit,),
    ).fetchall()


def world(conn):
    users = conn.execute("SELECT COUNT(*), COALESCE(SUM(balance+bank),0) FROM users").fetchone()
    biz = conn.execute("SELECT COUNT(*) FROM businesses").fetchone()[0]
    return {"players": users[0], "money": users[1], "businesses": biz}
