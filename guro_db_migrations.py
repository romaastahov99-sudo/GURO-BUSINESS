"""Версионированные миграции (PRAGMA user_version).

Правила:
  * миграции только добавляют (таблицы, индексы, триггеры) — данные игроков не трогаются;
  * перед первой применяемой миграцией на существующей базе делается резервная копия;
  * каждая миграция выполняется в транзакции: при ошибке откат, версия не повышается.
"""
import logging
import os
import sqlite3

from guro_db_backup import backup_file, rotate

log = logging.getLogger(__name__)

# v1: схема исходной версии 0.3 (main.py). IF NOT EXISTS — старая база принимается как есть.
V1_BASELINE = """
CREATE TABLE IF NOT EXISTS users(
    user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
    balance INTEGER NOT NULL DEFAULT 1000, bank INTEGER NOT NULL DEFAULT 0,
    xp INTEGER NOT NULL DEFAULT 0, level INTEGER NOT NULL DEFAULT 1,
    city TEXT NOT NULL DEFAULT 'Москва', last_mine INTEGER NOT NULL DEFAULT 0,
    last_daily TEXT, vip INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inventory(
    user_id INTEGER, item TEXT, amount INTEGER DEFAULT 0,
    PRIMARY KEY(user_id,item)
);
CREATE TABLE IF NOT EXISTS businesses(
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, name TEXT,
    level INTEGER DEFAULT 1, last_claim INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS audit(
    id INTEGER PRIMARY KEY AUTOINCREMENT, admin_id INTEGER, target_id INTEGER,
    action TEXT, amount INTEGER, created_at TEXT
);
"""

# v2: журнал денежных операций, индексы, защита от отрицательных значений на уровне БД.
V2_LEDGER_GUARDS = """
CREATE TABLE IF NOT EXISTS ledger(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    field TEXT NOT NULL,
    delta INTEGER NOT NULL,
    balance_after INTEGER,
    reason TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ledger_user ON ledger(user_id, id);
CREATE INDEX IF NOT EXISTS idx_users_balance ON users(balance DESC);
CREATE INDEX IF NOT EXISTS idx_businesses_user ON businesses(user_id);
CREATE INDEX IF NOT EXISTS idx_audit_target ON audit(target_id);

CREATE TRIGGER IF NOT EXISTS trg_users_nonneg_upd BEFORE UPDATE ON users
WHEN NEW.balance < 0 OR NEW.bank < 0 OR NEW.xp < 0
BEGIN SELECT RAISE(ABORT, 'negative_value'); END;

CREATE TRIGGER IF NOT EXISTS trg_users_nonneg_ins BEFORE INSERT ON users
WHEN NEW.balance < 0 OR NEW.bank < 0 OR NEW.xp < 0
BEGIN SELECT RAISE(ABORT, 'negative_value'); END;

CREATE TRIGGER IF NOT EXISTS trg_inventory_nonneg_upd BEFORE UPDATE ON inventory
WHEN NEW.amount < 0
BEGIN SELECT RAISE(ABORT, 'negative_value'); END;

CREATE TRIGGER IF NOT EXISTS trg_inventory_nonneg_ins BEFORE INSERT ON inventory
WHEN NEW.amount < 0
BEGIN SELECT RAISE(ABORT, 'negative_value'); END;
"""

V3_STATS = """
CREATE TABLE IF NOT EXISTS player_stats(
    user_id INTEGER NOT NULL,
    key TEXT NOT NULL,
    value INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(user_id, key)
);
CREATE INDEX IF NOT EXISTS idx_pstats_key ON player_stats(key, value DESC);
"""

V4_BANK = """
CREATE TABLE IF NOT EXISTS deposits(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    principal INTEGER NOT NULL CHECK(principal > 0),
    interest INTEGER NOT NULL CHECK(interest >= 0),
    opened_at INTEGER NOT NULL,
    matures_at INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    closed_at INTEGER,
    payout INTEGER
);
CREATE INDEX IF NOT EXISTS idx_deposits_user ON deposits(user_id, status);

CREATE TABLE IF NOT EXISTS loans(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    principal INTEGER NOT NULL CHECK(principal > 0),
    interest INTEGER NOT NULL CHECK(interest >= 0),
    late_fee INTEGER NOT NULL DEFAULT 0,
    repaid INTEGER NOT NULL DEFAULT 0,
    taken_at INTEGER NOT NULL,
    due_at INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    closed_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_loans_user ON loans(user_id, id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_loans_one_active ON loans(user_id) WHERE status IN ('active','overdue');
"""

