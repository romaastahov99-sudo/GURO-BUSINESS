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
    ("parts_metal", "Металлические детали", "product", "uncommon", 75, "Продукция литейного производства."),
    ("fuel_industrial", "Промышленное топливо", "product", "common", 25, "Топливо для промышленности."),
    ("bar_gold", "Золотой слиток", "product", "rare", 270, "Слиток из переплавленного золота."),
    ("jewelry_diamond", "Ювелирное изделие", "product", "epic", 700, "Огранённый алмаз в золотой оправе."),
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
    "chief": {"asset.edit", "event.edit", "news.edit", "car.edit", "auction.edit", "player.view", "history.view", "money.edit", "item.edit", "vip.edit", "level.edit", "penalty.warn",
              "penalty.ban", "penalty.freeze", "catalog.edit", "settings.edit", "snapshot", "reset", "flags",
              "stats", "integrity", "backup", "adminlog", "errors"},
    "admin": {"asset.edit", "event.edit", "news.edit", "car.edit", "auction.edit", "player.view", "history.view", "money.edit", "item.edit", "vip.edit", "penalty.warn", "penalty.ban",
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

# --- Автомобили (этап 5) ---
CAR_FEE_PCT = 3                    # комиссия рынка автомобилей с продавца
CAR_MAX_LISTINGS = 5
# id, название, класс, редкость, цена салона (0 — в салоне не продаётся), рыночная стоимость, скорость (игровая), лимит серии (None = без лимита), описание
CAR_MODELS = [
    ("lada_granta", "Lada Granta", "Эконом", "common", 120_000, 110_000, 170, None, "Надёжный старт для любого предпринимателя."),
    ("lada_vesta", "Lada Vesta", "Эконом", "common", 190_000, 175_000, 185, None, "Современный городской седан."),
    ("kia_rio", "Kia Rio", "Эконом", "common", 250_000, 230_000, 190, None, "Практичный и экономичный."),
    ("hyundai_solaris", "Hyundai Solaris", "Эконом", "common", 260_000, 240_000, 190, None, "Самый массовый седан сервера."),
    ("vw_polo", "Volkswagen Polo", "Эконом", "common", 280_000, 260_000, 195, None, "Немецкая надёжность в компакте."),
    ("bmw_3", "BMW 3 Series", "Средний", "uncommon", 1_200_000, 1_100_000, 240, None, "Спортивный бизнес-седан."),
    ("mb_c", "Mercedes-Benz C-Class", "Средний", "uncommon", 1_400_000, 1_300_000, 235, None, "Статус и комфорт."),
    ("audi_a4", "Audi A4", "Средний", "uncommon", 1_300_000, 1_200_000, 238, None, "Полный привод и сдержанный стиль."),
    ("toyota_camry", "Toyota Camry", "Средний", "uncommon", 1_100_000, 1_050_000, 225, None, "Выбор уверенных управленцев."),
    ("bmw_m5", "BMW M5", "Спорт", "rare", 6_000_000, 5_600_000, 305, None, "Седан с характером суперкара."),
    ("amg_e63", "Mercedes-AMG E63", "Спорт", "rare", 6_500_000, 6_100_000, 300, None, "Мощь в строгом костюме."),
    ("porsche_911", "Porsche 911", "Спорт", "rare", 9_000_000, 8_400_000, 320, None, "Икона спортивных купе."),
    ("nissan_gtr", "Nissan GT-R", "Спорт", "rare", 8_000_000, 7_500_000, 315, None, "Легенда с прозвищем Godzilla."),
    ("lambo_huracan", "Lamborghini Huracán", "Суперкар", "epic", 40_000_000, 38_000_000, 325, None, "Эмоции на четырёх колёсах."),
    ("ferrari_f8", "Ferrari F8", "Суперкар", "epic", 45_000_000, 42_000_000, 340, None, "Красный символ скорости."),
    ("mclaren_720s", "McLaren 720S", "Суперкар", "epic", 42_000_000, 40_000_000, 341, None, "Технологичный суперкар."),
    ("bugatti_chiron", "Bugatti Chiron", "Гиперкар", "legendary", 300_000_000, 280_000_000, 420, None, "Вершина автомобильной инженерии."),
    ("mclaren_p1", "McLaren P1", "Гиперкар", "legendary", 280_000_000, 260_000_000, 350, None, "Гибридный гиперкар."),
    ("laferrari", "Ferrari LaFerrari", "Гиперкар", "legendary", 290_000_000, 270_000_000, 352, None, "Флагман Ferrari."),
    ("porsche_918", "Porsche 918 Spyder", "Гиперкар", "legendary", 260_000_000, 245_000_000, 345, None, "Гибридный родстер."),
    ("guro_phantom_x", "GURO Phantom X", "Эксклюзив", "mythic", 0, 800_000_000, 450, 5, "Эксклюзивный GURO. Всего 5 экземпляров на сервере."),
    ("guro_royal_gt", "GURO Royal GT", "Эксклюзив", "mythic", 0, 500_000_000, 430, 10, "Королевский гран-туризмо. Всего 10 экземпляров."),
    ("guro_emperor", "GURO Emperor", "Секретный", "secret", 0, 2_000_000_000, 480, 3, "Секретная модель. Всего 3 экземпляра."),
    ("guro_one", "GURO One", "Секретный", "secret", 0, 10_000_000_000, 520, 1, "Единственный автомобиль на весь сервер."),
]
CAR_RARITY_COLORS = {"common": (148, 163, 184), "uncommon": (74, 222, 128), "rare": (96, 165, 250), "epic": (192, 132, 252),
                     "legendary": (251, 191, 36), "mythic": (244, 114, 182), "secret": (248, 113, 113)}

# --- События, новости, зал славы (этап 6) ---
EVENT_METRICS = {   # метрика события = прирост реального счётчика игрока с момента вступления
    "mined_total": "Добыто ресурсов",
    "income_collected": "Собрано дохода предприятий, G",
    "ore_sold_value": "Выручка от продажи руды, G",
    "business_bought": "Куплено предприятий",
    "auctions_sold": "Продано лотов на аукционе",
    "auction_volume": "Оборот на аукционе, G",
    "bids_placed": "Сделано ставок",
}
EVENT_MAX_HOURS = 24 * 30
NEWS_RECORD_MIN = 1_000_000          # сделка на аукционе от этой суммы и дороже предыдущего рекорда — в новости
NEWS_PAGE = 6
HOF_MILLIONAIRE = 1_000_000
HOF_BILLIONAIRE = 1_000_000_000

# --- Активы, производство (этап 7) ---
ASSET_FEE_PCT = 3
ASSET_MAX_LISTINGS = 5
ASSET_MAX_LEVEL = 10
# id, название, категория, редкость, цена первой продажи, содержание (G в час; для заводов — G за запуск), предмет добычи,
# выработка (тысячных долей предмета в час на 1 уровне), доход G/час, ёмкость (часов накопления), лимит серии, описание
ASSET_TYPES = [
    ("coal_mine", "Угольный разрез", "extractor", "common", 300_000, 100, "res_coal", 100_000, 0, 24, None, "Добывает уголь, пока ты занят другими делами."),
    ("iron_quarry", "Железный карьер", "extractor", "common", 600_000, 150, "res_iron", 40_000, 0, 24, None, "Стабильная добыча железа."),
    ("workshop", "Мастерская", "factory", "common", 250_000, 50, None, 0, 0, 24, None, "Простое производство: топливо."),
    ("foundry", "Литейный завод", "factory", "uncommon", 1_500_000, 100, None, 0, 0, 24, None, "Металлические детали и топливо."),
    ("smelter", "Золотоплавильня", "factory", "rare", 2_500_000, 250, None, 0, 0, 24, None, "Переплавка золота в слитки."),
    ("jeweler", "Ювелирное производство", "factory", "epic", 8_000_000, 600, None, 0, 0, 24, None, "Ювелирные изделия из алмазов и золота."),
    ("gold_field", "Золотое месторождение", "extractor", "rare", 4_000_000, 500, "res_gold", 60_000, 0, 24, 12, "Ограниченная серия: всего 12 на сервере."),
    ("diamond_mine", "Алмазный рудник", "extractor", "epic", 6_000_000, 800, "res_diamond", 12_000, 0, 24, 7, "Ограниченная серия: всего 7 на сервере."),
    ("port", "Международный порт", "income", "legendary", 500_000_000, 5_000, None, 0, 60_000, 24, 4, "Ограниченная серия: всего 4 порта."),
    ("airport", "Крупный аэропорт", "income", "mythic", 1_500_000_000, 12_000, None, 0, 150_000, 24, 3, "Ограниченная серия: всего 3 аэропорта."),
    ("energy_holding", "Энергетический холдинг GURO", "income", "secret", 0, 30_000, None, 0, 400_000, 24, 1, "Единственный в мире. Выдаётся только особым решением."),
]
# id: (названия заводов, вход, выход, минут на 1 запуск)
RECIPES = {
    "parts": (("foundry",), {"res_iron": 50, "res_coal": 20}, {"parts_metal": 20}, 10, "Металлические детали"),
    "fuel": (("workshop", "foundry"), {"res_coal": 100}, {"fuel_industrial": 40}, 10, "Промышленное топливо"),
    "gold_bar": (("smelter",), {"res_gold": 30}, {"bar_gold": 10}, 20, "Золотой слиток"),
    "jewelry": (("jeweler",), {"res_diamond": 10, "bar_gold": 10}, {"jewelry_diamond": 10}, 30, "Ювелирное изделие"),
}
