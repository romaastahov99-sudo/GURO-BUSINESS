"""Энергосети: одна на город. Игрок продаёт электричество через сеть своего города по городскому тарифу (выше цены NPC),
пока не исчерпана суточная мощность сети; владелец сети получает комиссию с чужих продаж."""
from guro_errors import GameError
import guro_game_assets as assets
import guro_game_counters as counters
import guro_game_inventory as inventory
from guro_game_data import GRID_DAILY_CAPACITY, GRID_DEFAULT_FEE, GRID_MAX_FEE, GRIDS
from guro_game_economy import add_money, now, require_user


def grid_of(conn, city: str):
    """Экземпляр сети города (или None, если её ещё никто не купил)."""
    type_id = GRIDS[city][0]
    row = conn.execute("SELECT id FROM assets WHERE type_id=? ORDER BY id LIMIT 1", (type_id,)).fetchone()
    return assets.get(conn, row["id"]) if row else None


def fee_of(conn, grid) -> int:
    row = conn.execute("SELECT fee_pct, owner_id FROM grid_settings WHERE asset_id=?", (grid["id"],)).fetchone()
    # новая комиссия действует, пока сеть у того же владельца
    return row["fee_pct"] if row and row["owner_id"] == grid["owner_id"] else GRID_DEFAULT_FEE


def capacity(level: int) -> int:
    return GRID_DAILY_CAPACITY * assets.level_mult(level) // 100


def used(conn, asset_id: int, t: int) -> int:
    return conn.execute("SELECT COALESCE(SUM(qty),0) FROM grid_sales WHERE asset_id=? AND created_at>?", (asset_id, t - 86400)).fetchone()[0]


def info(conn, uid: int, t=None) -> dict:
    t = now() if t is None else int(t)
    user = require_user(conn, uid)
    city = user["city"]
    grid = grid_of(conn, city)
    out = {"city": city, "type_id": GRIDS[city][0], "tariff": GRIDS[city][1], "grid": grid,
           "have": inventory.amount_of(conn, uid, "electricity"), "fee": None, "left": 0, "capacity": 0, "earned": 0}
    if grid:
        out["fee"] = fee_of(conn, grid)
        out["capacity"] = capacity(grid["level"])
        out["left"] = max(0, out["capacity"] - used(conn, grid["id"], t))
        out["earned"] = conn.execute("SELECT COALESCE(SUM(fee),0) FROM grid_sales WHERE asset_id=? AND owner_id=? AND created_at>?",
                                     (grid["id"], grid["owner_id"], t - 86400)).fetchone()[0]
    return out


def set_fee(conn, uid: int, asset_id: int, pct: int) -> None:
    a = assets.get(conn, asset_id)
    if a is None or a["category"] != "grid" or a["owner_id"] != uid:
        raise GameError("Это не твоя энергосеть.")
    if not 0 <= pct <= GRID_MAX_FEE:
        raise GameError(f"Комиссия: от 0 до {GRID_MAX_FEE}%.")
    conn.execute("INSERT INTO grid_settings(asset_id,fee_pct,owner_id) VALUES(?,?,?) ON CONFLICT(asset_id) DO UPDATE SET fee_pct=excluded.fee_pct, owner_id=excluded.owner_id",
                 (asset_id, pct, uid))


def sell(conn, uid: int, qty: int, t=None) -> dict:
    t = now() if t is None else int(t)
    user = require_user(conn, uid)
    if qty <= 0:
        raise GameError("Количество должно быть положительным.")
    city = user["city"]
    grid = grid_of(conn, city)
    if grid is None:
        raise GameError(f"В городе «{city}» сеть ещё никем не куплена. Энергию можно продать NPC или на энергорынке.")
    if grid["status"] != "owned":
        raise GameError("Сеть сейчас выставлена на продажу и не принимает энергию.")
    left = capacity(grid["level"]) - used(conn, grid["id"], t)
    if qty > left:
        raise GameError(f"Свободная мощность сети: {max(0, left)} МВт·ч.")
    revenue = qty * GRIDS[city][1]
    fee = 0 if uid == grid["owner_id"] else revenue * fee_of(conn, grid) // 100
    sale = conn.execute("INSERT INTO grid_sales(asset_id,city,seller_id,owner_id,qty,revenue,fee,created_at) VALUES(?,?,?,?,?,?,?,?)",
                        (grid["id"], city, uid, grid["owner_id"], qty, revenue, fee, t)).lastrowid
    inventory.take_item(conn, uid, "electricity", qty, f"grid_sale:{sale}")
    add_money(conn, uid, revenue - fee, f"grid_sale:{sale}")
    if fee:
        add_money(conn, grid["owner_id"], fee, f"grid_fee:{sale}")
    counters.bump(conn, uid, "grid_sold", qty)
    return {"qty": qty, "revenue": revenue, "fee": fee, "net": revenue - fee, "owner": grid["owner_id"]}