V5_ADMIN = """
ALTER TABLE users ADD COLUMN last_seen INTEGER NOT NULL DEFAULT 0;
ALTER TABLE ledger ADD COLUMN op_id TEXT;
ALTER TABLE ledger ADD COLUMN actor TEXT;
CREATE INDEX IF NOT EXISTS idx_ledger_time ON ledger(user_id, created_at);

CREATE TABLE IF NOT EXISTS items(
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'misc',
    rarity TEXT NOT NULL DEFAULT 'common',
    description TEXT NOT NULL DEFAULT '',
    image TEXT,
    value INTEGER NOT NULL DEFAULT 0 CHECK(value >= 0),
    tradable INTEGER NOT NULL DEFAULT 1,
    sellable INTEGER NOT NULL DEFAULT 1,
    usable INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_items_name ON items(name);

CREATE TABLE IF NOT EXISTS item_journal(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    item_id TEXT NOT NULL,
    delta INTEGER NOT NULL,
    amount_after INTEGER NOT NULL,
    reason TEXT NOT NULL,
    actor TEXT,
    op_id TEXT,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_itemj_user ON item_journal(user_id, id);
CREATE INDEX IF NOT EXISTS idx_itemj_item ON item_journal(item_id, id);

CREATE TABLE IF NOT EXISTS admins(
    user_id INTEGER PRIMARY KEY, role TEXT NOT NULL, added_by INTEGER, added_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS admin_log(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    op_id TEXT NOT NULL,
    admin_id INTEGER NOT NULL,
    role TEXT NOT NULL,
    action TEXT NOT NULL,
    target_id INTEGER,
    object TEXT,
    old_value TEXT,
    new_value TEXT,
    reason TEXT,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_adminlog_target ON admin_log(target_id, id);
CREATE TABLE IF NOT EXISTS penalties(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    reason TEXT NOT NULL,
    admin_id INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER,
    status TEXT NOT NULL DEFAULT 'active',
    revoked_by INTEGER,
    revoked_at INTEGER,
    evidence TEXT
);
CREATE INDEX IF NOT EXISTS idx_pen_user ON penalties(user_id, status);
CREATE TABLE IF NOT EXISTS flags(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    rule TEXT NOT NULL,
    risk TEXT NOT NULL,
    detail TEXT NOT NULL,
    op_id TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    created_at INTEGER NOT NULL,
    resolved_by INTEGER,
    resolved_at INTEGER,
    resolution TEXT
);
CREATE INDEX IF NOT EXISTS idx_flags_status ON flags(status, id);
CREATE TABLE IF NOT EXISTS settings(
    key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_by INTEGER, updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS settings_history(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL, old_value TEXT, new_value TEXT NOT NULL,
    admin_id INTEGER NOT NULL, reason TEXT, created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS snapshots(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL, taken_by INTEGER NOT NULL, reason TEXT, data TEXT NOT NULL, created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS pending_admin(
    token TEXT PRIMARY KEY, admin_id INTEGER NOT NULL, action TEXT NOT NULL, params TEXT NOT NULL,
    preview TEXT NOT NULL, created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS error_log(
    id INTEGER PRIMARY KEY AUTOINCREMENT, created_at INTEGER NOT NULL, where_ TEXT, message TEXT NOT NULL
);

INSERT OR IGNORE INTO items(id,name,category,rarity,description,value,source,created_at) VALUES
 ('res_coal','Уголь','ore','common','Базовое топливо для промышленности.',8,'Шахта',0),
 ('res_iron','Железо','ore','common','Основа металлургии и производства деталей.',20,'Шахта',0),
 ('res_gold','Золото','ore','rare','Благородный металл: ценится на рынке.',75,'Шахта',0),
 ('res_diamond','Алмаз','ore','epic','Редкий драгоценный камень.',250,'Шахта',0);
UPDATE inventory SET item='res_coal' WHERE item='Уголь';
UPDATE inventory SET item='res_iron' WHERE item='Железо';
UPDATE inventory SET item='res_gold' WHERE item='Золото';
UPDATE inventory SET item='res_diamond' WHERE item='Алмаз';
UPDATE player_stats SET key='mined:res_coal' WHERE key='mined:Уголь';
UPDATE player_stats SET key='mined:res_iron' WHERE key='mined:Железо';
UPDATE player_stats SET key='mined:res_gold' WHERE key='mined:Золото';
UPDATE player_stats SET key='mined:res_diamond' WHERE key='mined:Алмаз';

CREATE TRIGGER IF NOT EXISTS trg_ledger_ro_upd BEFORE UPDATE ON ledger BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_ledger_ro_del BEFORE DELETE ON ledger BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_itemj_ro_upd BEFORE UPDATE ON item_journal BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_itemj_ro_del BEFORE DELETE ON item_journal BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_adminlog_ro_upd BEFORE UPDATE ON admin_log BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_adminlog_ro_del BEFORE DELETE ON admin_log BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_setthist_ro_upd BEFORE UPDATE ON settings_history BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_setthist_ro_del BEFORE DELETE ON settings_history BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_pen_no_del BEFORE DELETE ON penalties BEGIN SELECT RAISE(ABORT,'append_only'); END;
"""

