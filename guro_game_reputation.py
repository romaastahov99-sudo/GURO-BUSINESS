"""Репутация 1–100 (старт 70). Складывается из реальной истории: сделок и подтверждённых оценок. Всё, что меняет балл,
пишется в rep_log (неизменяемый журнал). Ограничения по репутации проверяются сервером в каждой торговой операции."""
from guro_errors import GameError
import guro_game_antifraud as antifraud
import guro_game_counters as counters
from guro_game_data import REP_DAILY_GAIN_CAP, REP_DEAL_MIN, REP_LEVELS, REP_PAIR_DAYS, REP_QUESTS, REP_REVIEW_NEG_DAILY_CAP, REP_REVIEW_PAIR_DAYS, REP_REVIEW_WINDOW, REP_RING_FLAG, REP_STARS, REP_START
from guro_game_economy import now, require_user

TITLES = [(95, 8, "Легенда сообщества"), (90, 5, "Образцовый игрок"), (80, 3, "Уважаемый предприниматель"), (70, 2, "Проверенный торговец"),
          (60, 1, "Надёжный участник"), (40, 0, "Новичок доверия"), (1, 0, "Исправляющийся игрок")]


def level_name(score: int) -> str:
    for low, name in REP_LEVELS:
        if score >= low:
            return name
    return REP_LEVELS[-1][1]


def score(conn, uid: int) -> int:
    row = conn.execute("SELECT score FROM reputation WHERE user_id=?", (uid,)).fetchone()
    return row["score"] if row else REP_START


def quests_done(conn, uid: int) -> int:
    return conn.execute("SELECT COALESCE(SUM(completed_count),0) FROM rep_quests WHERE user_id=?", (uid,)).fetchone()[0]


def title(conn, uid: int) -> str:
    sc, done = score(conn, uid), quests_done(conn, uid)
    for min_score, min_quests, name in TITLES:
        if sc >= min_score and done >= min_quests:
            return name
    return "Исправляющийся игрок"


def _apply(conn, uid: int, delta: int, reason: str, ref=None, actor=None, t=None, capped=True) -> int:
    t = now() if t is None else int(t)
    require_user(conn, uid)
    cur = score(conn, uid)
    if delta > 0 and capped:
        gained = conn.execute("SELECT COALESCE(SUM(delta),0) FROM rep_log WHERE user_id=? AND delta>0 AND actor IS NULL AND created_at>=?", (uid, t - 86400)).fetchone()[0]
        delta = max(0, min(delta, REP_DAILY_GAIN_CAP - gained))
    new = max(1, min(100, cur + delta))
    delta = new - cur
    if delta == 0:
        return cur
    conn.execute("INSERT INTO reputation(user_id,score,updated_at) VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET score=excluded.score, updated_at=excluded.updated_at", (uid, new, t))
    conn.execute("INSERT INTO rep_log(user_id,delta,score_after,reason,ref,actor,created_at) VALUES(?,?,?,?,?,?,?)", (uid, delta, new, reason, ref, actor, t))
    return new


def history(conn, uid: int, limit: int = 8):
    return conn.execute("SELECT * FROM rep_log WHERE user_id=? ORDER BY id DESC LIMIT ?", (uid, limit)).fetchall()


# ---------- ограничения ----------
def restrictions(sc: int) -> dict:
    if sc >= 60:
        return {"max_transfer": None, "list": True, "bid": True, "transfer": True}
    if sc >= 40:
        return {"max_transfer": 100_000, "list": True, "bid": True, "transfer": True}
    if sc >= 25:
        return {"max_transfer": 20_000, "list": False, "bid": True, "transfer": True}
    if sc >= 10:
        return {"max_transfer": 0, "list": False, "bid": False, "transfer": False}
    return {"max_transfer": 0, "list": False, "bid": False, "transfer": False}


def describe(sc: int) -> list:
    r = restrictions(sc)
    out = []
    if r["max_transfer"] is None:
        return out
    if not r["transfer"]:
        out.append("переводы и передачи заблокированы")
    elif r["max_transfer"]:
        out.append(f"денежные переводы не больше {r['max_transfer']:,} G за раз".replace(",", " "))
    if not r["list"]:
        out.append("нельзя выставлять новые объявления, лоты и предложения")
    if not r["bid"]:
        out.append("нельзя делать ставки и покупать у игроков")
    return out


