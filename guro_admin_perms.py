"""Роли и права. Проверяются на стороне сервера в каждой операции, а не только скрытием кнопок.
Владельцы задаются переменной окружения ADMIN_IDS; остальные роли хранятся в таблице admins."""
from guro_errors import GameError
from guro_game_data import PERMS, ROLE_RANK, ROLE_TITLES, ROLES
from guro_game_economy import now

OWNERS = frozenset()


def configure(owners) -> None:
    global OWNERS
    OWNERS = frozenset(int(x) for x in owners)


def role_of(conn, uid: int):
    if uid in OWNERS:
        return "owner"
    row = conn.execute("SELECT role FROM admins WHERE user_id=?", (uid,)).fetchone()
    return row["role"] if row and row["role"] in PERMS else None


def can(role, perm: str) -> bool:
    if role is None:
        return False
    perms = PERMS.get(role, set())
    return "*" in perms or perm in perms


def require(conn, uid: int, perm: str) -> str:
    role = role_of(conn, uid)
    if not can(role, perm):
        raise GameError("⛔ Недостаточно прав для этого действия.")
    return role


def guard_target(conn, admin_id: int, target_id: int) -> None:
    """Нельзя применять наказания/изъятия к сотрудникам того же или более высокого ранга."""
    mine, theirs = role_of(conn, admin_id), role_of(conn, target_id)
    if theirs and ROLE_RANK[theirs] >= ROLE_RANK[mine]:
        raise GameError("Нельзя применять это к сотруднику того же или более высокого ранга.")


def list_roles(conn):
    rows = conn.execute("SELECT user_id, role, added_by, added_at FROM admins ORDER BY added_at").fetchall()
    return [(uid, "owner", None) for uid in sorted(OWNERS)] + [(r["user_id"], r["role"], r["added_by"]) for r in rows]


def set_role(conn, owner_id: int, uid: int, role: str) -> None:
    require(conn, owner_id, "role.manage")
    if role not in ROLES or role == "owner":
        raise GameError("Роль: chief, admin или moderator. Владельцы задаются через ADMIN_IDS.")
    if uid in OWNERS:
        raise GameError("Владельца менять нельзя.")
    if conn.execute("SELECT 1 FROM users WHERE user_id=?", (uid,)).fetchone() is None:
        raise GameError("Игрок должен хотя бы раз запустить бота.")
    conn.execute(
        "INSERT INTO admins(user_id,role,added_by,added_at) VALUES(?,?,?,?) "
        "ON CONFLICT(user_id) DO UPDATE SET role=excluded.role, added_by=excluded.added_by",
        (uid, role, owner_id, now()),
    )


def del_role(conn, owner_id: int, uid: int) -> None:
    require(conn, owner_id, "role.manage")
    if uid in OWNERS:
        raise GameError("Владельца удалить нельзя.")
    if conn.execute("DELETE FROM admins WHERE user_id=?", (uid,)).rowcount != 1:
        raise GameError("У этого игрока нет роли.")


def title(role) -> str:
    return ROLE_TITLES.get(role, "—")