V6_TRADE = """
CREATE TABLE IF NOT EXISTS transfers(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    idem_key TEXT UNIQUE,
    from_id INTEGER NOT NULL,
    to_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    item_id TEXT,
    amount INTEGER NOT NULL CHECK(amount > 0),
    fee INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_transfers_from ON transfers(from_id, id);
CREATE INDEX IF NOT EXISTS idx_transfers_to ON transfers(to_id, id);

CREATE TABLE IF NOT EXISTS auctions(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    seller_id INTEGER NOT NULL,
    item_id TEXT NOT NULL,
    qty INTEGER NOT NULL CHECK(qty > 0),
    start_price INTEGER NOT NULL CHECK(start_price > 0),
    min_step INTEGER NOT NULL CHECK(min_step > 0),
    buyout_price INTEGER,
    reserve_price INTEGER,
    current_bid INTEGER,
    current_bidder INTEGER,
    bid_count INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    ends_at INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    ended_at INTEGER,
    final_price INTEGER,
    fee INTEGER NOT NULL DEFAULT 0,
    winner_id INTEGER,
    note TEXT NOT NULL DEFAULT '',
    end_reason TEXT
);
CREATE INDEX IF NOT EXISTS idx_auctions_status ON auctions(status, ends_at);
CREATE INDEX IF NOT EXISTS idx_auctions_seller ON auctions(seller_id, status);

CREATE TABLE IF NOT EXISTS bids(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    auction_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    amount INTEGER NOT NULL CHECK(amount > 0),
    status TEXT NOT NULL DEFAULT 'active',
    created_at INTEGER NOT NULL,
    closed_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_bids_auction ON bids(auction_id, id);
CREATE INDEX IF NOT EXISTS idx_bids_user ON bids(user_id, status);
CREATE UNIQUE INDEX IF NOT EXISTS uq_bids_one_active ON bids(auction_id) WHERE status = 'active';
"""

V7_CARS = """
CREATE TABLE IF NOT EXISTS car_models(
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    class TEXT NOT NULL,
    rarity TEXT NOT NULL,
    price INTEGER NOT NULL DEFAULT 0 CHECK(price >= 0),
    market_value INTEGER NOT NULL DEFAULT 0 CHECK(market_value >= 0),
    speed INTEGER NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT '',
    image TEXT,
    limit_total INTEGER,
    minted INTEGER NOT NULL DEFAULT 0,
    purchasable INTEGER NOT NULL DEFAULT 1,
    tradable INTEGER NOT NULL DEFAULT 1,
    enabled INTEGER NOT NULL DEFAULT 1,
    release_year INTEGER NOT NULL DEFAULT 2026,
    created_at INTEGER NOT NULL DEFAULT 0,
    CHECK(limit_total IS NULL OR minted <= limit_total)
);
CREATE TABLE IF NOT EXISTS cars(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    model_id TEXT NOT NULL,
    serial INTEGER NOT NULL,
    owner_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'owned',
    source TEXT NOT NULL DEFAULT '',
    acquired_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    UNIQUE(model_id, serial)
);
CREATE INDEX IF NOT EXISTS idx_cars_owner ON cars(owner_id, status);
CREATE TABLE IF NOT EXISTS car_history(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    car_id INTEGER NOT NULL,
    from_id INTEGER,
    to_id INTEGER,
    kind TEXT NOT NULL,
    price INTEGER NOT NULL DEFAULT 0,
    note TEXT,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_carhist_car ON car_history(car_id, id);
CREATE TABLE IF NOT EXISTS car_listings(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    car_id INTEGER NOT NULL,
    seller_id INTEGER NOT NULL,
    price INTEGER NOT NULL CHECK(price > 0),
    status TEXT NOT NULL DEFAULT 'active',
    buyer_id INTEGER,
    fee INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    closed_at INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_listing_one_active ON car_listings(car_id) WHERE status = 'active';
CREATE INDEX IF NOT EXISTS idx_listings_status ON car_listings(status, id);
ALTER TABLE auctions ADD COLUMN kind TEXT NOT NULL DEFAULT 'item';
ALTER TABLE auctions ADD COLUMN car_id INTEGER;
CREATE TRIGGER IF NOT EXISTS trg_carhist_ro_upd BEFORE UPDATE ON car_history BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_carhist_ro_del BEFORE DELETE ON car_history BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_cars_no_del BEFORE DELETE ON cars BEGIN SELECT RAISE(ABORT,'cars_are_never_deleted'); END;
CREATE TRIGGER IF NOT EXISTS trg_models_minted_never_down BEFORE UPDATE OF minted ON car_models
WHEN NEW.minted < OLD.minted BEGIN SELECT RAISE(ABORT,'minted_never_decreases'); END;
"""

