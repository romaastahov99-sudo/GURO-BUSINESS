"""Картинки разделов. Ищем assets/<ключ>.jpg, а в «плоской» сборке — img_<ключ>.jpg рядом с кодом.
Нет файла — бот просто показывает текстовую карточку, без ошибок."""
import logging
from pathlib import Path

from aiogram.types import FSInputFile

log = logging.getLogger(__name__)
_FILE_IDS: dict = {}


def _find(key: str):
    here = Path(__file__).resolve().parent
    for base in (here, here.parent, here.parent.parent):
        for cand in (base / "assets" / f"{key}.jpg", base / f"img_{key}.jpg"):
            if cand.is_file():
                return cand
    return None


def has(key) -> bool:
    return bool(key) and (key in _FILE_IDS or _find(key) is not None)


def photo(key):
    """file_id (после первой отправки) или файл с диска."""
    if key in _FILE_IDS:
        return _FILE_IDS[key]
    path = _find(key)
    return FSInputFile(path) if path else None


def file_photo(key):
    path = _find(key)
    return FSInputFile(path) if path else None


def remember(key, message) -> None:
    try:
        _FILE_IDS[key] = message.photo[-1].file_id
    except Exception:
        pass


def forget(key) -> None:
    _FILE_IDS.pop(key, None)
