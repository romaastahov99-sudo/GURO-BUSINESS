import random

import guro_game_vip as vip
from guro_errors import GameError
import guro_game_catalog as catalog
import guro_game_counters as counters
import guro_game_inventory as inventory
import guro_game_progression as progression
import guro_game_settings as settings
from guro_game_data import CERTIFICATES, MINE_XP, MINING
from guro_game_economy import get_user, now, require_user


def roll(rng=random, enabled=None):
    """Случайная добыча. Отключённые админом предметы не выпадают (их шанс перераспределяется)."""
    table = [row for row in MINING if enabled is None or row[0] in enabled] or MINING[:1]
    total = sum(row[1] for row in table)
    r = rng.random() * total
    acc = 0.0
    for item, chance, low, high in table:
        acc += chance
        if r <= acc:
            return item, rng.randint(low, high)
    item, _, low, high = table[-1]
    return item, rng.randint(low, high)


def _certificate(rng):
    """Редкая находка: сертификат. Шансы в CERTIFICATES (стотысячные доли на один заход)."""
    r = rng.random() * 100_000
    acc = 0
    for cert_id, spec in sorted(CERTIFICATES.items(), key=lambda kv: kv[1][3]):
        acc += spec[3]
        if r < acc:
            return cert_id
    return None


def mine(conn, uid: int, rng=random, t=None, events=None, finds=None):
    """Один заход в шахту. Кулдаун проверяется и ставится одним атомарным UPDATE."""
    t = now() if t is None else int(t)
    require_user(conn, uid)
    cooldown = settings.get(conn, "mine_cooldown")
    cur = conn.execute(
        "UPDATE users SET last_mine=? WHERE user_id=? AND last_mine<=?",
        (t, uid, t - cooldown),
    )
    if cur.rowcount != 1:
        wait = cooldown - (t - get_user(conn, uid)["last_mine"])
        raise GameError(f"Шахта восстановится через {max(1, wait)} сек.")
    enabled = {r["id"] for r in conn.execute("SELECT id FROM items WHERE enabled=1")}
    item, qty = roll(rng, enabled)
    bonus = vip.perks(vip.level_of(conn, uid))["mine"]
    if bonus:
        extra, part = divmod(qty * bonus, 100)
        qty += extra + (1 if part and rng.random() < part / 100 else 0)
    inventory.add_item(conn, uid, item, qty, "mining")
    counters.bump(conn, uid, "mined_total", qty)
    counters.bump(conn, uid, f"mined:{item}", qty)
    counters.bump(conn, uid, "mine_actions")
    progression.add_xp(conn, uid, MINE_XP, events)
    cert = _certificate(rng)
    if cert and catalog.get(conn, cert) and catalog.get(conn, cert)["enabled"]:
        inventory.add_item(conn, uid, cert, 1, "mining_rare")
        if finds is not None:
            finds.append(CERTIFICATES[cert][0])
    return catalog.require(conn, item)["name"], qty
