"""Уровни: порог XP для уровня n = 250·n·(n−1). Чем выше уровень, тем дороже следующий."""
import math
from dataclasses import dataclass

TITLES = [
    (1, "Новичок"), (3, "Работяга"), (5, "Делец"), (8, "Бизнесмен"),
    (12, "Магнат"), (20, "Олигарх"), (30, "Император бизнеса"),
]


def xp_for_level(n: int) -> int:
    return 250 * n * (n - 1) if n > 1 else 0


def level_for_xp(xp: int) -> int:
    xp = max(0, int(xp))
    n = max(1, int((1 + math.sqrt(1 + 4 * xp / 250)) / 2))
    while xp_for_level(n + 1) <= xp:
        n += 1
    while n > 1 and xp_for_level(n) > xp:
        n -= 1
    return n


def progress(xp: int, level: int):
    """(порог текущего уровня, порог следующего, доля 0..1)."""
    cur, nxt = xp_for_level(level), xp_for_level(level + 1)
    frac = (xp - cur) / (nxt - cur)
    return cur, nxt, min(1.0, max(0.0, frac))


def title_for_level(level: int) -> str:
    title = TITLES[0][1]
    for need, name in TITLES:
        if level >= need:
            title = name
    return title


@dataclass
class LevelUp:
    old: int
    new: int
    reward: int
    title: str