V8_EVENTS = """
ALTER TABLE users ADD COLUMN notify_news INTEGER NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS events(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    metric TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft',
    hours INTEGER NOT NULL,
    starts_at INTEGER,
    ends_at INTEGER,
    created_by INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    finished_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_events_status ON events(status, ends_at);
CREATE TABLE IF NOT EXISTS event_participants(
    event_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    joined_at INTEGER NOT NULL,
    baseline INTEGER NOT NULL DEFAULT 0,
    final_score INTEGER,
    PRIMARY KEY(event_id, user_id)
);
CREATE TABLE IF NOT EXISTS event_rewards(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL,
    place_from INTEGER NOT NULL,
    place_to INTEGER NOT NULL,
    kind TEXT NOT NULL,
    ref TEXT,
    amount INTEGER NOT NULL CHECK(amount > 0),
    CHECK(place_from >= 1 AND place_to >= place_from)
);
CREATE TABLE IF NOT EXISTS event_awards(
    event_id INTEGER NOT NULL,
    reward_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    place INTEGER NOT NULL,
    status TEXT NOT NULL,
    note TEXT,
    created_at INTEGER NOT NULL,
    PRIMARY KEY(event_id, reward_id, user_id)
);
CREATE TABLE IF NOT EXISTS news(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    image TEXT,
    ref TEXT,
    dedupe_key TEXT UNIQUE,
    visible INTEGER NOT NULL DEFAULT 1,
    pushed INTEGER NOT NULL DEFAULT 0,
    created_by INTEGER,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_news_kind ON news(kind, id);
CREATE TABLE IF NOT EXISTS hall_of_fame(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    value INTEGER,
    ref TEXT UNIQUE,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_hof_cat ON hall_of_fame(category, id);
CREATE TRIGGER IF NOT EXISTS trg_hof_ro_upd BEFORE UPDATE ON hall_of_fame BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_hof_ro_del BEFORE DELETE ON hall_of_fame BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_awards_ro_upd BEFORE UPDATE ON event_awards BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_awards_ro_del BEFORE DELETE ON event_awards BEGIN SELECT RAISE(ABORT,'append_only'); END;
"""

V9_META = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

