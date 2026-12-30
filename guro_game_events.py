"""События: счёт = прирост реального счётчика игрока с момента вступления (накрутить нельзя).
Награды выдаются ровно один раз при переходе события active -> finished."""
import json

import guro_game_credits as credits
from guro_errors import GameError
import guro_game_cars as cars
import guro_game_corps as corps
import guro_game_counters as counters
import guro_game_hall as hall
import guro_game_inventory as inventory
import guro_game_news as news
import guro_game_penalties as penalties
from guro_game_data import EVENT_MAX_HOURS, EVENT_METRICS
from guro_game_economy import add_money, now, require_user


def get(conn, event_id: int):
    return conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()


def create(conn, admin_id: int, title: str, metric: str, hours: int, description: str = "") -> int:
    if metric not in EVENT_METRICS:
        raise GameError("Метрика: " + ", ".join(EVENT_METRICS))
    if not title.strip() or len(title) > 60:
        raise GameError("Название: 1–60 символов.")
    if not 1 <= hours <= EVENT_MAX_HOURS:
        raise GameError(f"Длительность: 1–{EVENT_MAX_HOURS} часов.")
    return conn.execute("INSERT INTO events(title,metric,description,hours,created_by,created_at) VALUES(?,?,?,?,?,?)",
                        (title.strip(), metric, description[:300], hours, admin_id, now())).lastrowid


CORP_EVENT_MIN_MEMBERS = 2


def make_corp(conn, event_id: int) -> None:
    conn.execute("UPDATE events SET scope='corp' WHERE id=? AND status='draft'", (event_id,))


def add_reward(conn, event_id: int, place_from: int, place_to: int, kind: str, ref, amount: int) -> int:
    ev = get(conn, event_id)
    if ev is None:
        raise GameError("Событие не найдено.")
    if ev["status"] not in ("draft", "active"):
        raise GameError("Награды можно менять только до завершения события.")
    if ev["scope"] == "corp" and kind != "money":
        raise GameError("В корпоративном соревновании приз только деньгами (в казну).")
    if kind not in ("money", "item", "car", "credits"):
        raise GameError("Тип награды: money, item, car, credits.")
    if place_from < 1 or place_to < place_from or place_to > 100 or amount <= 0:
        raise GameError("Места 1–100, количество положительное.")
    if kind == "item" and conn.execute("SELECT 1 FROM items WHERE id=?", (ref,)).fetchone() is None:
        raise GameError("Предмет не найден в каталоге.")
    if kind == "car":
        if cars.model(conn, ref) is None:
            raise GameError("Модель автомобиля не найдена.")
        amount = 1
    if kind in ("money", "credits"):
        ref = None
    return conn.execute("INSERT INTO event_rewards(event_id,place_from,place_to,kind,ref,amount) VALUES(?,?,?,?,?,?)",
                        (event_id, place_from, place_to, kind, ref, amount)).lastrowid


def rewards_of(conn, event_id: int):
    return conn.execute("SELECT * FROM event_rewards WHERE event_id=? ORDER BY place_from, id", (event_id,)).fetchall()


def start(conn, admin_id: int, event_id: int, t=None) -> None:
    t = now() if t is None else int(t)
    ev = get(conn, event_id)
    if ev is None:
        raise GameError("Событие не найдено.")
    if not rewards_of(conn, event_id):
        raise GameError("Сначала добавь хотя бы одну награду (/eventreward).")
    cur = conn.execute("UPDATE events SET status='active', starts_at=?, ends_at=? WHERE id=? AND status='draft'", (t, t + ev["hours"] * 3600, event_id))
    if cur.rowcount != 1:
        raise GameError("Запустить можно только черновик.")
    news.publish(conn, "event", f"🎉 Стартовало событие «{ev['title']}»",
                 f"{EVENT_METRICS[ev['metric']]}. Длительность {ev['hours']} ч. Участвуй: /events", "events", f"event:{event_id}", f"event_start:{event_id}")


def join(conn, uid: int, event_id: int, t=None) -> None:
    t = now() if t is None else int(t)
    require_user(conn, uid)
    ev = get(conn, event_id)
    if ev is None or ev["status"] != "active" or ev["ends_at"] <= t:
        raise GameError("Событие не идёт.")
    if penalties.active_block(conn, uid, t) is not None:
        raise GameError("Участие недоступно.")
    member = None
    if ev["scope"] == "corp":
        member = corps.membership(conn, uid)
        if member is None:
            raise GameError("Это корпоративное соревнование: сначала вступи в корпорацию (/corp).")
    base = counters.all_stats(conn, uid).get(ev["metric"], 0)
    cur = conn.execute("INSERT OR IGNORE INTO event_participants(event_id,user_id,joined_at,baseline) VALUES(?,?,?,?)", (event_id, uid, t, base))
    if cur.rowcount != 1:
        raise GameError("Ты уже участвуешь.")
    if member is not None:
        conn.execute("UPDATE event_participants SET corp_id=? WHERE event_id=? AND user_id=?", (member["corp_id"], event_id, uid))
    counters.bump(conn, uid, "events_joined")


