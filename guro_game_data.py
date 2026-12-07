"""Игровые константы. Значения перенесены из версии 0.3 без изменений баланса."""

CITIES = {
    "Москва": {"cost": 0, "income": 1.0, "desc": "Стартовый город"},
    "Казань": {"cost": 2500, "income": 1.12, "desc": "Город торговли"},
    "Санкт-Петербург": {"cost": 5000, "income": 1.25, "desc": "Город больших возможностей"},
    "Новосибирск": {"cost": 8000, "income": 1.4, "desc": "Промышленный центр"},
}
ORE_PRICE = {"Уголь": 8, "Железо": 20, "Золото": 75, "Алмаз": 250}
BUSINESSES = {
    "Ларёк": {"price": 1500, "income": 180, "level": 1},
    "Магазин": {"price": 7000, "income": 850, "level": 2},
    "Завод": {"price": 25000, "income": 3200, "level": 3},
    "Нефтекомпания": {"price": 90000, "income": 12500, "level": 4},
}
# (ресурс, шанс, мин, макс)
MINING = [
    ("Уголь", 0.58, 1, 4), ("Железо", 0.27, 1, 3),
    ("Золото", 0.12, 1, 2), ("Алмаз", 0.03, 1, 1),
]
COOLDOWN = 45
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
