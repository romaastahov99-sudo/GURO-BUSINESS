# GURO BUSINESS — сборка 0.5 (этап 1 + часть этапа 2)

Экономическая игра в Telegram (@Gurubissnesbot). Эта сборка — надёжный фундамент: исправлены критические
ошибки версии 0.3, добавлены миграции БД, резервные копии, журнал денег и тесты. Новые игровые системы
из большого ТЗ — следующие этапы (см. `docs/ROADMAP.md`).

## Что работает
Регистрация, профиль (со списком предприятий), уровни/XP, шахта, инвентарь, продажа руды, города и переезд,
покупка предприятий (с подтверждением) и сбор дохода, банк, ежедневный бонус, топ игроков, статистика мира,
команды: `/me /mine /sell /inventory /business /city /bank /daily /top /world /help /profile ID`; админ-команды: `/admin /grant /vip /ore /player /backup /world`.

## Запуск на Render
- Build: `pip install -r requirements.txt` · Start: `python main.py` · Health check: `/health`
- Environment Variables: `BOT_TOKEN` (только в панели Render!), `ADMIN_IDS` (например `ВАШ_TELEGRAM_ID`), `DB_PATH`.

### ⚠️ Сохранность базы (важно)
SQLite — это файл. На Render файловая система **временная**: при каждом новом деплое и перезапуске
всё, что не лежит на Render Disk, **удаляется**. Чтобы игроки не пропадали:
1. Тариф Starter или выше → Disk (Mount Path `/var/data`, 1 GB).
2. `DB_PATH=/var/data/guro_business.db`.
3. Если база не на смонтированном диске, бот при старте пишет CRITICAL в лог и шлёт предупреждение админу.
4. Бесплатный Web Service засыпает через ~15 минут без запросов — для long polling нужен всегда включённый сервис.

Резервные копии: перед миграцией (`backups/…premigrate…`), раз в сутки (последние 7) и по команде
`/backup` (файл придёт админу в Telegram). Копии рядом с базой не спасут при потере диска — иногда сохраняй `/backup` у себя.

## Локально
```
cp .env.example .env   # вписать BOT_TOKEN
pip install -r requirements.txt
python main.py
python -m unittest discover -s tests -v     # тесты ядра (aiogram не нужен)
python scripts/check_callbacks.py           # каждая кнопка имеет обработчик
```
Не коммить `.env`, токен и `*.db`. Если токен когда-либо попадал в чат или репозиторий — перевыпусти через @BotFather (/revoke).