def _corp_rows(conn, ev, live: bool):
    """Счёт корпораций: сумма результатов участников, которые всё ещё состоят в той корпорации, за которую вступили."""
    if live:
        sql = ("SELECT -p.corp_id AS user_id, MIN(p.joined_at) AS joined_at, c.name AS first_name, "
               "SUM(MAX(0, COALESCE(s.value,0)-p.baseline)) AS score FROM event_participants p "
               "JOIN corp_members m ON m.user_id=p.user_id AND m.corp_id=p.corp_id JOIN corporations c ON c.id=p.corp_id "
               "LEFT JOIN player_stats s ON s.user_id=p.user_id AND s.key=? WHERE p.event_id=? GROUP BY p.corp_id HAVING COUNT(*)>=? "
               "ORDER BY score DESC, joined_at, p.corp_id")
        return conn.execute(sql, (ev["metric"], ev["id"], CORP_EVENT_MIN_MEMBERS)).fetchall()
    sql = ("SELECT -p.corp_id AS user_id, MIN(p.joined_at) AS joined_at, c.name AS first_name, SUM(p.final_score) AS score FROM event_participants p "
           "JOIN corporations c ON c.id=p.corp_id WHERE p.event_id=? AND p.final_score IS NOT NULL GROUP BY p.corp_id ORDER BY score DESC, joined_at, p.corp_id")
    return conn.execute(sql, (ev["id"],)).fetchall()


def standings(conn, event_id: int, limit: int = 10):
    """Таблица результатов. Для идущего события — по живым счётчикам, для завершённого — по финальным."""
    ev = get(conn, event_id)
    if ev is None:
        raise GameError("Событие не найдено.")
    if ev["scope"] == "corp":
        return _corp_rows(conn, ev, ev["status"] != "finished")[:limit]
    rows = conn.execute(
        "SELECT p.user_id, p.joined_at, u.first_name, COALESCE(p.final_score, MAX(0, COALESCE(s.value,0)-p.baseline)) AS score "
        "FROM event_participants p JOIN users u ON u.user_id=p.user_id "
        "LEFT JOIN player_stats s ON s.user_id=p.user_id AND s.key=? WHERE p.event_id=? "
        "ORDER BY score DESC, p.joined_at ASC, p.user_id ASC LIMIT ?", (ev["metric"], event_id, limit)).fetchall()
    return rows


def place_of(conn, event_id: int, uid: int):
    p = conn.execute("SELECT corp_id FROM event_participants WHERE event_id=? AND user_id=?", (event_id, uid)).fetchone()
    if p is None:
        return None
    if get(conn, event_id)["scope"] == "corp":
        uid = -p["corp_id"]
    rows = standings(conn, event_id, 1000)
    for i, r in enumerate(rows, 1):
        if r["user_id"] == uid:
            return i, r["score"], len(rows)
    return None


def active_events(conn, t=None):
    t = now() if t is None else int(t)
    return conn.execute("SELECT * FROM events WHERE status='active' AND ends_at>? ORDER BY ends_at", (t,)).fetchall()


