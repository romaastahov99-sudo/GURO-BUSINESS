# Архитектура

Принцип: **игровая логика не знает про Telegram.** Сервисы — простые функции `fn(conn, ...)`,
которые выполняются внутри одной транзакции и бросают `GameError` с понятным текстом. Это позволяет
тестировать экономику без aiogram и не допускать гонок.

```
main.py                  точка входа
guro/
  app.py                 сборка бота, миграции, health-сервер, бэкап-цикл, обработчик ошибок
  config.py              настройки из окружения (токены не логируются)
  fmt.py  errors.py      форматирование/экранирование HTML, GameError
  db/    connection.py   Database: одно соединение, WAL, tx()/read()
         migrations.py   версионные миграции + автокопия
         backup.py       backup API, ротация
  game/  economy.py      adjust/spend/add_money + ledger (единственная точка изменения денег)
         players.py businesses.py mining.py inventory.py bank.py cities.py rewards.py stats.py admin.py
  bot/   common.py keyboards.py middlewares.py
         handlers/       start profile mine business cities bank inventory daily stats admin
tests/test_core.py       23 теста ядра     scripts/check_callbacks.py   проверка кнопок
assets/                  картинки (этап 2: система изображений)
docs/                    аудит, схема БД, план
```

## Целевая структура для следующих этапов
Каждая система = модуль в `game/` (логика) + `bot/handlers/` (экран) + миграция:
`game/{mining_zones,tools,production,market,real_estate,vehicles,corporations,logistics,quests,achievements,events,ratings,seasons,levels}.py`,
данные — в `game/content/*.py` (или JSON), изображения — `assets/<раздел>/`, регистрация картинок через `bot/media.py`
(`file_id`-кэш, текстовая карточка при отсутствии файла). Рейтинги — SQL-запросы/материализованные снимки, источник — только `ledger`/`stats_events`.
При росте нагрузки — переход на PostgreSQL: сервисы уже изолированы от драйвера.
