"""Корпорации. Казна меняется только здесь, каждое изменение пишется в неизменяемый corp_log.
Одна корпорация на игрока, задержка после выхода/исключения, создание — платно и с условиями."""
import re

from guro_errors import GameError
import guro_game_news as news
import guro_game_reputation as reputation
from guro_game_data import BUSINESSES, CORP_BASE_MEMBERS, CORP_CHAMP_KEYS, CORP_CHAMP_REWARDS, CORP_CREATE_COST, CORP_INVITE_TTL, CORP_LEAVE_COOLDOWN, CORP_LOGOS, CORP_MAX_LEVEL, CORP_MEMBERS_PER_LEVEL, CORP_MIN_CHAMP_MEMBERS, CORP_MIN_LEVEL, CORP_MIN_REP, CORP_QUESTS, CORP_ROLES, INCOME_CYCLE, INCOME_MAX_CYCLES
from guro_game_economy import add_money, now, require_user, spend_money

_NAME_RE = re.compile(r"^[A-Za-zА-Яа-яЁё0-9][A-Za-zА-Яа-яЁё0-9 \-]{1,22}[A-Za-zА-Яа-яЁё0-9]$")
DAY = 86400


def rank(role: str) -> int:
    return CORP_ROLES.get(role, 0)


def cap(level: int) -> int:
    return CORP_BASE_MEMBERS + CORP_MEMBERS_PER_LEVEL * (level - 1)


def upgrade_cost(level: int) -> int:
    return 1_000_000 * level * level


def get(conn, corp_id: int):
    return conn.execute("SELECT * FROM corporations WHERE id=?", (corp_id,)).fetchone()


def membership(conn, uid: int):
    return conn.execute("SELECT m.*, c.name AS corp_name, c.level AS corp_level, c.status AS corp_status FROM corp_members m "
                        "JOIN corporations c ON c.id=m.corp_id WHERE m.user_id=?", (uid,)).fetchone()


def members(conn, corp_id: int):
    return conn.execute("SELECT m.*, u.first_name FROM corp_members m LEFT JOIN users u ON u.user_id=m.user_id WHERE m.corp_id=? "
                        "ORDER BY CASE m.role WHEN 'president' THEN 5 WHEN 'vice' THEN 4 WHEN 'director' THEN 3 WHEN 'manager' THEN 2 ELSE 1 END DESC, m.contributed DESC",
                        (corp_id,)).fetchall()