def history(conn, limit: int = 8):
    return conn.execute("SELECT * FROM events WHERE status IN ('finished','cancelled') ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


def finish(conn, event_id: int, t=None, notes=None, cancel=False):
    """Завершает событие и раздаёт награды один раз. cancel=True — отмена без наград."""
    t = now() if t is None else int(t)
    notes = [] if notes is None else notes
    ev = get(conn, event_id)
    if ev is None:
        raise GameError("Событие не найдено.")
    new_status = "cancelled" if cancel else "finished"
    if conn.execute("UPDATE events SET status=?, finished_at=? WHERE id=? AND status IN ('active','draft')", (new_status, t, event_id)).rowcount != 1:
        raise GameError("Событие уже завершено.")
    if cancel:
        news.publish(conn, "event", f"❌ Событие «{ev['title']}» отменено", "Награды не выдаются.", "events", f"event:{event_id}", f"event_cancel:{event_id}")
        return []
    if ev["scope"] == "corp":
        return _finish_corp(conn, ev, t, notes)
    table = standings(conn, event_id, 1000)
    for r in table:
        conn.execute("UPDATE event_participants SET final_score=? WHERE event_id=? AND user_id=?", (r["score"], event_id, r["user_id"]))
    winners = []
    rewards = rewards_of(conn, event_id)
    place = 0
    for r in table:
        if r["score"] <= 0:
            continue
        place += 1
        if penalties.active_block(conn, r["user_id"], t) is not None:
            place -= 1                                   # заблокированные призовых мест не занимают
            continue
        got = []
        for rw in rewards:
            if not rw["place_from"] <= place <= rw["place_to"]:
                continue
            status, note = _give(conn, rw, r["user_id"], event_id)
            conn.execute("INSERT INTO event_awards(event_id,reward_id,user_id,place,status,note,created_at) VALUES(?,?,?,?,?,?,?)",
                         (event_id, rw["id"], r["user_id"], place, status, note, t))
            got.append((rw, status, note))
        if got:
            winners.append((place, r["user_id"], r["first_name"], r["score"], got))
            notes.append((r["user_id"], f"🏆 Событие «{ev['title']}» завершено. Твоё место: {place}. " + "; ".join(_reward_text(rw, st) for rw, st, _ in got)))
        if place == 1:
            hall.add(conn, "event_winner", r["user_id"], f"Победитель события «{ev['title']}»", f"результат {r['score']} ({EVENT_METRICS[ev['metric']]})", r["score"], f"event_win:{event_id}")
    top = ", ".join(f"{w[0]}. {w[2] or 'Игрок'} ({w[3]})" for w in winners[:3]) or "победителей нет"
    news.publish(conn, "event", f"🏁 Завершилось событие «{ev['title']}»", f"Итоги: {top}. Участников: {len(table)}.", "events", f"event:{event_id}", f"event_end:{event_id}")
    return winners


def _finish_corp(conn, ev, t, notes):
    event_id = ev["id"]
    table = _corp_rows(conn, ev, True)
    for p in conn.execute("SELECT p.user_id, p.baseline, COALESCE(s.value,0) AS now_value FROM event_participants p "
                          "JOIN corp_members m ON m.user_id=p.user_id AND m.corp_id=p.corp_id "
                          "LEFT JOIN player_stats s ON s.user_id=p.user_id AND s.key=? WHERE p.event_id=?", (ev["metric"], event_id)).fetchall():
        if -(corps.membership(conn, p["user_id"])["corp_id"]) in {r["user_id"] for r in table}:
            conn.execute("UPDATE event_participants SET final_score=? WHERE event_id=? AND user_id=?", (max(0, p["now_value"] - p["baseline"]), event_id, p["user_id"]))
    winners, place = [], 0
    for r in table:
        if r["score"] <= 0:
            continue
        place += 1
        cid = -r["user_id"]
        got = 0
        for rw in rewards_of(conn, event_id):
            if not rw["place_from"] <= place <= rw["place_to"]:
                continue
            conn.execute("UPDATE corporations SET treasury=treasury+? WHERE id=?", (rw["amount"], cid))
            corps._log(conn, cid, None, "event", rw["amount"], f"событие #{event_id}, место {place}", t)
            conn.execute("INSERT INTO event_awards(event_id,reward_id,user_id,place,status,note,created_at) VALUES(?,?,?,?,'ok',?,?)",
                         (event_id, rw["id"], -cid, place, "в казну корпорации", t))
            got += rw["amount"]
        if got:
            winners.append((place, -cid, r["first_name"], r["score"], got))
            for m in corps.members(conn, cid):
                notes.append((m["user_id"], f"🏆 Соревнование «{ev['title']}»: ваша корпорация заняла {place} место. {got} G зачислено в казну."))
    top = ", ".join(f"{w[0]}. {w[2]} ({w[3]})" for w in winners[:3]) or "победителей нет"
    news.publish(conn, "event", f"🏁 Корпоративное соревнование «{ev['title']}» завершено", f"Итоги: {top}.", "events", f"event:{event_id}", f"event_end:{event_id}")
    return winners


def _reward_text(rw, status) -> str:
    what = {"credits": f"{rw['amount']} кредитов", "money": f"{rw['amount']} G", "item": f"{rw['amount']} × {rw['ref']}", "car": f"автомобиль {rw['ref']}"}[rw["kind"]]
    return what + ("" if status == "ok" else " (не выдано: серия исчерпана)")


def _give(conn, rw, uid: int, event_id: int):
    if rw["kind"] == "credits":
        credits.adjust(conn, uid, rw["amount"], f"event_reward:{event_id}")
        return "ok", None
    if rw["kind"] == "money":
        add_money(conn, uid, rw["amount"], f"event_reward:{event_id}")
        return "ok", None
    if rw["kind"] == "item":
        inventory.add_item(conn, uid, rw["ref"], rw["amount"], f"event_reward:{event_id}")
        return "ok", None
    try:
        cars.mint(conn, rw["ref"], uid, f"Награда события #{event_id}")
        return "ok", None
    except GameError as e:                                # лимит серии не превышается даже ради награды
        return "failed", str(e)


def settle_due(conn, t=None, notes=None):
    t = now() if t is None else int(t)
    notes = [] if notes is None else notes
    for ev in conn.execute("SELECT id FROM events WHERE status='active' AND ends_at<=?", (t,)).fetchall():
        finish(conn, ev["id"], t, notes)
    return notes
