"""GURO NEWS: новости создаются автоматически из реальных событий игры. dedupe_key исключает повторы."""
from guro_game_economy import now


def publish(conn, kind: str, title: str, body: str, image=None, ref=None, dedupe_key=None, created_by=None):
    """Публикует новость. Возвращает id или None, если такая новость уже была (dedupe_key)."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO news(kind,title,body,image,ref,dedupe_key,created_by,created_at) VALUES(?,?,?,?,?,?,?,?)",
        (kind, title, body, image, ref, dedupe_key, created_by, now()),
    )
    return cur.lastrowid if cur.rowcount == 1 else None


def latest(conn, kind=None, page: int = 0, size: int = 6):
    where, args = "visible=1", []
    if kind and kind != "all":
        where += " AND kind=?"
        args.append(kind)
    total = conn.execute(f"SELECT COUNT(*) FROM news WHERE {where}", args).fetchone()[0]
    rows = conn.execute(f"SELECT * FROM news WHERE {where} ORDER BY id DESC LIMIT ? OFFSET ?", [*args, size, page * size]).fetchall()
    return rows, total


def get(conn, news_id: int):
    return conn.execute("SELECT * FROM news WHERE id=?", (news_id,)).fetchone()


def digest(conn, t=None):
    """Ежедневная сводка за 24 часа по реальным данным."""
    t = now() if t is None else t
    since = t - 86400
    q = lambda sql, *a: conn.execute(sql, a).fetchone()[0]  # noqa: E731
    top_sale = conn.execute(
        "SELECT a.final_price, COALESCE(c.name, m.name) AS name FROM auctions a LEFT JOIN items c ON c.id=a.item_id "
        "LEFT JOIN cars car ON car.id=a.car_id LEFT JOIN car_models m ON m.id=car.model_id "
        "WHERE a.status='sold' AND a.ended_at>=? ORDER BY a.final_price DESC LIMIT 1", (since,)).fetchone()
    return {
        "new_players": q("SELECT COUNT(*) FROM users WHERE created_at>=?", __import__("datetime").datetime.fromtimestamp(since).isoformat()),
        "active": q("SELECT COUNT(*) FROM users WHERE last_seen>=?", since),
        "sold_lots": q("SELECT COUNT(*) FROM auctions WHERE status='sold' AND ended_at>=?", since),
        "car_sales": q("SELECT COUNT(*) FROM car_listings WHERE status='sold' AND closed_at>=?", since),
        "top_sale": (top_sale["name"], top_sale["final_price"]) if top_sale else None,
        "events_running": q("SELECT COUNT(*) FROM events WHERE status='active'"),
    }


def set_visible(conn, news_id: int, visible: bool) -> None:
    conn.execute("UPDATE news SET visible=? WHERE id=?", (1 if visible else 0, news_id))


def unpushed(conn, limit: int = 3):
    return conn.execute("SELECT * FROM news WHERE pushed=0 AND visible=1 AND kind IN ('event','record','car') ORDER BY id LIMIT ?", (limit,)).fetchall()


def mark_pushed(conn, news_id: int) -> None:
    conn.execute("UPDATE news SET pushed=1 WHERE id=?", (news_id,))


def subscribers(conn):
    return [r[0] for r in conn.execute("SELECT user_id FROM users WHERE notify_news=1")]


def set_subscription(conn, uid: int, on: bool) -> None:
    conn.execute("UPDATE users SET notify_news=? WHERE user_id=?", (1 if on else 0, uid))