V10_ASSETS = """
CREATE TABLE IF NOT EXISTS asset_types(
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    rarity TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    image TEXT,
    price INTEGER NOT NULL DEFAULT 0 CHECK(price >= 0),
    upkeep INTEGER NOT NULL DEFAULT 0 CHECK(upkeep >= 0),
    output_item TEXT,
    output_milli INTEGER NOT NULL DEFAULT 0,
    income_per_hour INTEGER NOT NULL DEFAULT 0,
    capacity_hours INTEGER NOT NULL DEFAULT 24,
    limit_total INTEGER,
    minted INTEGER NOT NULL DEFAULT 0,
    purchasable INTEGER NOT NULL DEFAULT 1,
    tradable INTEGER NOT NULL DEFAULT 1,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL DEFAULT 0,
    CHECK(limit_total IS NULL OR minted <= limit_total)
);
CREATE TABLE IF NOT EXISTS assets(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type_id TEXT NOT NULL,
    serial INTEGER NOT NULL,
    owner_id INTEGER NOT NULL,
    level INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'owned',
    last_claim INTEGER NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    acquired_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    UNIQUE(type_id, serial)
);
CREATE INDEX IF NOT EXISTS idx_assets_owner ON assets(owner_id, status);
CREATE TABLE IF NOT EXISTS asset_history(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id INTEGER NOT NULL,
    from_id INTEGER,
    to_id INTEGER,
    kind TEXT NOT NULL,
    price INTEGER NOT NULL DEFAULT 0,
    note TEXT,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_assethist_asset ON asset_history(asset_id, id);
CREATE TABLE IF NOT EXISTS asset_listings(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id INTEGER NOT NULL,
    seller_id INTEGER NOT NULL,
    price INTEGER NOT NULL CHECK(price > 0),
    status TEXT NOT NULL DEFAULT 'active',
    buyer_id INTEGER,
    fee INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    closed_at INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_asset_listing_active ON asset_listings(asset_id) WHERE status = 'active';
CREATE TABLE IF NOT EXISTS production_jobs(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    recipe TEXT NOT NULL,
    runs INTEGER NOT NULL CHECK(runs > 0),
    started_at INTEGER NOT NULL,
    finish_at INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    collected_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_jobs_asset ON production_jobs(asset_id, status);
ALTER TABLE auctions ADD COLUMN asset_id INTEGER;
CREATE TRIGGER IF NOT EXISTS trg_assethist_ro_upd BEFORE UPDATE ON asset_history BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_assethist_ro_del BEFORE DELETE ON asset_history BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_assets_no_del BEFORE DELETE ON assets BEGIN SELECT RAISE(ABORT,'assets_are_never_deleted'); END;
CREATE TRIGGER IF NOT EXISTS trg_atypes_minted_never_down BEFORE UPDATE OF minted ON asset_types
WHEN NEW.minted < OLD.minted BEGIN SELECT RAISE(ABORT,'minted_never_decreases'); END;
"""

V11_ENERGY = """
CREATE TABLE IF NOT EXISTS market_offers(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    seller_id INTEGER NOT NULL,
    item_id TEXT NOT NULL,
    qty_total INTEGER NOT NULL CHECK(qty_total > 0),
    qty_left INTEGER NOT NULL CHECK(qty_left >= 0),
    price_unit INTEGER NOT NULL CHECK(price_unit > 0),
    status TEXT NOT NULL DEFAULT 'active',
    created_at INTEGER NOT NULL,
    closed_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_offers_item ON market_offers(item_id, status, price_unit);
CREATE INDEX IF NOT EXISTS idx_offers_seller ON market_offers(seller_id, status);
CREATE TABLE IF NOT EXISTS market_trades(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    offer_id INTEGER NOT NULL,
    item_id TEXT NOT NULL,
    seller_id INTEGER NOT NULL,
    buyer_id INTEGER NOT NULL,
    qty INTEGER NOT NULL CHECK(qty > 0),
    price_unit INTEGER NOT NULL,
    fee INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_trades_item ON market_trades(item_id, id);
CREATE TABLE IF NOT EXISTS production_log(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    item_id TEXT NOT NULL,
    qty INTEGER NOT NULL CHECK(qty > 0),
    asset_id INTEGER,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_prodlog_item ON production_log(item_id, created_at);
CREATE TRIGGER IF NOT EXISTS trg_trades_ro_upd BEFORE UPDATE ON market_trades BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_trades_ro_del BEFORE DELETE ON market_trades BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_prodlog_ro_upd BEFORE UPDATE ON production_log BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_prodlog_ro_del BEFORE DELETE ON production_log BEGIN SELECT RAISE(ABORT,'append_only'); END;
"""

