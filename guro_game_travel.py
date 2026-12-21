"""Поездки между городами на автомобиле. Автомобиль на время поездки заблокирован, город меняется по прибытии,
списание денег и смена статусов — одной транзакцией; прибытие обрабатывается ровно один раз."""
import math
import random

from guro_errors import GameError
import guro_game_cars as cars
import guro_game_counters as counters
import guro_game_progression as progression
from guro_game_data import CITIES, CITY_COORDS, COST_PER_KM, ROAD_FACTOR, TRIP_MIN_SECONDS, TRIP_XP
from guro_game_economy import add_money, now, require_user, spend_money


def distance(a: str, b: str) -> int:
    (la1, lo1), (la2, lo2) = CITY_COORDS[a], CITY_COORDS[b]
    p1, p2 = math.radians(la1), math.radians(la2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lo2 - lo1) / 2) ** 2
    return int(round(2 * 6371 * math.asin(math.sqrt(h)) * ROAD_FACTOR, -1))


def active_trip(conn, uid: int):
    return conn.execute("SELECT * FROM trips WHERE user_id=? AND status='driving'", (uid,)).fetchone()


def quote(car, from_city: str, to_city: str) -> dict:
    km = distance(from_city, to_city)
    seconds = max(TRIP_MIN_SECONDS, int(km / max(1, car["speed"]) * 3600))
    return {"distance": km, "seconds": seconds, "cost": km * COST_PER_KM.get(car["class"], 5)}


def start(conn, uid: int, car_id: int, dest: str, t=None, rng=random) -> int:
    t = now() if t is None else int(t)
    user = require_user(conn, uid)
    if dest not in CITIES:
        raise GameError("Неизвестный город.")
    if user["city"] == dest:
        raise GameError("Ты уже в этом городе.")
    if active_trip(conn, uid) is not None:
        raise GameError("Ты уже в пути. Дождись прибытия.")
    car = cars.get(conn, car_id)
    if car is None or car["owner_id"] != uid:
        raise GameError("Это не твой автомобиль.")
    if car["status"] != "owned":
        raise GameError("Автомобиль занят (рынок, аукцион или другая поездка).")
    q = quote(car, user["city"], dest)
    r = rng.random()
    event, amount, seconds = "none", 0, q["seconds"]
    if r < 0.03:
        event, amount = "bonus", q["cost"] // 2                    # попутчик оплатил часть дороги
    elif r < 0.10:
        event, amount = "toll", q["cost"] // 5                     # платная трасса
    elif r < 0.15:
        event, seconds = "delay", q["seconds"] * 125 // 100        # затор: дольше на 25%
    cost = q["cost"] + (amount if event == "toll" else 0)
    tid = conn.execute(
        "INSERT INTO trips(user_id,car_id,from_city,to_city,distance,cost,started_at,arrives_at,event,event_amount) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (uid, car_id, user["city"], dest, q["distance"], cost, t, t + seconds, event, amount)).lastrowid
    spend_money(conn, uid, cost, f"trip:{tid}")
    if event == "bonus" and amount > 0:
        add_money(conn, uid, amount, f"trip_bonus:{tid}")
    if conn.execute("UPDATE cars SET status='travel' WHERE id=? AND owner_id=? AND status='owned'", (car_id, uid)).rowcount != 1:
        raise GameError("Автомобиль уже занят.")
    counters.bump(conn, uid, "trips_started")
    return tid


def settle_due(conn, t=None, notes=None):
    """Завершает поездки, у которых вышло время. Безопасно вызывать сколько угодно раз."""
    t = now() if t is None else int(t)
    notes = [] if notes is None else notes
    for tr in conn.execute("SELECT * FROM trips WHERE status='driving' AND arrives_at<=?", (t,)).fetchall():
        if conn.execute("UPDATE trips SET status='arrived', arrived_at=? WHERE id=? AND status='driving'", (t, tr["id"])).rowcount != 1:
            continue
        conn.execute("UPDATE users SET city=? WHERE user_id=?", (tr["to_city"], tr["user_id"]))
        conn.execute("UPDATE cars SET status='owned' WHERE id=? AND status='travel'", (tr["car_id"],))
        counters.bump(conn, tr["user_id"], "trips_done")
        counters.bump(conn, tr["user_id"], "km_driven", tr["distance"])
        progression.add_xp(conn, tr["user_id"], TRIP_XP)
        notes.append((tr["user_id"], f"🚗 Ты прибыл в город «{tr['to_city']}» ({tr['distance']} км). Автомобиль свободен."))
    return notes


def history(conn, uid: int, limit: int = 6):
    return conn.execute("SELECT t.*, m.name AS car_name FROM trips t JOIN cars c ON c.id=t.car_id JOIN car_models m ON m.id=c.model_id "
                        "WHERE t.user_id=? ORDER BY t.id DESC LIMIT ?", (uid, limit)).fetchall()


def free_cars(conn, uid: int):
    return conn.execute("SELECT c.id, c.serial, m.name AS name, m.speed AS speed, m.class AS class, m.rarity AS rarity FROM cars c JOIN car_models m ON m.id=c.model_id "
                        "WHERE c.owner_id=? AND c.status='owned' ORDER BY m.speed DESC, c.id LIMIT 12", (uid,)).fetchall()