def require(conn, uid: int, action: str, amount: int = 0) -> None:
    """Серверная проверка ограничений. action: transfer | list | bid."""
    sc = score(conn, uid)
    r = restrictions(sc)
    why = f"Репутация {sc} ({level_name(sc)}). "
    if action == "transfer":
        if not r["transfer"] or (r["max_transfer"] is not None and amount > r["max_transfer"]):
            lim = "" if not r["transfer"] else f" Лимит одного перевода: {r['max_transfer']:,} G.".replace(",", " ")
            raise GameError(why + "Переводы ограничены." + lim + " Подробнее и как восстановить: /rep, /path.")
    elif action == "list" and not r["list"]:
        raise GameError(why + "Новые объявления и лоты недоступны. Как восстановить: /path.")
    elif action == "bid" and not r["bid"]:
        raise GameError(why + "Ставки и покупки у игроков недоступны. Как восстановить: /path.")


# ---------- сделки и отзывы ----------
def record_deal(conn, kind: str, ref, seller: int, buyer: int, amount: int, t=None, notes=None):
    """Фиксирует завершённую сделку. Репутацию обе стороны получают только за реальные сделки от REP_DEAL_MIN G
    и не чаще раза в неделю с одним и тем же партнёром."""
    t = now() if t is None else int(t)
    if seller == buyer or amount < REP_DEAL_MIN:
        return None
    pair_recent = conn.execute(
        "SELECT 1 FROM deals WHERE counted=1 AND created_at>=? AND ((seller_id=? AND buyer_id=?) OR (seller_id=? AND buyer_id=?))",
        (t - REP_PAIR_DAYS * 86400, seller, buyer, buyer, seller)).fetchone()
    counted = 0 if pair_recent else 1
    cur = conn.execute("INSERT OR IGNORE INTO deals(kind,ref,seller_id,buyer_id,amount,counted,created_at) VALUES(?,?,?,?,?,?,?)", (kind, str(ref), seller, buyer, amount, counted, t))
    if cur.rowcount != 1:
        return None
    deal_id = cur.lastrowid
    if counted:
        for uid in (seller, buyer):
            _apply(conn, uid, 1, "deal", f"deal:{deal_id}", None, t)
    counters.bump(conn, seller, "deals_done")
    counters.bump(conn, buyer, "deals_done")
    if notes is not None:
        for uid in (seller, buyer):
            notes.append((uid, f"⭐ Сделка #{deal_id} завершена. Оцените партнёра: /deals"))
    return deal_id


def pending_reviews(conn, uid: int, t=None, limit: int = 8):
    t = now() if t is None else int(t)
    return conn.execute(
        "SELECT d.*, u.first_name AS partner_name FROM deals d LEFT JOIN users u ON u.user_id=CASE WHEN d.seller_id=? THEN d.buyer_id ELSE d.seller_id END "
        "WHERE (d.seller_id=? OR d.buyer_id=?) AND d.created_at>=? AND NOT EXISTS (SELECT 1 FROM reviews r WHERE r.deal_id=d.id AND r.reviewer_id=?) "
        "ORDER BY d.id DESC LIMIT ?", (uid, uid, uid, t - REP_REVIEW_WINDOW, uid, limit)).fetchall()