V12_REP = """
CREATE TABLE IF NOT EXISTS reputation(
    user_id INTEGER PRIMARY KEY,
    score INTEGER NOT NULL DEFAULT 70 CHECK(score BETWEEN 1 AND 100),
    updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS rep_log(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    delta INTEGER NOT NULL,
    score_after INTEGER NOT NULL,
    reason TEXT NOT NULL,
    ref TEXT,
    actor TEXT,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_replog_user ON rep_log(user_id, id);
CREATE TABLE IF NOT EXISTS deals(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    ref TEXT NOT NULL,
    seller_id INTEGER NOT NULL,
    buyer_id INTEGER NOT NULL,
    amount INTEGER NOT NULL,
    counted INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    UNIQUE(kind, ref, seller_id, buyer_id, amount, created_at)
);
CREATE INDEX IF NOT EXISTS idx_deals_seller ON deals(seller_id, id);
CREATE INDEX IF NOT EXISTS idx_deals_buyer ON deals(buyer_id, id);
CREATE TABLE IF NOT EXISTS reviews(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deal_id INTEGER NOT NULL,
    reviewer_id INTEGER NOT NULL,
    target_id INTEGER NOT NULL,
    stars INTEGER NOT NULL CHECK(stars BETWEEN 1 AND 5),
    text TEXT NOT NULL DEFAULT '',
    delta INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active',
    created_at INTEGER NOT NULL,
    UNIQUE(deal_id, reviewer_id)
);
CREATE INDEX IF NOT EXISTS idx_reviews_target ON reviews(target_id, status);
CREATE TABLE IF NOT EXISTS review_reports(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    review_id INTEGER NOT NULL,
    reporter_id INTEGER NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at INTEGER NOT NULL,
    UNIQUE(review_id, reporter_id)
);
CREATE TABLE IF NOT EXISTS appeals(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    resolved_by INTEGER,
    note TEXT,
    created_at INTEGER NOT NULL,
    resolved_at INTEGER
);
CREATE TABLE IF NOT EXISTS rep_quests(
    user_id INTEGER NOT NULL,
    quest TEXT NOT NULL,
    started_at INTEGER NOT NULL,
    baseline INTEGER NOT NULL DEFAULT 0,
    completed_count INTEGER NOT NULL DEFAULT 0,
    last_completed_at INTEGER,
    PRIMARY KEY(user_id, quest)
);
CREATE TRIGGER IF NOT EXISTS trg_replog_ro_upd BEFORE UPDATE ON rep_log BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_replog_ro_del BEFORE DELETE ON rep_log BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_deals_ro_upd BEFORE UPDATE OF kind, ref, seller_id, buyer_id, amount ON deals BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_deals_ro_del BEFORE DELETE ON deals BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_reviews_no_del BEFORE DELETE ON reviews BEGIN SELECT RAISE(ABORT,'append_only'); END;
"""

V13_TRAVEL = """
CREATE TABLE IF NOT EXISTS trips(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    car_id INTEGER NOT NULL,
    from_city TEXT NOT NULL,
    to_city TEXT NOT NULL,
    distance INTEGER NOT NULL,
    cost INTEGER NOT NULL,
    started_at INTEGER NOT NULL,
    arrives_at INTEGER NOT NULL,
    event TEXT NOT NULL DEFAULT 'none',
    event_amount INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'driving',
    arrived_at INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_trips_one_active ON trips(user_id) WHERE status = 'driving';
CREATE INDEX IF NOT EXISTS idx_trips_user ON trips(user_id, id);
CREATE INDEX IF NOT EXISTS idx_trips_due ON trips(status, arrives_at);
CREATE TABLE IF NOT EXISTS city_contracts(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE,
    city TEXT NOT NULL,
    title TEXT NOT NULL,
    item_id TEXT NOT NULL,
    qty INTEGER NOT NULL CHECK(qty > 0),
    reward INTEGER NOT NULL CHECK(reward > 0),
    rarity TEXT NOT NULL DEFAULT 'common',
    active INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS contract_runs(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contract_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    city TEXT NOT NULL,
    reward INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cruns_user ON contract_runs(user_id, contract_id, id);
CREATE TRIGGER IF NOT EXISTS trg_cruns_ro_upd BEFORE UPDATE ON contract_runs BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_cruns_ro_del BEFORE DELETE ON contract_runs BEGIN SELECT RAISE(ABORT,'append_only'); END;
"""

