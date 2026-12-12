"""Единый каталог предметов. Любой предмет игры — строка в items с уникальным id."""
import re

from guro_errors import GameError
from guro_game_data import SEED_ITEMS
from guro_game_economy import now

RARITIES = ("common", "uncommon", "rare", "epic", "legendary", "mythic", "secret")
RARITY_TITLES = {"common": "Обычный", "uncommon": "Необычный", "rare": "Редкий", "epic": "Эпический",
                 "legendary": "Легендарный", "mythic": "Мифический", "secret": "Секретный"}
EDITABLE = {"name": str, "category": str, "rarity": str, "description": str, "image": str, "value": int,
            "tradable": int, "sellable": int, "usable": int, "source": str, "enabled": int}
_ID_RE = re.compile(r"^[a-z][a-z0-9_]{2,31}$")


def seed(conn) -> None:
    """Добавляет недостающие стартовые предметы (существующие и изменённые админом не трогает)."""
    for item_id, name, category, rarity, value, desc in SEED_ITEMS:
        conn.execute(
            "INSERT OR IGNORE INTO items(id,name,category,rarity,description,value,source,created_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (item_id, name, category, rarity, desc, value, "Производство" if category == "product" else "Шахта", now()),
        )


def get(conn, item_id: str):
    return conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()


def require(conn, item_id: str):
    row = get(conn, item_id)
    if row is None:
        raise GameError(f"Предмет «{item_id}» не найден в каталоге.")
    return row


def search(conn, query: str, limit: int = 10):
    q = f"%{query.strip().lower()}%"
    return conn.execute(
        "SELECT * FROM items WHERE ulower(id) LIKE ? OR ulower(name) LIKE ? ORDER BY name LIMIT ?", (q, q, limit)
    ).fetchall()


def resolve(conn, token: str):
    """Находит предмет по точному id или имени; None, если не найден или неоднозначно."""
    row = get(conn, token.strip().lower())
    if row:
        return row
    rows = conn.execute("SELECT * FROM items WHERE ulower(name)=ulower(?)", (token.strip(),)).fetchall()
    return rows[0] if len(rows) == 1 else None


def page(conn, offset: int, limit: int):
    rows = conn.execute("SELECT * FROM items ORDER BY category, name LIMIT ? OFFSET ?", (limit, offset)).fetchall()
    total = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
    return rows, total


def holders(conn, item_id: str, limit: int = 10):
    return conn.execute(
        "SELECT i.user_id, i.amount, u.first_name FROM inventory i LEFT JOIN users u ON u.user_id=i.user_id "
        "WHERE i.item=? AND i.amount>0 ORDER BY i.amount DESC LIMIT ?", (item_id, limit)
    ).fetchall()


def total_in_world(conn, item_id: str) -> int:
    return conn.execute("SELECT COALESCE(SUM(amount),0) FROM inventory WHERE item=?", (item_id,)).fetchone()[0]


def validate_new(item_id: str, name: str, rarity: str, value: int) -> None:
    if not _ID_RE.match(item_id):
        raise GameError("ID предмета: латиница/цифры/подчёркивание, 3–32 символа, начинается с буквы.")
    if not name.strip() or len(name) > 40:
        raise GameError("Название: 1–40 символов.")
    if rarity not in RARITIES:
        raise GameError("Редкость: " + ", ".join(RARITIES))
    if value < 0:
        raise GameError("Стоимость не может быть отрицательной.")
