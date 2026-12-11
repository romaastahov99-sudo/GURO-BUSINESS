"""Статическая проверка: у каждой кнопки (callback_data) есть обработчик.
Запуск: python scripts/check_callbacks.py   (aiogram не нужен)
"""
import pathlib
import re
import sys

root = pathlib.Path(__file__).resolve().parent
src = {p: p.read_text(encoding="utf-8") for p in root.glob("guro_bot_*.py")}

produced = set()
for path, text in src.items():
    for m in re.finditer(r'callback_data=(f?)"([^"]+)"', text):
        produced.add(m.group(2).split("{")[0])
    for m in re.finditer(r'confirm_kb\(f?"([^"]+)",\s*"([^"]+)"', text):
        produced.add(m.group(1).split("{")[0]); produced.add(m.group(2))
    if path.name.endswith("keyboards.py"):               # пары («подпись», «data») в клавиатурах
        for m in re.finditer(r'\(\s*"[^"]*",\s*"([a-z_]+)"\s*\)', text):
            produced.add(m.group(1))
    for m in re.finditer(r'\(\s*"[^"]*",\s*"([a-z_]+(?::\d+)?)",\s*"[a-z.]+"\s*\)', text):  # разделы админ-панели
        produced.add(m.group(1))
    for m in re.finditer(r'_kb\(\[\(\s*"[^"]*",\s*f?"([a-z_]+:?)[^"]*"\s*\)', text):
        produced.add(m.group(1))

exact, prefixes = set(), set()
for text in src.values():
    for m in re.finditer(r'F\.data == "([^"]+)"', text):
        exact.add(m.group(1))
    for m in re.finditer(r'F\.data\.startswith\(\(?([^)]*)\)', text):
        prefixes.update(re.findall(r'"([^"]+)"', m.group(1)))

bad = [d for d in sorted(produced) if d not in exact and not any(d.startswith(p) for p in prefixes)]
print(f"кнопок: {len(produced)}, точных обработчиков: {len(exact)}, префиксных: {len(prefixes)}")
if bad:
    print("НЕТ ОБРАБОТЧИКА:", bad)
    sys.exit(1)
print("OK: у всех кнопок есть обработчик")