V14_CORPS = """
CREATE TABLE IF NOT EXISTS stat_daily(
    user_id INTEGER NOT NULL,
    day INTEGER NOT NULL,
    key TEXT NOT NULL,
    value INTEGER NOT NULL,
    PRIMARY KEY(user_id, day, key)
);
CREATE INDEX IF NOT EXISTS idx_statdaily_day ON stat_daily(day, key);
CREATE TABLE IF NOT EXISTS corporations(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL COLLATE NOCASE,
    description TEXT NOT NULL DEFAULT '',
    logo TEXT NOT NULL DEFAULT '🏛',
    level INTEGER NOT NULL DEFAULT 1,
    treasury INTEGER NOT NULL DEFAULT 0 CHECK(treasury >= 0),
    president_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    created_at INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_corp_name_active ON corporations(name) WHERE status = 'active';
CREATE TABLE IF NOT EXISTS corp_members(
    user_id INTEGER PRIMARY KEY,
    corp_id INTEGER NOT NULL,
    role TEXT NOT NULL DEFAULT 'member',
    joined_at INTEGER NOT NULL,
    contributed INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_corpmembers_corp ON corp_members(corp_id);
CREATE TABLE IF NOT EXISTS corp_invites(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    corp_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    invited_by INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_corp_invite_pending ON corp_invites(corp_id, user_id) WHERE status = 'pending';
CREATE TABLE IF NOT EXISTS corp_requests(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    corp_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    text TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_corp_request_pending ON corp_requests(corp_id, user_id) WHERE status = 'pending';
CREATE TABLE IF NOT EXISTS corp_log(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    corp_id INTEGER NOT NULL,
    user_id INTEGER,
    kind TEXT NOT NULL,
    amount INTEGER NOT NULL DEFAULT 0,
    treasury_after INTEGER,
    note TEXT,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_corplog_corp ON corp_log(corp_id, id);
CREATE TABLE IF NOT EXISTS corp_businesses(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    corp_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    last_claim INTEGER NOT NULL,
    bought_by INTEGER,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_corpbiz_corp ON corp_businesses(corp_id);
CREATE TABLE IF NOT EXISTS corp_quest_claims(
    corp_id INTEGER NOT NULL,
    week_start INTEGER NOT NULL,
    quest TEXT NOT NULL,
    claimed_by INTEGER,
    reward INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY(corp_id, week_start, quest)
);
CREATE TABLE IF NOT EXISTS corp_weekly(
    week_start INTEGER NOT NULL,
    corp_id INTEGER NOT NULL,
    score INTEGER NOT NULL,
    place INTEGER NOT NULL,
    reward INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(week_start, corp_id)
);
CREATE TABLE IF NOT EXISTS corp_cooldowns(
    user_id INTEGER PRIMARY KEY,
    until INTEGER NOT NULL
);
CREATE TRIGGER IF NOT EXISTS trg_corplog_ro_upd BEFORE UPDATE ON corp_log BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_corplog_ro_del BEFORE DELETE ON corp_log BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_corpweekly_ro_upd BEFORE UPDATE ON corp_weekly BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_corpclaims_ro_del BEFORE DELETE ON corp_quest_claims BEGIN SELECT RAISE(ABORT,'append_only'); END;
"""

V15_PREMIUM = """
ALTER TABLE users ADD COLUMN credits INTEGER NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS credit_log(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    delta INTEGER NOT NULL,
    balance_after INTEGER NOT NULL,
    reason TEXT NOT NULL,
    actor TEXT,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_creditlog_user ON credit_log(user_id, id);
CREATE TABLE IF NOT EXISTS vip_history(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    old_level INTEGER NOT NULL,
    new_level INTEGER NOT NULL,
    kind TEXT NOT NULL,
    partner_id INTEGER,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_viphist_user ON vip_history(user_id, id);
CREATE TABLE IF NOT EXISTS case_openings(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    case_id TEXT NOT NULL,
    nonce TEXT NOT NULL,
    roll INTEGER NOT NULL,
    reward_kind TEXT NOT NULL,
    reward_ref TEXT,
    reward_amount INTEGER NOT NULL,
    note TEXT,
    created_at INTEGER NOT NULL,
    UNIQUE(user_id, nonce)
);
CREATE INDEX IF NOT EXISTS idx_caseopen_user ON case_openings(user_id, case_id, created_at);
CREATE TRIGGER IF NOT EXISTS trg_users_credits_nonneg BEFORE UPDATE OF credits ON users WHEN NEW.credits < 0 BEGIN SELECT RAISE(ABORT,'negative_value'); END;
CREATE TRIGGER IF NOT EXISTS trg_creditlog_ro_upd BEFORE UPDATE ON credit_log BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_creditlog_ro_del BEFORE DELETE ON credit_log BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_viphist_ro_upd BEFORE UPDATE ON vip_history BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_viphist_ro_del BEFORE DELETE ON vip_history BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_caseopen_ro_upd BEFORE UPDATE ON case_openings BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_caseopen_ro_del BEFORE DELETE ON case_openings BEGIN SELECT RAISE(ABORT,'append_only'); END;
"""

