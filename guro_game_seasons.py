"""Сезоны: очки за реальные действия за дни сезона, награды лучшим один раз, результаты сохраняются навсегда."""
from guro_errors import GameError
import guro_game_credits as credits
import guro_game_hall as hall
import guro_game_inventory as inventory
import guro_game_news as news
import guro_game_penalties as penalties
from guro_game_data import SEASON_MAX_DAYS, SEASON_REWARDS, SEASON_WEIGHTS
from guro_game_economy import add_money, now

DAY = 86400


def current(conn):
    return conn.execute("SELECT * FROM seasons WHERE status='active'").fetchone()


def get(conn, season_id: int):
    return conn.execute("SELECT * FROM seasons WHERE id=?", (season_id,)).fetchone()


def past(conn, limit: int = 5):
    return conn.execute("SELECT * FROM seasons WHERE status='finished' ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


def start(conn, name: str, days: int, t=None) -> int:
    t = now() if t is None else int(t)
    name = name.strip()
    if not 1 <= len(name) <= 40:
        raise GameError("Название сезона: 1–40 символов.")
    if not 1 <= days <= SEASON_MAX_DAYS:
        raise GameError(f"Длительность: 1–{SEASON_MAX_DAYS} дней.")
    if current(conn) is not None:
        raise GameError("Сезон уже идёт. Сначала заверши его.")
    sid = conn.execute("INSERT INTO seasons(name,starts_at,ends_at) VALUES(?,?,?)", (name, t, t + days * DAY)).lastrowid
    news.publish(conn, "event", f"🍂 Начался сезон «{name}»", f"Длительность {days} дн. Очки за активность, призы лучшим: /season", "events", f"season:{sid}", f"season_start:{sid}")
    return sid


def _score_sql():
    cases = " ".join(f"WHEN '{k}' THEN {int(w)}" for k, w in SEASON_WEIGHTS.items())
    keys = ",".join(f"'{k}'" for k in SEASON_WEIGHTS)
    return (f"SELECT s.user_id AS user_id, SUM(s.value * CASE s.key {cases} END) AS score FROM stat_daily s "
            f"WHERE s.key IN ({keys}) AND s.day>=? AND s.day<=? GROUP BY s.user_id")


def _days(season):
    return season["starts_at"] // DAY, (season["ends_at"] - 1) // DAY


def standings(conn, season_id: int, limit: int = 10):
    s = get(conn, season_id)
    if s is None:
        raise GameError("Сезон не найден.")
    if s["status"] == "finished":
        return conn.execute("SELECT r.user_id, r.score, r.place, u.first_name FROM season_results r LEFT JOIN users u ON u.user_id=r.user_id "
                            "WHERE r.season_id=? ORDER BY r.place LIMIT ?", (season_id, limit)).fetchall()
    return conn.execute(f"SELECT q.user_id, q.score, u.first_name, 0 AS place FROM ({_score_sql()}) q LEFT JOIN users u ON u.user_id=q.user_id "
                        "ORDER BY q.score DESC, q.user_id LIMIT ?", (*_days(s), limit)).fetchall()


def my_score(conn, season_id: int, uid: int):
    for i, r in enumerate(standings(conn, season_id, 100000), 1):
        if r["user_id"] == uid:
            return i, r["score"]
    return None


def finish(conn, season_id: int, t=None, notes=None) -> int:
    t = now() if t is None else int(t)
    notes = [] if notes is None else notes
    s = get(conn, season_id)
    if s is None:
        raise GameError("Сезон не найден.")
    if conn.execute("UPDATE seasons SET status='finishing' WHERE id=? AND status='active'", (season_id,)).rowcount != 1:
        raise GameError("Сезон уже завершён.")
    rows = conn.execute(f"SELECT q.user_id, q.score FROM ({_score_sql()}) q ORDER BY q.score DESC, q.user_id", _days(s)).fetchall()
    place = 0
    for r in rows:
        if r["score"] <= 0 or penalties.active_block(conn, r["user_id"], t) is not None:
            continue
        place += 1
        money, cr = SEASON_REWARDS.get(place, (0, 0))
        conn.execute("INSERT INTO season_results(season_id,user_id,place,score,reward_money,reward_credits) VALUES(?,?,?,?,?,?)",
                     (season_id, r["user_id"], place, r["score"], money, cr))
        if money:
            add_money(conn, r["user_id"], money, f"season_reward:{season_id}")
        if cr:
            credits.adjust(conn, r["user_id"], cr, f"season_reward:{season_id}")
        if place <= 3:
            item = f"trophy_s{season_id}_{place}"
            conn.execute("INSERT OR IGNORE INTO items(id,name,category,rarity,description,value,sellable,source,created_at) VALUES(?,?,'trophy',?,?,0,0,?,?)",
                         (item, f"Кубок сезона «{s['name']}» ({place} место)", "legendary" if place == 1 else "epic",
                          "Сезонный трофей: коллекционный предмет, можно передать или выставить на аукцион.", "Сезон", t))
            inventory.add_item(conn, r["user_id"], item, 1, f"season_trophy:{season_id}")
        if place == 1:
            hall.add(conn, "event_winner", r["user_id"], f"Чемпион сезона «{s['name']}»", f"{r['score']} очков", r["score"], f"season:{season_id}")
        if money or cr:
            notes.append((r["user_id"], f"🍂 Сезон «{s['name']}» завершён: {place} место. Награда {money} G и {cr} кредитов."))
    conn.execute("UPDATE seasons SET status='finished', finished_at=? WHERE id=?", (t, season_id))
    news.publish(conn, "event", f"🏁 Сезон «{s['name']}» завершён", f"Участников в зачёте: {place}. Результаты: /season", "events", f"season:{season_id}", f"season_end:{season_id}")
    return place


def settle_due(conn, t=None, notes=None):
    t = now() if t is None else int(t)
    notes = [] if notes is None else notes
    s = current(conn)
    if s is not None and s["ends_at"] <= t:
        finish(conn, s["id"], t, notes)
    return notes