def count(conn, corp_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM corp_members WHERE corp_id=?", (corp_id,)).fetchone()[0]


def _log(conn, corp_id, uid, kind, amount=0, note=None, t=None):
    c = get(conn, corp_id)
    conn.execute("INSERT INTO corp_log(corp_id,user_id,kind,amount,treasury_after,note,created_at) VALUES(?,?,?,?,?,?,?)",
                 (corp_id, uid, kind, amount, c["treasury"] if c else 0, note, now() if t is None else t))


def log_page(conn, corp_id: int, limit: int = 10):
    return conn.execute("SELECT l.*, u.first_name FROM corp_log l LEFT JOIN users u ON u.user_id=l.user_id WHERE l.corp_id=? ORDER BY l.id DESC LIMIT ?",
                        (corp_id, limit)).fetchall()


def _need(conn, uid: int, min_role: str):
    m = membership(conn, uid)
    if m is None or m["corp_status"] != "active":
        raise GameError("Ты не состоишь в корпорации.")
    if rank(m["role"]) < rank(min_role):
        raise GameError("Для этого действия не хватает должности.")
    return m


def _free_to_join(conn, uid: int, t: int):
    if membership(conn, uid) is not None:
        raise GameError("Игрок уже состоит в корпорации.")
    cd = conn.execute("SELECT until FROM corp_cooldowns WHERE user_id=?", (uid,)).fetchone()
    if cd and cd["until"] > t:
        raise GameError("После выхода или исключения вступить в корпорацию можно через сутки.")


def _set_cooldown(conn, uid: int, t: int):
    conn.execute("INSERT INTO corp_cooldowns(user_id,until) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET until=excluded.until", (uid, t + CORP_LEAVE_COOLDOWN))


def create(conn, uid: int, name: str, description: str = "", logo: str = "🏛", t=None) -> int:
    t = now() if t is None else int(t)
    user = require_user(conn, uid)
    name = " ".join(name.split())
    if not _NAME_RE.match(name):
        raise GameError("Название: 3–24 символа, буквы и цифры, пробел и дефис.")
    if logo not in CORP_LOGOS:
        raise GameError("Логотип: " + " ".join(CORP_LOGOS))
    if user["level"] < CORP_MIN_LEVEL:
        raise GameError(f"Создать корпорацию можно с уровня {CORP_MIN_LEVEL}.")
    if reputation.score(conn, uid) < CORP_MIN_REP:
        raise GameError(f"Нужна репутация не ниже {CORP_MIN_REP}.")
    _free_to_join(conn, uid, t)
    # ulower: сравнение без учёта регистра и для русских букв
    if conn.execute("SELECT 1 FROM corporations WHERE ulower(name)=ulower(?) AND status='active'", (name,)).fetchone():
        raise GameError("Корпорация с таким названием уже есть.")
    spend_money(conn, uid, CORP_CREATE_COST, "corp_create")
    cid = conn.execute("INSERT INTO corporations(name,description,logo,president_id,created_at) VALUES(?,?,?,?,?)",
                       (name, description[:200], logo, uid, t)).lastrowid
    conn.execute("INSERT INTO corp_members(user_id,corp_id,role,joined_at) VALUES(?,?,'president',?)", (uid, cid, t))
    _log(conn, cid, uid, "create", 0, f"основана игроком {uid}", t)
    return cid


def _distribute(conn, corp_id: int, t: int, why: str) -> int:
    c = get(conn, corp_id)
    mem = members(conn, corp_id)
    pool, total = c["treasury"], sum(m["contributed"] for m in mem)
    if pool <= 0:
        return 0
    paid = 0
    for m in mem:
        share = pool * m["contributed"] // total if total else 0
        if share:
            add_money(conn, m["user_id"], share, f"corp_payout:{corp_id}")
            paid += share
    if pool - paid:
        add_money(conn, c["president_id"], pool - paid, f"corp_payout:{corp_id}")
    conn.execute("UPDATE corporations SET treasury=0 WHERE id=?", (corp_id,))
    _log(conn, corp_id, None, "payout", -pool, why, t)
    return pool


def disband(conn, uid, t=None, corp_id=None, forced=False) -> int:
    t = now() if t is None else int(t)
    if forced:
        c = get(conn, corp_id)
        if c is None or c["status"] != "active":
            raise GameError("Корпорация не найдена.")
    else:
        c = get(conn, _need(conn, uid, "president")["corp_id"])
    if conn.execute("SELECT 1 FROM corp_businesses WHERE corp_id=?", (c["id"],)).fetchone():
        raise GameError("Сначала продайте корпоративные предприятия.")
    paid = _distribute(conn, c["id"], t, "распределение казны при роспуске по вкладам")
    conn.execute("UPDATE corporations SET status='disbanded' WHERE id=?", (c["id"],))
    _log(conn, c["id"], uid, "disband", 0, "роспуск администрацией" if forced else "роспуск", t)
    conn.execute("DELETE FROM corp_members WHERE corp_id=?", (c["id"],))
    return paid


def invite(conn, actor: int, target: int, t=None) -> int:
    t = now() if t is None else int(t)
    c = get(conn, _need(conn, actor, "manager")["corp_id"])
    if conn.execute("SELECT 1 FROM users WHERE user_id=?", (target,)).fetchone() is None:
        raise GameError("Игрок не зарегистрирован.")
    _free_to_join(conn, target, t)
    if count(conn, c["id"]) >= cap(c["level"]):
        raise GameError(f"Корпорация заполнена ({cap(c['level'])}). Улучшите её.")
    conn.execute("UPDATE corp_invites SET status='expired' WHERE corp_id=? AND user_id=? AND status='pending' AND created_at<?", (c["id"], target, t - CORP_INVITE_TTL))
    if conn.execute("SELECT 1 FROM corp_invites WHERE corp_id=? AND user_id=? AND status='pending'", (c["id"], target)).fetchone():
        raise GameError("Приглашение уже отправлено.")
    iid = conn.execute("INSERT INTO corp_invites(corp_id,user_id,invited_by,created_at) VALUES(?,?,?,?)", (c["id"], target, actor, t)).lastrowid
    _log(conn, c["id"], actor, "invite", 0, f"приглашён игрок {target}", t)
    return iid


def _join(conn, corp_id: int, uid: int, t: int, via: str):
    c = get(conn, corp_id)
    if c is None or c["status"] != "active":
        raise GameError("Корпорация не найдена.")
    _free_to_join(conn, uid, t)
    if count(conn, corp_id) >= cap(c["level"]):
        raise GameError("В корпорации нет мест.")
    conn.execute("INSERT INTO corp_members(user_id,corp_id,role,joined_at) VALUES(?,?,'member',?)", (uid, corp_id, t))
    conn.execute("UPDATE corp_requests SET status='cancelled' WHERE user_id=? AND status='pending'", (uid,))
    conn.execute("UPDATE corp_invites SET status='cancelled' WHERE user_id=? AND status='pending' AND corp_id<>?", (uid, corp_id))
    _log(conn, corp_id, uid, "join", 0, via, t)


def respond_invite(conn, uid: int, invite_id: int, accept: bool, t=None):
    t = now() if t is None else int(t)
    inv = conn.execute("SELECT * FROM corp_invites WHERE id=?", (invite_id,)).fetchone()
    if inv is None or inv["user_id"] != uid or inv["status"] != "pending":
        raise GameError("Приглашение не найдено или уже обработано.")
    if t - inv["created_at"] > CORP_INVITE_TTL:
        raise GameError("Срок приглашения истёк.")
    if not accept:
        conn.execute("UPDATE corp_invites SET status='declined' WHERE id=? AND status='pending'", (invite_id,))
        return None
    if conn.execute("UPDATE corp_invites SET status='accepted' WHERE id=? AND status='pending'", (invite_id,)).rowcount != 1:
        raise GameError("Приглашение уже обработано.")
    _join(conn, inv["corp_id"], uid, t, "по приглашению")
    return inv["corp_id"]


def invites_for(conn, uid: int, t=None):
    t = now() if t is None else int(t)
    return conn.execute("SELECT i.*, c.name AS corp_name, c.logo AS logo FROM corp_invites i JOIN corporations c ON c.id=i.corp_id "
                        "WHERE i.user_id=? AND i.status='pending' AND i.created_at>=? AND c.status='active' ORDER BY i.id DESC",
                        (uid, t - CORP_INVITE_TTL)).fetchall()


def request_join(conn, uid: int, corp_id: int, text: str = "", t=None) -> int:
    t = now() if t is None else int(t)
    require_user(conn, uid)
    c = get(conn, corp_id)
    if c is None or c["status"] != "active":
        raise GameError("Корпорация не найдена.")
    _free_to_join(conn, uid, t)
    if conn.execute("SELECT 1 FROM corp_requests WHERE corp_id=? AND user_id=? AND status='pending'", (corp_id, uid)).fetchone():
        raise GameError("Заявка уже подана.")
    return conn.execute("INSERT INTO corp_requests(corp_id,user_id,text,created_at) VALUES(?,?,?,?)", (corp_id, uid, text[:150], t)).lastrowid


def requests_of(conn, corp_id: int):
    return conn.execute("SELECT r.*, u.first_name FROM corp_requests r LEFT JOIN users u ON u.user_id=r.user_id WHERE r.corp_id=? AND r.status='pending' ORDER BY r.id",
                        (corp_id,)).fetchall()


def respond_request(conn, actor: int, request_id: int, accept: bool, t=None):
    t = now() if t is None else int(t)
    m = _need(conn, actor, "manager")
    r = conn.execute("SELECT * FROM corp_requests WHERE id=?", (request_id,)).fetchone()
    if r is None or r["corp_id"] != m["corp_id"] or r["status"] != "pending":
        raise GameError("Заявка не найдена или уже обработана.")
    if conn.execute("UPDATE corp_requests SET status=? WHERE id=? AND status='pending'", ("accepted" if accept else "declined", request_id)).rowcount != 1:
        raise GameError("Заявка уже обработана.")
    if accept:
        _join(conn, m["corp_id"], r["user_id"], t, f"по заявке, принял {actor}")
    return r["user_id"]


def leave(conn, uid: int, t=None):
    t = now() if t is None else int(t)
    m = _need(conn, uid, "member")
    if m["role"] == "president":
        raise GameError("Президент не может выйти: передайте пост (/corppresident) или распустите корпорацию.")
    conn.execute("DELETE FROM corp_members WHERE user_id=?", (uid,))
    _set_cooldown(conn, uid, t)
    _log(conn, m["corp_id"], uid, "leave", 0, "вышел из корпорации", t)


def kick(conn, actor: int, target: int, t=None):
    t = now() if t is None else int(t)
    a = _need(conn, actor, "director")
    tm = membership(conn, target)
    if tm is None or tm["corp_id"] != a["corp_id"]:
        raise GameError("Этот игрок не в твоей корпорации.")
    if rank(a["role"]) <= rank(tm["role"]):
        raise GameError("Нельзя исключить участника той же или более высокой должности.")
    conn.execute("DELETE FROM corp_members WHERE user_id=?", (target,))
    _set_cooldown(conn, target, t)
    _log(conn, a["corp_id"], actor, "kick", 0, f"исключён игрок {target}", t)


def set_role(conn, actor: int, target: int, role: str, t=None):
    a = _need(conn, actor, "vice")
    if role not in CORP_ROLES or role == "president":
        raise GameError("Должность: vice, director, manager, member. Передача президентства: /corppresident.")
    tm = membership(conn, target)
    if tm is None or tm["corp_id"] != a["corp_id"] or target == actor:
        raise GameError("Этот игрок не в твоей корпорации.")
    if rank(a["role"]) <= rank(tm["role"]) or rank(role) >= rank(a["role"]):
        raise GameError("Можно назначать только должности ниже своей и только тем, кто ниже тебя.")
    conn.execute("UPDATE corp_members SET role=? WHERE user_id=?", (role, target))
    _log(conn, a["corp_id"], actor, "role", 0, f"игрок {target}: {tm['role']} → {role}", t)


def transfer_presidency(conn, uid: int, target: int, t=None):
    a = _need(conn, uid, "president")
    tm = membership(conn, target)
    if tm is None or tm["corp_id"] != a["corp_id"] or target == uid:
        raise GameError("Этот игрок не в твоей корпорации.")
    conn.execute("UPDATE corp_members SET role='vice' WHERE user_id=?", (uid,))
    conn.execute("UPDATE corp_members SET role='president' WHERE user_id=?", (target,))
    conn.execute("UPDATE corporations SET president_id=? WHERE id=?", (target, a["corp_id"]))
    _log(conn, a["corp_id"], uid, "presidency", 0, f"президентство передано игроку {target}", t)


def set_description(conn, uid: int, text: str):
    a = _need(conn, uid, "vice")
    conn.execute("UPDATE corporations SET description=? WHERE id=?", (text[:200], a["corp_id"]))


def deposit(conn, uid: int, amount: int, t=None) -> int:
    m = _need(conn, uid, "member")
    if amount <= 0:
        raise GameError("Сумма должна быть положительной.")
    spend_money(conn, uid, amount, f"corp_deposit:{m['corp_id']}")
    conn.execute("UPDATE corporations SET treasury=treasury+? WHERE id=?", (amount, m["corp_id"]))
    conn.execute("UPDATE corp_members SET contributed=contributed+? WHERE user_id=?", (amount, uid))
    _log(conn, m["corp_id"], uid, "deposit", amount, None, t)
    return get(conn, m["corp_id"])["treasury"]


def _spend(conn, corp_id: int, amount: int, uid: int, kind: str, note: str, t):
    if conn.execute("UPDATE corporations SET treasury=treasury-? WHERE id=? AND treasury>=?", (amount, corp_id, amount)).rowcount != 1:
        raise GameError("В казне недостаточно средств.")
    _log(conn, corp_id, uid, kind, -amount, note, t)


def upgrade(conn, uid: int, t=None) -> int:
    c = get(conn, _need(conn, uid, "director")["corp_id"])
    if c["level"] >= CORP_MAX_LEVEL:
        raise GameError("Достигнут максимальный уровень корпорации.")
    _spend(conn, c["id"], upgrade_cost(c["level"]), uid, "upgrade", f"уровень {c['level'] + 1}", t)
    conn.execute("UPDATE corporations SET level=level+1 WHERE id=? AND level=?", (c["id"], c["level"]))
    return c["level"] + 1


def _cycles(last_claim: int, t: int) -> int:
    return min(INCOME_MAX_CYCLES, max(0, (t - last_claim) // INCOME_CYCLE))


def businesses_of(conn, corp_id: int, t=None):
    t = now() if t is None else int(t)
    out = []
    for b in conn.execute("SELECT * FROM corp_businesses WHERE corp_id=? ORDER BY id", (corp_id,)).fetchall():
        spec = BUSINESSES.get(b["name"], {"income": 0, "price": 0})
        out.append({**dict(b), "income": spec["income"], "pending": spec["income"] * _cycles(b["last_claim"], t), "price": spec["price"]})
    return out


def buy_business(conn, uid: int, name: str, t=None) -> int:
    t = now() if t is None else int(t)
    c = get(conn, _need(conn, uid, "director")["corp_id"])
    spec = BUSINESSES.get(name)
    if spec is None:
        raise GameError("Такого предприятия нет.")
    if conn.execute("SELECT COUNT(*) FROM corp_businesses WHERE corp_id=?", (c["id"],)).fetchone()[0] >= c["level"] * 2:
        raise GameError(f"Лимит корпоративных предприятий: {c['level'] * 2} (растёт с уровнем).")
    _spend(conn, c["id"], spec["price"], uid, "business_buy", name, t)
    return conn.execute("INSERT INTO corp_businesses(corp_id,name,last_claim,bought_by,created_at) VALUES(?,?,?,?,?)", (c["id"], name, t, uid, t)).lastrowid


def collect_businesses(conn, uid: int, t=None) -> int:
    t = now() if t is None else int(t)
    m = _need(conn, uid, "director")
    total = 0
    for b in businesses_of(conn, m["corp_id"], t):
        cycles = _cycles(b["last_claim"], t)
        if cycles and conn.execute("UPDATE corp_businesses SET last_claim=? WHERE id=? AND last_claim=?",
                                   (b["last_claim"] + cycles * INCOME_CYCLE, b["id"], b["last_claim"])).rowcount == 1:
            total += b["income"] * cycles
    if total <= 0:
        raise GameError("Пока нечего собирать.")
    conn.execute("UPDATE corporations SET treasury=treasury+? WHERE id=?", (total, m["corp_id"]))
    _log(conn, m["corp_id"], uid, "business_income", total, None, t)
    return total


def sell_business(conn, uid: int, biz_id: int, t=None) -> int:
    m = _need(conn, uid, "director")
    b = conn.execute("SELECT * FROM corp_businesses WHERE id=? AND corp_id=?", (biz_id, m["corp_id"])).fetchone()
    if b is None or conn.execute("DELETE FROM corp_businesses WHERE id=?", (biz_id,)).rowcount != 1:
        raise GameError("Предприятие не найдено.")
    refund = BUSINESSES[b["name"]]["price"] * 70 // 100
    conn.execute("UPDATE corporations SET treasury=treasury+? WHERE id=?", (refund, m["corp_id"]))
    _log(conn, m["corp_id"], uid, "business_sell", refund, b["name"], t)
    return refund


def week_day(t: int) -> int:
    days = int(t) // DAY
    return days - ((days + 3) % 7)          # понедельник (1970-01-01 — четверг)


def metric(conn, corp_id: int, key, day_from: int, day_to: int = 10 ** 9) -> int:
    """Сумма реальных действий участников за период. Дни до вступления (включая день вступления) не считаются."""
    keys = (key,) if isinstance(key, str) else tuple(key)
    ph = ",".join("?" * len(keys))
    return conn.execute(
        f"SELECT COALESCE(SUM(s.value),0) FROM stat_daily s JOIN corp_members m ON m.user_id=s.user_id "
        f"WHERE m.corp_id=? AND s.key IN ({ph}) AND s.day>=? AND s.day<? AND s.day>CAST(m.joined_at/86400 AS INTEGER)",
        (corp_id, *keys, day_from, day_to)).fetchone()[0]


def quests_status(conn, corp_id: int, t=None):
    t = now() if t is None else int(t)
    wd, n = week_day(t), count(conn, corp_id)
    out = []
    for q, (name, key, per, base, per_member) in CORP_QUESTS.items():
        target = per * max(1, n)
        done = conn.execute("SELECT 1 FROM corp_quest_claims WHERE corp_id=? AND week_start=? AND quest=?", (corp_id, wd, q)).fetchone() is not None
        prog = metric(conn, corp_id, key, wd)
        out.append({"quest": q, "name": name, "progress": min(prog, target), "target": target, "claimed": done,
                    "ready": prog >= target and not done, "reward": base + per_member * n})
    return out


def claim_quest(conn, uid: int, quest: str, t=None) -> int:
    t = now() if t is None else int(t)
    m = _need(conn, uid, "director")
    item = next((q for q in quests_status(conn, m["corp_id"], t) if q["quest"] == quest), None)
    if item is None:
        raise GameError("Неизвестное задание.")
    if item["claimed"]:
        raise GameError("Награда за это задание на этой неделе уже получена.")
    if not item["ready"]:
        raise GameError("Условия задания ещё не выполнены.")
    conn.execute("INSERT INTO corp_quest_claims(corp_id,week_start,quest,claimed_by,reward,created_at) VALUES(?,?,?,?,?,?)",
                 (m["corp_id"], week_day(t), quest, uid, item["reward"], t))
    conn.execute("UPDATE corporations SET treasury=treasury+? WHERE id=?", (item["reward"], m["corp_id"]))
    _log(conn, m["corp_id"], uid, "quest", item["reward"], item["name"], t)
    return item["reward"]


def corp_reputation(conn, corp_id: int, t=None) -> int:
    """Средняя репутация участников; у новых и маленьких корпораций потолок ниже (накрутка фиктивными не проходит)."""
    t = now() if t is None else int(t)
    c = get(conn, corp_id)
    mem = members(conn, corp_id)
    if not mem:
        return 0
    avg = sum(reputation.score(conn, m["user_id"]) for m in mem) // len(mem)
    ceiling = 60 + (20 if t - c["created_at"] >= 7 * DAY else 0) + (20 if len(mem) >= 5 else 0)
    return max(1, min(avg, ceiling))


def settle_weekly(conn, t=None, notes=None):
    """Итоги прошедшей недели подводятся один раз; призы идут в казну."""
    t = now() if t is None else int(t)
    notes = [] if notes is None else notes
    prev = week_day(t) - 7
    if prev < 0 or conn.execute("SELECT 1 FROM corp_weekly WHERE week_start=? LIMIT 1", (prev,)).fetchone():
        return notes
    rows = [(metric(conn, c["id"], CORP_CHAMP_KEYS, prev, prev + 7), c["id"], c["name"])
            for c in conn.execute("SELECT id, name FROM corporations WHERE status='active'").fetchall()
            if count(conn, c["id"]) >= CORP_MIN_CHAMP_MEMBERS]
    rows.sort(key=lambda r: (-r[0], r[1]))
    for place, (score, cid, name) in enumerate(rows, 1):
        reward = CORP_CHAMP_REWARDS[place - 1] if place <= len(CORP_CHAMP_REWARDS) and score > 0 else 0
        if conn.execute("INSERT OR IGNORE INTO corp_weekly(week_start,corp_id,score,place,reward) VALUES(?,?,?,?,?)", (prev, cid, score, place, reward)).rowcount != 1:
            continue
        if reward:
            conn.execute("UPDATE corporations SET treasury=treasury+? WHERE id=?", (reward, cid))
            _log(conn, cid, None, "championship", reward, f"место {place}, очки {score}", t)
            news.publish(conn, "record", f"🏆 Корпорация «{name}» — {place} место недели", f"Очки: {score}. Приз {reward} G в казну.",
                         "events", f"corp:{cid}", f"corpweek:{prev}:{cid}")
            for m in members(conn, cid):
                notes.append((m["user_id"], f"🏆 Ваша корпорация «{name}» заняла {place} место в недельном чемпионате! Приз {reward} G в казну."))
    if not rows:
        conn.execute("INSERT OR IGNORE INTO corp_weekly(week_start,corp_id,score,place,reward) VALUES(?,0,0,0,0)", (prev,))
    return notes


def ranking(conn, kind: str = "treasury", limit: int = 10):
    sql = {"treasury": "c.treasury", "level": "c.level*1000000000000+c.treasury", "members": "(SELECT COUNT(*) FROM corp_members m WHERE m.corp_id=c.id)",
           "contrib": "(SELECT COALESCE(SUM(contributed),0) FROM corp_members m WHERE m.corp_id=c.id)",
           "business": "(SELECT COUNT(*) FROM corp_businesses b WHERE b.corp_id=c.id)"}.get(kind, "c.treasury")
    return conn.execute(f"SELECT c.*, {sql} AS value, (SELECT COUNT(*) FROM corp_members m WHERE m.corp_id=c.id) AS members FROM corporations c "
                        f"WHERE c.status='active' ORDER BY value DESC, c.id LIMIT ?", (limit,)).fetchall()


def weekly_board(conn, limit: int = 5):
    prev = conn.execute("SELECT MAX(week_start) FROM corp_weekly WHERE corp_id>0").fetchone()[0]
    if prev is None:
        return None, []
    return prev, conn.execute("SELECT w.*, c.name AS name FROM corp_weekly w JOIN corporations c ON c.id=w.corp_id WHERE w.week_start=? ORDER BY w.place LIMIT ?",
                              (prev, limit)).fetchall()