V16_SEASONS = """
CREATE TABLE IF NOT EXISTS achievements_got(
    user_id INTEGER NOT NULL,
    ach_id TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY(user_id, ach_id)
);
CREATE TABLE IF NOT EXISTS task_claims(
    user_id INTEGER NOT NULL,
    task TEXT NOT NULL,
    period INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY(user_id, task, period)
);
CREATE TABLE IF NOT EXISTS seasons(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    starts_at INTEGER NOT NULL,
    ends_at INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    finished_at INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_season_active ON seasons(status) WHERE status = 'active';
CREATE TABLE IF NOT EXISTS season_results(
    season_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    place INTEGER NOT NULL,
    score INTEGER NOT NULL,
    reward_money INTEGER NOT NULL DEFAULT 0,
    reward_credits INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(season_id, user_id)
);
CREATE TRIGGER IF NOT EXISTS trg_seasonres_ro_upd BEFORE UPDATE ON season_results BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_seasonres_ro_del BEFORE DELETE ON season_results BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_ach_ro_del BEFORE DELETE ON achievements_got BEGIN SELECT RAISE(ABORT,'append_only'); END;
"""

V17_GRIDS = """
CREATE TABLE IF NOT EXISTS grid_settings(
    asset_id INTEGER PRIMARY KEY,
    fee_pct INTEGER NOT NULL CHECK(fee_pct BETWEEN 0 AND 20),
    owner_id INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS grid_sales(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id INTEGER NOT NULL,
    city TEXT NOT NULL,
    seller_id INTEGER NOT NULL,
    owner_id INTEGER NOT NULL,
    qty INTEGER NOT NULL CHECK(qty > 0),
    revenue INTEGER NOT NULL,
    fee INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_gridsales_asset ON grid_sales(asset_id, created_at);
CREATE TRIGGER IF NOT EXISTS trg_gridsales_ro_upd BEFORE UPDATE ON grid_sales BEGIN SELECT RAISE(ABORT,'append_only'); END;
CREATE TRIGGER IF NOT EXISTS trg_gridsales_ro_del BEFORE DELETE ON grid_sales BEGIN SELECT RAISE(ABORT,'append_only'); END;
"""

V18_CORP_EVENTS = """
ALTER TABLE events ADD COLUMN scope TEXT NOT NULL DEFAULT 'player';
ALTER TABLE event_participants ADD COLUMN corp_id INTEGER;
"""

V19_BRANCHES = """
ALTER TABLE businesses ADD COLUMN city TEXT;
"""

MIGRATIONS = [
    (1, "baseline_v0_3", V1_BASELINE),
    (2, "ledger_indexes_guards", V2_LEDGER_GUARDS),
    (3, "player_stats", V3_STATS),
    (4, "bank_deposits_loans", V4_BANK),
    (5, "admin_catalog_journal", V5_ADMIN),
    (6, "transfers_auctions", V6_TRADE),
    (7, "cars", V7_CARS),
    (8, "events_news_hall", V8_EVENTS),
    (9, "meta", V9_META),
    (10, "assets_production", V10_ASSETS),
    (11, "energy_market", V11_ENERGY),
    (12, "reputation", V12_REP),
    (13, "travel_contracts", V13_TRAVEL),
    (14, "corporations", V14_CORPS),
    (15, "credits_vip_cases", V15_PREMIUM),
    (16, "achievements_seasons", V16_SEASONS),
    (17, "energy_grids", V17_GRIDS),
    (18, "corp_events", V18_CORP_EVENTS),
    (19, "business_branches", V19_BRANCHES),
]
LATEST = MIGRATIONS[-1][0]


def get_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _has_user_data(db_path: str) -> bool:
    if not os.path.exists(db_path) or os.path.getsize(db_path) == 0:
        return False
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='users'").fetchone()
        return row is not None
    finally:
        conn.close()


def migrate(db_path: str, backup_dir: str, backup_keep: int = 7) -> int:
    """Приводит базу к последней версии. Возвращает итоговую версию."""
    folder = os.path.dirname(os.path.abspath(db_path))
    os.makedirs(folder, exist_ok=True)

    probe = sqlite3.connect(db_path)
    try:
        current = get_version(probe)
    finally:
        probe.close()
    if current >= LATEST:
        return current

    if _has_user_data(db_path):
        backup_file(db_path, backup_dir, f"premigrate-v{current}")
        rotate(backup_dir, f"premigrate-v{current}", max(backup_keep, 3))

    conn = sqlite3.connect(db_path, isolation_level=None, timeout=15)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        for version, name, sql in MIGRATIONS:
            if version <= current:
                continue
            log.info("Применяю миграцию %s: %s", version, name)
            script = f"BEGIN IMMEDIATE;\n{sql}\nPRAGMA user_version={version};\nCOMMIT;"
            try:
                conn.executescript(script)
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                log.exception("Миграция %s не применена, откат", version)
                raise
        return get_version(conn)
    finally:
        conn.close()