def review(conn, reviewer: int, deal_id: int, stars: int, text: str = "", t=None) -> dict:
    t = now() if t is None else int(t)
    if stars not in REP_STARS:
        raise GameError("Оценка: от 1 до 5 звёзд.")
    d = conn.execute("SELECT * FROM deals WHERE id=?", (deal_id,)).fetchone()
    if d is None or reviewer not in (d["seller_id"], d["buyer_id"]):
        raise GameError("Оценить можно только собственную завершённую сделку.")
    if t - d["created_at"] > REP_REVIEW_WINDOW:
        raise GameError("Срок оценки сделки (14 дней) истёк.")
    target = d["buyer_id"] if reviewer == d["seller_id"] else d["seller_id"]
    if conn.execute("SELECT 1 FROM reviews WHERE deal_id=? AND reviewer_id=?", (deal_id, reviewer)).fetchone():
        raise GameError("Ты уже оценил эту сделку. Оценку нельзя менять.")
    delta = REP_STARS[stars]
    if score(conn, reviewer) < 25:
        delta = delta // 2 if delta > 0 else -((-delta) // 2)             # оценки игроков с низким доверием весят вдвое меньше
    pair = conn.execute("SELECT 1 FROM reviews WHERE reviewer_id=? AND target_id=? AND status='active' AND delta<>0 AND created_at>=?", (reviewer, target, t - REP_REVIEW_PAIR_DAYS * 86400)).fetchone()
    if pair:
        delta = 0                                                          # одного и того же игрока оцениваем «в репутацию» раз в 30 дней
    if delta < 0:
        lost = conn.execute("SELECT COALESCE(SUM(delta),0) FROM rep_log WHERE user_id=? AND reason='review' AND delta<0 AND created_at>=?", (target, t - 86400)).fetchone()[0]
        delta = min(0, max(delta, -REP_REVIEW_NEG_DAILY_CAP - lost))      # массовая атака отзывами не обнуляет репутацию
    rid = conn.execute("INSERT INTO reviews(deal_id,reviewer_id,target_id,stars,text,delta,created_at) VALUES(?,?,?,?,?,?,?)",
                       (deal_id, reviewer, target, stars, text[:200].strip(), delta, t)).lastrowid
    if delta:
        _apply(conn, target, delta, "review", f"review:{rid}", None, t, capped=delta > 0)
    mutual = conn.execute("SELECT COUNT(*) FROM reviews WHERE created_at>=? AND status='active' AND ((reviewer_id=? AND target_id=?) OR (reviewer_id=? AND target_id=?))",
                          (t - 30 * 86400, reviewer, target, target, reviewer)).fetchone()[0]
    if mutual >= REP_RING_FLAG:
        antifraud.raise_flag(conn, reviewer, "review_ring", "medium", f"{mutual} взаимных оценок с игроком {target} за 30 дней", f"review:{rid}", t)
    counters.bump(conn, reviewer, "reviews_given")
    return {"id": rid, "target": target, "delta": delta}


def reviews_of(conn, uid: int, limit: int = 8):
    return conn.execute("SELECT r.*, u.first_name AS reviewer_name FROM reviews r LEFT JOIN users u ON u.user_id=r.reviewer_id WHERE r.target_id=? AND r.status='active' ORDER BY r.id DESC LIMIT ?", (uid, limit)).fetchall()


def stats(conn, uid: int) -> dict:
    row = conn.execute("SELECT COUNT(*), COALESCE(AVG(stars),0) FROM reviews WHERE target_id=? AND status='active'", (uid,)).fetchone()
    return {"reviews": row[0], "avg": round(row[1], 2), "deals": conn.execute("SELECT COUNT(*) FROM deals WHERE seller_id=? OR buyer_id=?", (uid, uid)).fetchone()[0]}


def report_review(conn, reporter: int, review_id: int, reason: str) -> None:
    r = conn.execute("SELECT * FROM reviews WHERE id=?", (review_id,)).fetchone()
    if r is None or r["target_id"] != reporter:
        raise GameError("Пожаловаться можно только на оценку, которую получил ты сам.")
    if not reason.strip():
        raise GameError("Опиши причину жалобы.")
    if conn.execute("INSERT OR IGNORE INTO review_reports(review_id,reporter_id,reason,created_at) VALUES(?,?,?,?)", (review_id, reporter, reason[:300], now())).rowcount != 1:
        raise GameError("Ты уже жаловался на эту оценку.")


def appeal(conn, uid: int, text: str) -> int:
    if len(text.strip()) < 10:
        raise GameError("Опиши ситуацию подробнее (от 10 символов).")
    if conn.execute("SELECT 1 FROM appeals WHERE user_id=? AND status='open'", (uid,)).fetchone():
        raise GameError("У тебя уже есть необработанная апелляция.")
    return conn.execute("INSERT INTO appeals(user_id,text,created_at) VALUES(?,?,?)", (uid, text[:500], now())).lastrowid


