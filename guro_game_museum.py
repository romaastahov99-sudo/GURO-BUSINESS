"""Музей: витрина редких вещей игрока и коллекционные наборы. Награда за набор выдаётся игроку один раз."""
from guro_errors import GameError
import guro_game_credits as credits
from guro_game_economy import add_money, now, require_user

# id: (название, где искать, список id, награда G, кредиты)
SETS = {
    "certs": ("Все сертификаты", "item", ("cert_common", "cert_silver", "cert_gold", "cert_platinum", "cert_secret"), 500_000, 100),
    "starter_cars": ("Народный автопарк", "car", ("lada_granta", "lada_vesta", "kia_rio", "hyundai_solaris", "vw_polo"), 15_000, 5),
    "business_cars": ("Бизнес-класс", "car", ("bmw_3", "mb_c", "audi_a4", "toyota_camry"), 60_000, 15),
    "sport_cars": ("Спортивная четвёрка", "car", ("bmw_m5", "amg_e63", "porsche_911", "nissan_gtr"), 300_000, 50),
    "factories": ("Полный цикл", "asset", ("workshop", "foundry", "smelter", "jeweler"), 150_000, 30),
    "homes": ("Дома в трёх городах", "asset", ("flat_msk", "flat_spb", "flat_kzn"), 80_000, 15),
}
_SQL = {"item": "SELECT item AS id FROM inventory WHERE user_id=? AND amount>0", "car": "SELECT DISTINCT model_id AS id FROM cars WHERE owner_id=?",
        "asset": "SELECT DISTINCT type_id AS id FROM assets WHERE owner_id=?"}


def _owned(conn, uid: int, kind: str) -> set:
    return {r["id"] for r in conn.execute(_SQL[kind], (uid,))}


def sets_status(conn, uid: int) -> list:
    claimed = {r["ach_id"][4:] for r in conn.execute("SELECT ach_id FROM achievements_got WHERE user_id=? AND ach_id LIKE 'set:%'", (uid,))}
    out = []
    for sid, (name, kind, ids, money, cr) in SETS.items():
        have = len(_owned(conn, uid, kind) & set(ids))
        out.append({"id": sid, "name": name, "have": have, "need": len(ids), "money": money, "credits": cr, "claimed": sid in claimed,
                    "ready": have == len(ids) and sid not in claimed, "kind": kind, "ids": ids})
    return out


def claim_set(conn, uid: int, set_id: str, t=None) -> dict:
    require_user(conn, uid)
    item = next((s for s in sets_status(conn, uid) if s["id"] == set_id), None)
    if item is None:
        raise GameError("Такой коллекции нет.")
    if item["claimed"]:
        raise GameError("Награда за эту коллекцию уже получена.")
    if not item["ready"]:
        raise GameError(f"Коллекция не собрана: {item['have']}/{item['need']}.")
    conn.execute("INSERT INTO achievements_got(user_id,ach_id,created_at) VALUES(?,?,?)", (uid, f"set:{set_id}", now() if t is None else t))
    add_money(conn, uid, item["money"], f"collection:{set_id}")
    credits.adjust(conn, uid, item["credits"], f"collection:{set_id}")
    return item


def showcase(conn, uid: int) -> dict:
    require_user(conn, uid)
    return {
        "items": conn.execute("SELECT c.name, i.amount, c.rarity FROM inventory i JOIN items c ON c.id=i.item WHERE i.user_id=? AND i.amount>0 "
                              "AND (c.category IN ('trophy','certificate') OR c.rarity IN ('legendary','mythic','secret')) ORDER BY c.category, c.name LIMIT 12", (uid,)).fetchall(),
        "cars": conn.execute("SELECT m.name, c.serial, m.limit_total FROM cars c JOIN car_models m ON m.id=c.model_id WHERE c.owner_id=? "
                             "AND (m.limit_total IS NOT NULL OR m.rarity IN ('legendary','mythic','secret')) ORDER BY m.market_value DESC LIMIT 10", (uid,)).fetchall(),
        "assets": conn.execute("SELECT t.name, a.serial, t.limit_total FROM assets a JOIN asset_types t ON t.id=a.type_id WHERE a.owner_id=? "
                               "AND t.limit_total IS NOT NULL ORDER BY t.price DESC LIMIT 10", (uid,)).fetchall(),
        "achievements": conn.execute("SELECT COUNT(*) FROM achievements_got WHERE user_id=? AND ach_id NOT LIKE 'set:%'", (uid,)).fetchone()[0],
        "sets": sum(1 for s in sets_status(conn, uid) if s["claimed"]),
    }
