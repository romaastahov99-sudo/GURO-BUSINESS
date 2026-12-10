"""Зал славы: исторические записи (нельзя изменить или удалить) и текущие лидеры (считаются из реальных данных)."""
import guro_game_cars as cars
import guro_game_news as news
from guro_game_data import HOF_BILLIONAIRE, HOF_MILLIONAIRE
from guro_game_economy import now

CATEGORIES = {
    "first_millionaire": "Первый миллионер", "first_billionaire": "Первый миллиардер",
    "event_winner": "Победитель события", "unique_car": "Владелец уникального автомобиля",
    "record_sale": "Рекордная сделка", "secret_item": "Первый обладатель секретного предмета",
}


def add(conn, category: str, uid: int, title: str, description: str = "", value=None, ref=None):
    """Добавляет запись (ref уникален — одно достижение не запишется дважды). Возвращает id или None."""
    cur = conn.execute("INSERT OR IGNORE INTO hall_of_fame(category,user_id,title,description,value,ref,created_at) VALUES(?,?,?,?,?,?,?)",
                       (category, uid, title, description, value, ref, now()))
    if cur.rowcount != 1:
        return None
    name = (conn.execute("SELECT first_name FROM users WHERE user_id=?", (uid,)).fetchone() or ["Игрок"])[0] or "Игрок"
    news.publish(conn, "record", f"🏛 Зал славы: {title}", f"{name}: {description or title}", "hall", ref, f"hof:{ref}")
    return cur.lastrowid


def refresh(conn) -> int:
    """Проверяет «первые» достижения по реальным данным. Безопасно вызывать часто."""
    added = 0
    for cat, threshold, title in (("first_millionaire", HOF_MILLIONAIRE, "Первый миллионер GURO BUSINESS"),
                                  ("first_billionaire", HOF_BILLIONAIRE, "Первый миллиардер GURO BUSINESS")):
        if conn.execute("SELECT 1 FROM hall_of_fame WHERE category=?", (cat,)).fetchone():
            continue
        row = conn.execute("SELECT user_id, balance+bank AS total FROM users WHERE balance+bank>=? ORDER BY balance+bank DESC, user_id LIMIT 1", (threshold,)).fetchone()
        if row and add(conn, cat, row["user_id"], title, f"состояние на счетах и в наличных достигло {row['total']:,} G".replace(",", " "), row["total"], cat):
            added += 1
    for m in conn.execute("SELECT id, name, rarity FROM car_models WHERE limit_total IS NOT NULL AND rarity IN ('secret','mythic')").fetchall():
        first = conn.execute("SELECT c.id, c.owner_id FROM cars c WHERE c.model_id=? ORDER BY c.serial LIMIT 1", (m["id"],)).fetchone()
        if first and add(conn, "unique_car", first["owner_id"], f"Первый обладатель {m['name']}", f"получил экземпляр №1 серии {m['name']}", None, f"car1:{m['id']}"):
            added += 1
    return added


def records(conn, category=None, limit: int = 10):
    if category and category != "all":
        return conn.execute("SELECT h.*, u.first_name FROM hall_of_fame h LEFT JOIN users u ON u.user_id=h.user_id WHERE h.category=? ORDER BY h.id DESC LIMIT ?", (category, limit)).fetchall()
    return conn.execute("SELECT h.*, u.first_name FROM hall_of_fame h LEFT JOIN users u ON u.user_id=h.user_id ORDER BY h.id DESC LIMIT ?", (limit,)).fetchall()


def leaders(conn):
    """Текущие лидеры по реальным данным."""
    def one(sql, *a):
        return conn.execute(sql, a).fetchone()
    return {
        "Самый богатый": one("SELECT first_name, user_id, balance+bank AS v FROM users ORDER BY v DESC, user_id LIMIT 1"),
        "Самый высокий уровень": one("SELECT first_name, user_id, level AS v FROM users ORDER BY xp DESC, user_id LIMIT 1"),
        "Лучший шахтёр": one("SELECT u.first_name, u.user_id, s.value AS v FROM player_stats s JOIN users u ON u.user_id=s.user_id WHERE s.key='mined_total' ORDER BY s.value DESC LIMIT 1"),
        "Лучший торговец (аукцион)": one("SELECT u.first_name, u.user_id, s.value AS v FROM player_stats s JOIN users u ON u.user_id=s.user_id WHERE s.key='auction_volume' ORDER BY s.value DESC LIMIT 1"),
        "Самая дорогая коллекция авто": one("SELECT u.first_name, u.user_id, SUM(m.market_value) AS v FROM cars c JOIN car_models m ON m.id=c.model_id JOIN users u ON u.user_id=c.owner_id GROUP BY c.owner_id ORDER BY v DESC LIMIT 1"),
        "Больше всех предприятий": one("SELECT u.first_name, u.user_id, COUNT(*) AS v FROM businesses b JOIN users u ON u.user_id=b.user_id GROUP BY b.user_id ORDER BY v DESC LIMIT 1"),
    }
