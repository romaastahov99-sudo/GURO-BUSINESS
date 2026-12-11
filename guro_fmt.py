"""Чистые функции форматирования (без зависимостей от Telegram)."""
from html import escape


def money(n) -> str:
    return f"{int(n):,}".replace(",", " ") + " G"


def esc(value) -> str:
    """Экранирует пользовательский текст для parse_mode=HTML."""
    return escape(str(value), quote=False)


def fmt_wait(seconds: int) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds} сек."
    minutes, sec = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes} мин. {sec} сек."
    hours, minutes = divmod(minutes, 60)
    return f"{hours} ч. {minutes} мин."


def bar(frac: float, width: int = 10) -> str:
    filled = int(round(max(0.0, min(1.0, frac)) * width))
    return "▰" * filled + "▱" * (width - filled)


def fmt_date(iso) -> str:
    from datetime import datetime
    try:
        return datetime.fromisoformat(str(iso)).strftime("%d.%m.%Y")
    except ValueError:
        return "—"


SEP = "─────────────"
_UNITS = [(10 ** 3, "тыс"), (10 ** 6, "млн"), (10 ** 9, "млрд"), (10 ** 12, "трлн"), (10 ** 15, "квдрл")]


def short(n) -> str:
    """Компактная запись больших чисел: 1 500 -> 1.5 тыс, 2 300 000 -> 2.3 млн."""
    n = int(n)
    if abs(n) < 1000:
        return str(n)
    for i, (v, name) in enumerate(_UNITS):
        val = n / v
        if abs(val) < 999.95 or i == len(_UNITS) - 1:
            return f"{val:.1f}".rstrip("0").rstrip(".") + f" {name}"
    return str(n)


def gshort(n) -> str:
    return short(n) + " G"


def clip(text, limit: int = 24) -> str:
    text = str(text)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def parse_amount(token):
    """'1500', '1.5k', '2м', '3kk' -> int; None, если не число или не больше нуля."""
    t = str(token).strip().lower().replace(" ", "").replace("_", "").replace(",", ".")
    mult = 1
    for suffix, m in (("kk", 10 ** 6), ("кк", 10 ** 6), ("k", 10 ** 3), ("к", 10 ** 3), ("m", 10 ** 6), ("м", 10 ** 6), ("b", 10 ** 9)):
        if t.endswith(suffix):
            mult, t = m, t[: -len(suffix)]
            break
    try:
        value = int(round(float(t) * mult))
    except ValueError:
        return None
    return value if value > 0 else None
