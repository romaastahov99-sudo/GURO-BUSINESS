"""Единая история игрока: деньги, предметы, действия администрации, наказания, подозрения."""
from guro_game_data import PAGE_SIZE
from guro_game_economy import now

FILTERS = ("all", "money", "items", "admin", "susp")
PERIODS = {"d": 86400, "w": 7 * 86400, "m": 30 * 86400, "a": None}

_SOURCES = {
    "money": ("SELECT created_at ts,'money' kind, field subject, delta, balance_after after, reason, "
              "COALESCE(actor,'') actor, COALESCE(op_id,'') op FROM ledger WHERE user_id=? AND created_at>=?"),
    "items": ("SELECT created_at ts,'item' kind, item_id subject, delta, amount_after after, reason, "
              "COALESCE(actor,'') actor, COALESCE(op_id,'') op FROM item_journal WHERE user_id=? AND created_at>=?"),
    "admin": ("SELECT created_at ts,'admin' kind, action subject, 0 delta, NULL after, "
              "COALESCE(reason,'')||' | '||COALESCE(old_value,'')||' → '||COALESCE(new_value,'') reason, "
              "'admin:'||admin_id actor, op_id op FROM admin_log WHERE target_id=? AND created_at>=?"),
    "pen": ("SELECT created_at ts,'pen' kind, kind subject, 0 delta, NULL after, reason, 'admin:'||admin_id actor, '' op "
            "FROM penalties WHERE user_id=? AND created_at>=?"),
    "flag": ("SELECT created_at ts,'flag' kind, rule subject, 0 delta, NULL after, detail reason, 'system' actor, "
             "COALESCE(op_id,'') op FROM flags WHERE user_id=? AND created_at>=?"),
}
_SOURCES["credits"] = ("SELECT created_at ts,'money' kind, 'credits' subject, delta, balance_after after, reason, "
                       "COALESCE(actor,'') actor, '' op FROM credit_log WHERE user_id=? AND created_at>=?")
_BY_FILTER = {"all": ("credits", "money", "items", "admin", "pen", "flag"), "money": ("money", "credits"), "items": ("items",),
              "admin": ("admin", "pen"), "susp": ("flag",)}


def query(conn, uid: int, flt: str = "all", period: str = "a", page: int = 0, size: int = PAGE_SIZE, t=None):
    """Возвращает (строки страницы, всего записей). Новые записи сверху."""
    t = now() if t is None else t
    flt = flt if flt in FILTERS else "all"
    span = PERIODS.get(period)
    since = 0 if span is None else t - span
    parts = [_SOURCES[k] for k in _BY_FILTER[flt]]
    union = " UNION ALL ".join(parts)
    args = [x for _ in parts for x in (uid, since)]
    total = conn.execute(f"SELECT COUNT(*) FROM ({union})", args).fetchone()[0]
    rows = conn.execute(f"{union} ORDER BY ts DESC LIMIT ? OFFSET ?", [*args, size, max(0, page) * size]).fetchall()
    return rows, total
