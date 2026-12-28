"""VIP: шесть уровней. У игрока всегда один уровень (users.vip), бонусы не суммируются. Всё пишется в vip_history."""
from guro_errors import GameError
import guro_game_counters as counters
import guro_game_credits as credits
import guro_game_reputation as reputation
from guro_game_data import VIP_LEVELS, VIP_SECRET_VALUE, VIP_TRANSFER_HOLD
from guro_game_economy import get_user, now, require_user


def level_of(conn, uid: int) -> int:
    user = get_user(conn, uid)
    return min(6, max(0, user["vip"] or 0)) if user else 0


def name(level: int) -> str:
    return VIP_LEVELS[level][0] if level in VIP_LEVELS else "нет"


def perks(level: int) -> dict:
    if level not in VIP_LEVELS:
        return {"slots": 0, "income": 0, "mine": 0, "daily": 0, "production": 0}
    _, _, slots, income, mine, daily, production = VIP_LEVELS[level]
    return {"slots": slots, "income": income, "mine": mine, "daily": daily, "production": production}


def value(level: int) -> int:
    if level not in VIP_LEVELS:
        return 0
    return VIP_LEVELS[level][1] or VIP_SECRET_VALUE


def _set(conn, uid: int, new: int, kind: str, partner=None, t=None):
    old = level_of(conn, uid)
    conn.execute("UPDATE users SET vip=? WHERE user_id=?", (new, uid))
    conn.execute("INSERT INTO vip_history(user_id,old_level,new_level,kind,partner_id,created_at) VALUES(?,?,?,?,?,?)",
                 (uid, old, new, kind, partner, now() if t is None else t))


def history(conn, uid: int, limit: int = 8):
    return conn.execute("SELECT * FROM vip_history WHERE user_id=? ORDER BY id DESC LIMIT ?", (uid, limit)).fetchall()


def upgrade_price(current: int, target: int) -> int:
    price = VIP_LEVELS[target][1]
    return price - value(current) if current else price


def buy(conn, uid: int, level: int, t=None) -> int:
    """Покупка (или повышение с доплатой разницы) за кредиты. Тот же или низший уровень купить нельзя."""
    require_user(conn, uid)
    if level not in VIP_LEVELS or VIP_LEVELS[level][1] is None:
        raise GameError("Этот VIP не продаётся. Секретный VIP можно получить только из редких кейсов и событий.")
    current = level_of(conn, uid)
    if current >= level:
        raise GameError(f"У тебя уже {name(current)} VIP — этот или более высокий уровень.")
    price = upgrade_price(current, level)
    credits.adjust(conn, uid, -price, f"vip_buy:{level}")
    _set(conn, uid, level, "buy", None, t)
    counters.bump(conn, uid, "vip_bought")
    return price


def grant(conn, uid: int, level: int, kind: str, t=None) -> int:
    """Выдача из кейса/события. Дубль или низший уровень → компенсация кредитами (половина ценности). Возвращает компенсацию."""
    require_user(conn, uid)
    if level not in VIP_LEVELS:
        raise GameError("Неизвестный уровень VIP.")
    if level_of(conn, uid) >= level:
        comp = value(level) // 2
        credits.adjust(conn, uid, comp, f"vip_compensation:{level}")
        return comp
    _set(conn, uid, level, kind, None, t)
    return 0


def transfer(conn, from_id: int, to_id: int, t=None) -> int:
    """Передача VIP: отправитель теряет уровень, получатель получает его. Только тому, у кого уровень ниже."""
    t = now() if t is None else int(t)
    if from_id == to_id:
        raise GameError("Нельзя передать VIP самому себе.")
    require_user(conn, from_id)
    if get_user(conn, to_id) is None:
        raise GameError("Получатель не зарегистрирован в игре.")
    level = level_of(conn, from_id)
    if not level:
        raise GameError("У тебя нет VIP.")
    if level_of(conn, to_id) >= level:
        raise GameError("У получателя уже такой же или более высокий VIP.")
    reputation.require(conn, from_id, "transfer", 0)
    got = conn.execute("SELECT created_at FROM vip_history WHERE user_id=? AND new_level=? ORDER BY id DESC LIMIT 1", (from_id, level)).fetchone()
    if got and t - got["created_at"] < VIP_TRANSFER_HOLD:
        raise GameError("Передать VIP можно не раньше чем через сутки после получения.")
    _set(conn, from_id, 0, "gift_out", to_id, t)
    _set(conn, to_id, level, "gift_in", from_id, t)
    return level
