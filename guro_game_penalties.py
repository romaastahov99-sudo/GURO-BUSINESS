"""Наказания. Блокировка (ban) и заморозка (freeze) отсекаются в middleware перед любым игровым действием."""
from guro_errors import GameError
from guro_game_data import PENALTY_KINDS
from guro_game_economy import now, require_user


def active_block(conn, uid: int, t=None):
    """Активная блокировка/заморозка игрока или None. Истёкшие автоматически закрываются."""
    t = now() if t is None else t
    conn.execute(
        "UPDATE penalties SET status='expired' WHERE user_id=? AND status='active' AND expires_at IS NOT NULL AND expires_at<=?",
        (uid, t),
    )
    return conn.execute(
        "SELECT * FROM penalties WHERE user_id=? AND status='active' AND kind IN ('ban','freeze') "
        "ORDER BY (expires_at IS NULL) DESC, expires_at DESC LIMIT 1",
        (uid,),
    ).fetchone()


def add(conn, admin_id: int, uid: int, kind: str, reason: str, seconds=None, evidence: str = ""):
    if kind not in PENALTY_KINDS:
        raise GameError("Неизвестный вид наказания.")
    require_user(conn, uid)
    t = now()
    expires = t + seconds if seconds else None
    cur = conn.execute(
        "INSERT INTO penalties(user_id,kind,reason,admin_id,created_at,expires_at,evidence) VALUES(?,?,?,?,?,?,?)",
        (uid, kind, reason, admin_id, t, expires, evidence),
    )
    return cur.lastrowid


def revoke(conn, admin_id: int, uid: int, kinds=("ban", "freeze")) -> int:
    t = now()
    cur = conn.execute(
        f"UPDATE penalties SET status='revoked', revoked_by=?, revoked_at=? WHERE user_id=? AND status='active' "
        f"AND kind IN ({','.join('?' * len(kinds))})",
        (admin_id, t, uid, *kinds),
    )
    return cur.rowcount


def list_for(conn, uid: int, limit: int = 10):
    return conn.execute("SELECT * FROM penalties WHERE user_id=? ORDER BY id DESC LIMIT ?", (uid, limit)).fetchall()


def list_active(conn, limit: int = 20):
    return conn.execute(
        "SELECT * FROM penalties WHERE status='active' AND kind IN ('ban','freeze') ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
