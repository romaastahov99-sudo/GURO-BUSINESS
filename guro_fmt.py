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
