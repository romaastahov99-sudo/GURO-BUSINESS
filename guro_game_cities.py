from guro_errors import GameError
from guro_game_data import ESTATE_CITY, CITIES
import guro_game_travel as travel
from guro_game_economy import require_user, spend_money


def move(conn, uid: int, city: str) -> None:
    spec = CITIES.get(city)
    if spec is None:
        raise GameError("Неизвестный город.")
    user = require_user(conn, uid)
    if travel.active_trip(conn, uid) is not None:
        raise GameError("Ты в пути на автомобиле. Дождись прибытия.")
    if user["city"] == city:
        raise GameError("Ты уже находишься в этом городе.")
    types = [t for t, c in ESTATE_CITY.items() if c == city]
    home = types and conn.execute(f"SELECT 1 FROM assets WHERE owner_id=? AND type_id IN ({','.join('?' * len(types))})", (uid, *types)).fetchone()
    if spec["cost"] and not home:                       # есть своя недвижимость в городе — переезд бесплатный
        spend_money(conn, uid, spec["cost"], f"move_city:{city}")
    conn.execute("UPDATE users SET city=? WHERE user_id=?", (city, uid))
