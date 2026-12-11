# Структура БД

## Уже есть (v1 — не менялась, v2 — только добавления)
`users`, `inventory(PK user_id,item)`, `businesses`, `audit` + **v2:** `ledger`, индексы, триггеры запрета отрицательных значений.
`PRAGMA user_version` = номер схемы. Миграции — `guro/db/migrations.py`.

## Планируемые таблицы (по миграциям, только с добавлением)
**Профиль/прогресс:** `player_stats(user_id, mined_total, mined_by_item…, earned_total, spent_total, tasks_done, events_done, reputation, title)`;
`stats_events(id,user_id,kind,item,amount,value,ts)` — источник всех рейтингов (только реальные действия);
`levels`, `titles`, `player_titles`.
**Шахта:** `mine_state(user_id, level, zone, xp)`, `tools(id,code,tier,power,durability)`, `player_tools(id,user_id,tool_code,durability,level,equipped)`, `mine_zones`.
**Бизнес/производство:** `business_types`(данные в коде), `businesses` + `city`,`workers`,`capacity`,`expenses`; `production_lines(id,business_id,recipe,started,finish_ts,qty)`, `recipes`, `warehouses`.
**Рынок:** `market_orders(id,seller_id,item,qty,price_per,status,created,expires)`, `market_trades(id,order_id,buyer_id,qty,price,fee,ts)` — сделка = одна транзакция.
**Банк:** `deposits(id,user_id,kind,amount,rate,opened,matures)`, `loans(id,user_id,principal,rate,due,status)`.
**Имущество/транспорт:** `real_estate(id,user_id,type,city,level,rented_to)`, `vehicles(id,user_id,model,cond,level)`.
**Города/логистика:** `city_state`, `deliveries(id,user_id,from,to,cargo,vehicle_id,finish_ts,reward)`.
**Корпорации:** `corporations`, `corp_members(role)`, `corp_treasury_log`, `corp_assets`, `corp_quests`.
**Задания/достижения/события:** `quest_defs`, `quest_progress`, `achievement_defs`, `player_achievements`, `events`, `event_scores`, `seasons`, `season_results` (история сохраняется), `rewards_queue`.
**Рейтинги:** запросы по `stats_events` с периодами (день/неделя/месяц/всё время); снимки `leaderboard_snapshots(season,kind,rank,user_id,value)` в конце сезона.
