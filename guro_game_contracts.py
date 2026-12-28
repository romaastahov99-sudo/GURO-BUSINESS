"""Региональные контракты: выполняются только в своём городе, поставкой предметов за награду. Повтор — раз в сутки."""
import guro_game_credits as credits
from guro_errors import GameError
import guro_game_counters as counters
import guro_game_inventory as inventory
import guro_game_progression as progression
from guro_game_data import CONTRACT_CREDITS, CONTRACT_COOLDOWN, CONTRACT_SEEDS, CONTRACT_TIERS, CITIES
from guro_game_economy import add_money, now, require_user


def seed(conn) -> None:
    for code, city, title, item, qty, reward, rarity in CONTRACT_SEEDS:
        conn.execute("INSERT OR IGNORE INTO city_contracts(code,city,title,item_id,qty,reward,rarity,created_at) VALUES(?,?,?,?,?,?,?,?)",
                     (code, city, title, item, qty, reward, rarity, now()))


def get(conn, contract_id: int):
    return conn.execute("SELECT c.*, i.name AS item_name FROM city_contracts c JOIN items i ON i.id=c.item_id WHERE c.id=?", (contract_id,)).fetchone()


def for_city(conn, uid: int, city: str, t=None):
    t = now() if t is None else int(t)
    out = []
    for c in conn.execute("SELECT c.*, i.name AS item_name FROM city_contracts c JOIN items i ON i.id=c.item_id WHERE c.city=? AND c.active=1 ORDER BY c.reward", (city,)).fetchall():
        last = conn.execute("SELECT MAX(created_at) FROM contract_runs WHERE contract_id=? AND user_id=?", (c["id"], uid)).fetchone()[0]
        wait = max(0, (last + CONTRACT_COOLDOWN - t)) if last else 0
        out.append({**dict(c), "wait": wait, "have": inventory.amount_of(conn, uid, c["item_id"])})
    return out


def deliver(conn, uid: int, contract_id: int, t=None) -> dict:
    t = now() if t is None else int(t)
    user = require_user(conn, uid)
    c = get(conn, contract_id)
    if c is None or not c["active"]:
        raise GameError("Контракт не найден или закрыт.")
    if user["city"] != c["city"]:
        raise GameError(f"Этот контракт выполняется только в городе «{c['city']}». Сейчас ты в «{user['city']}».")
    last = conn.execute("SELECT MAX(created_at) FROM contract_runs WHERE contract_id=? AND user_id=?", (contract_id, uid)).fetchone()[0]
    if last and t - last < CONTRACT_COOLDOWN:
        raise GameError("Контракт уже выполнен недавно. Повтор — через сутки.")
    inventory.take_item(conn, uid, c["item_id"], c["qty"], f"contract:{contract_id}")
    add_money(conn, uid, c["reward"], f"contract_reward:{contract_id}")
    conn.execute("INSERT INTO contract_runs(contract_id,user_id,city,reward,created_at) VALUES(?,?,?,?,?)", (contract_id, uid, c["city"], c["reward"], t))
    counters.bump(conn, uid, "contracts_done")
    progression.add_xp(conn, uid, 25 * CONTRACT_TIERS.get(c["rarity"], 1))
    bonus = CONTRACT_CREDITS.get(c["rarity"], 0)
    if bonus:
        credits.adjust(conn, uid, bonus, f"contract:{contract_id}")
    return {"credits": bonus, "title": c["title"], "reward": c["reward"], "qty": c["qty"], "item": c["item_name"]}


def create(conn, code: str, city: str, title: str, item_id: str, qty: int, reward: int, rarity: str) -> int:
    if city not in CITIES:
        raise GameError("Неизвестный город.")
    if rarity not in CONTRACT_TIERS:
        raise GameError("Редкость: " + ", ".join(CONTRACT_TIERS))
    if conn.execute("SELECT 1 FROM items WHERE id=?", (item_id,)).fetchone() is None:
        raise GameError("Предмет не найден в каталоге.")
    if qty <= 0 or reward <= 0:
        raise GameError("Количество и награда должны быть положительными.")
    if conn.execute("SELECT 1 FROM city_contracts WHERE code=?", (code,)).fetchone():
        raise GameError("Контракт с таким кодом уже есть.")
    return conn.execute("INSERT INTO city_contracts(code,city,title,item_id,qty,reward,rarity,created_at) VALUES(?,?,?,?,?,?,?,?)",
                        (code, city, title[:60], item_id, qty, reward, rarity, now())).lastrowid


def set_active(conn, contract_id: int, active: bool) -> None:
    if conn.execute("UPDATE city_contracts SET active=? WHERE id=?", (1 if active else 0, contract_id)).rowcount != 1:
        raise GameError("Контракт не найден.")
