"""Игровые константы. Значения перенесены из версии 0.3 без изменений баланса."""

CITIES = {
    "Москва": {"cost": 0, "income": 1.0, "desc": "Стартовый город"},
    "Казань": {"cost": 2500, "income": 1.12, "desc": "Город торговли"},
    "Санкт-Петербург": {"cost": 5000, "income": 1.25, "desc": "Город больших возможностей"},
    "Новосибирск": {"cost": 8000, "income": 1.4, "desc": "Промышленный центр"},
}
# Каталог стартовых предметов (id, название, категория, редкость, цена, описание). Источник правды после
# первого запуска — таблица items в БД (админ может менять цену, флаги, включать и отключать предметы).
SEED_ITEMS = [
    ("res_coal", "Уголь", "ore", "common", 8, "Базовое топливо для промышленности."),
    ("res_iron", "Железо", "ore", "common", 20, "Основа металлургии и производства деталей."),
    ("res_gold", "Золото", "ore", "rare", 75, "Благородный металл: ценится на рынке."),
    ("res_diamond", "Алмаз", "ore", "epic", 250, "Редкий драгоценный камень."),
]
BUSINESSES = {
    "Ларёк": {"price": 1500, "income": 180, "level": 1},
    "Магазин": {"price": 7000, "income": 850, "level": 2},
    "Завод": {"price": 25000, "income": 3200, "level": 3},
    "Нефтекомпания": {"price": 90000, "income": 12500, "level": 4},
}
# (ресурс, шанс, мин, макс)
MINING = [
    ("res_coal", 0.58, 1, 4), ("res_iron", 0.27, 1, 3),
    ("res_gold", 0.12, 1, 2), ("res_diamond", 0.03, 1, 1),
]
COOLDOWN = 20
MINE_XP = 20
LEVEL_REWARD = 100  # за каждый новый уровень: 100 × номер уровня
XP_BUY_MIN = 10
XP_COLLECT = 5
XP_SELL = 10
XP_DAILY = 10
INCOME_CYCLE = 3600
INCOME_MAX_CYCLES = 24
BANK_DEPOSIT_STEPS = (500, 1000, 5000)
BANK_WITHDRAW_STEPS = (500, 1000)
DAILY_BASE = 500
DAILY_PER_LEVEL = 50
REFERRAL_INVITER = 500
REFERRAL_NEW = 250
ADMIN_MAX_AMOUNT = 10 ** 12

# --- Банк (этап 2б) ---
# Срочные вклады: процент за весь срок, фиксируется при открытии.
DEPOSIT_KINDS = {
    "d1": {"name": "Короткий", "hours": 24, "rate_pct": 2, "min": 1000},
    "d3": {"name": "Стандарт", "hours": 72, "rate_pct": 8, "min": 5000},
    "d7": {"name": "Долгий", "hours": 168, "rate_pct": 20, "min": 20000},
}
DEPOSIT_STEPS = (1000, 5000, 20000, 50000, 100000)
MAX_OPEN_DEPOSITS = 3
MAX_DEPOSIT = 1_000_000
EARLY_CLOSE_FEE_PCT = 5          # при досрочном закрытии проценты сгорают, плюс комиссия с тела
# Кредит: один активный, лимит растёт с уровнем. Ставка кредита выше ставки любого вклада
# того же срока — взять кредит и положить под проценты невыгодно (проверяется тестом).
LOAN_MIN_LEVEL = 3
LOAN_PER_LEVEL = 2000
LOAN_MAX = 100_000
LOAN_STEPS = (1000, 5000, 10000, 25000, 50000)
LOAN_RATE_PCT = 10
LOAN_DAYS = 3
LOAN_LATE_FEE_PCT = 5            # разовый штраф за просрочку, от тела кредита

# --- Администрация, антифрод (этап 3) ---
ROLES = ("owner", "chief", "admin", "moderator")
ROLE_TITLES = {"owner": "Владелец", "chief": "Главный администратор", "admin": "Администратор", "moderator": "Модератор"}
PERMS = {
    "owner": {"*"},
    "chief": {"auction.edit", "player.view", "history.view", "money.edit", "item.edit", "vip.edit", "level.edit", "penalty.warn",
              "penalty.ban", "penalty.freeze", "catalog.edit", "settings.edit", "snapshot", "reset", "flags",
              "stats", "integrity", "backup", "adminlog", "errors"},
    "admin": {"auction.edit", "player.view", "history.view", "money.edit", "item.edit", "vip.edit", "penalty.warn", "penalty.ban",
              "penalty.freeze", "snapshot", "flags", "stats", "integrity", "adminlog", "errors"},
    "moderator": {"player.view", "history.view", "penalty.warn", "penalty.ban", "penalty.freeze", "flags", "stats"},
}
ROLE_RANK = {"owner": 4, "chief": 3, "admin": 2, "moderator": 1}
PENALTY_KINDS = ("warn", "ban", "freeze")
FLAG_BIG_GAIN = 5_000_000            # разовое начисление из игровых источников — на проверку
FLAG_RATE_COUNT = 80                 # столько начислений за минуту — на проверку
FLAG_DEDUP_SECONDS = 600
GAIN_RULE_PREFIXES = ("business_income", "sell_ores", "daily_bonus", "referral", "level_reward")
ADMIN_CONFIRM_TTL = 600
PAGE_SIZE = 8

# --- Переводы и аукцион (этап 4) ---
TRANSFER_FEE_PCT = 1               # комиссия с денежных переводов (сгорает) — против «ферм» из альт-аккаунтов
TRANSFER_MIN_LEVEL = 2             # отправлять деньги и предметы можно с этого уровня
TRANSFER_DAILY_PER_LEVEL = 20_000  # суточный лимит денежных переводов = это × уровень
TRANSFER_DAILY_MAX = 5_000_000
FLAG_TRANSFER = 1_000_000          # крупный перевод — на проверку
FLAG_PAIR_COUNT = 10               # столько переводов между одной парой за сутки — на проверку
AUCTION_FEE_PCT = 5                # комиссия аукциона с цены продажи (платит продавец)
AUCTION_MAX_ACTIVE = 5             # активных лотов у одного продавца
AUCTION_HOURS = (1, 6, 24, 72)
AUCTION_SNIPE_WINDOW = 120         # ставка за столько секунд до конца продлевает торги
AUCTION_SNIPE_EXTEND = 120
AUCTION_BID_CANCEL_LOCK = 600      # за 10 минут до конца свою ставку отменить нельзя
AUCTION_PAIR_FLAG = 3              # столько продаж одной пары продавец-покупатель за 7 дней — на проверку