# ---------- «Путь к уважению» ----------
def _quest_row(conn, uid, quest, t):
    row = conn.execute("SELECT * FROM rep_quests WHERE user_id=? AND quest=?", (uid, quest)).fetchone()
    if row is None:
        base = counters.all_stats(conn, uid).get("daily_claimed", 0)
        conn.execute("INSERT INTO rep_quests(user_id,quest,started_at,baseline) VALUES(?,?,?,?)", (uid, quest, t, base))
        row = conn.execute("SELECT * FROM rep_quests WHERE user_id=? AND quest=?", (uid, quest)).fetchone()
    return row


def path_progress(conn, uid: int, t=None) -> list:
    t = now() if t is None else int(t)
    out = []
    for quest, (name, desc, reward, cooldown_days) in REP_QUESTS.items():
        row = _quest_row(conn, uid, quest, t)
        since = row["started_at"]
        deals = conn.execute("SELECT * FROM deals WHERE (seller_id=? OR buyer_id=?) AND created_at>=? AND counted=1", (uid, uid, since)).fetchall()
        if quest == "honest_deals":
            partners = {d["buyer_id"] if d["seller_id"] == uid else d["seller_id"] for d in deals}
            cur, goal, ok = len(deals), 5, len(deals) >= 5 and len(partners) >= 3
        elif quest == "steady_play":
            cur, goal = counters.all_stats(conn, uid).get("daily_claimed", 0) - row["baseline"], 7
            ok = cur >= goal
        else:
            bad = conn.execute("SELECT 1 FROM reviews WHERE target_id=? AND stars<3 AND status='active' AND created_at>=?", (uid, since)).fetchone()
            cur, goal, ok = len(deals), 10, len(deals) >= 10 and not bad
        wait = 0
        if row["last_completed_at"]:
            wait = max(0, row["last_completed_at"] + cooldown_days * 86400 - t)
        out.append({"quest": quest, "name": name, "desc": desc, "reward": reward, "progress": min(cur, goal), "goal": goal, "ready": ok and wait == 0, "wait": wait, "done": row["completed_count"]})
    return out


def path_claim(conn, uid: int, quest: str, t=None) -> int:
    t = now() if t is None else int(t)
    if quest not in REP_QUESTS:
        raise GameError("Неизвестное задание.")
    item = next(q for q in path_progress(conn, uid, t) if q["quest"] == quest)
    if item["wait"]:
        raise GameError("Это задание можно выполнить снова позже.")
    if not item["ready"]:
        raise GameError("Условия задания ещё не выполнены.")
    base = counters.all_stats(conn, uid).get("daily_claimed", 0)
    cur = conn.execute("UPDATE rep_quests SET completed_count=completed_count+1, last_completed_at=?, started_at=?, baseline=? WHERE user_id=? AND quest=? AND (last_completed_at IS NULL OR last_completed_at<?)",
                       (t, t, base, uid, quest, t))
    if cur.rowcount != 1:
        raise GameError("Награда уже получена.")
    _apply(conn, uid, REP_QUESTS[quest][2], "path", f"quest:{quest}", None, t, capped=False)
    return REP_QUESTS[quest][2]


# ---------- админ (права проверяет admin.service) ----------
def admin_adjust(conn, admin_id: int, uid: int, delta: int, reason: str) -> int:
    if not reason or reason.strip() in ("", "—"):
        raise GameError("Для ручного изменения репутации обязательно укажи причину.")
    if delta == 0 or abs(delta) > 100:
        raise GameError("Изменение: от −100 до 100, не ноль.")
    return _apply(conn, uid, delta, "admin", reason[:120], f"admin:{admin_id}", capped=False)


def admin_remove_review(conn, admin_id: int, review_id: int, reason: str) -> int:
    r = conn.execute("SELECT * FROM reviews WHERE id=?", (review_id,)).fetchone()
    if r is None or r["status"] != "active":
        raise GameError("Оценка не найдена или уже удалена.")
    conn.execute("UPDATE reviews SET status='removed' WHERE id=? AND status='active'", (review_id,))
    conn.execute("UPDATE review_reports SET status='resolved' WHERE review_id=?", (review_id,))
    if r["delta"]:
        _apply(conn, r["target_id"], -r["delta"], "review_removed", f"review:{review_id}", f"admin:{admin_id}", capped=False)
    return r["target_id"]
