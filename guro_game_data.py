"""Игровые константы. Значения перенесены из версии 0.3 без изменений баланса."""

CITIES = {
    "Москва": {"cost": 0, "income": 1.0, "desc": "Стартовый город", "region": "Центральный"},
    "Казань": {"cost": 2500, "income": 1.12, "desc": "Город торговли", "region": "Поволжье"},
    "Санкт-Петербург": {"cost": 5000, "income": 1.25, "desc": "Город больших возможностей", "region": "Северо-Западный"},
    "Новосибирск": {"cost": 8000, "income": 1.4, "desc": "Промышленный центр", "region": "Сибирь"},
    "Екатеринбург": {"cost": 7000, "income": 1.3, "desc": "Столица Урала: заводы и добыча", "region": "Урал"},
    "Сочи": {"cost": 6000, "income": 1.2, "desc": "Курортный город: премиальные товары", "region": "Юг"},
    "Владивосток": {"cost": 15000, "income": 1.35, "desc": "Морские ворота на востоке", "region": "Дальний Восток"},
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
    ("crude_oil", "Нефть", "product", "common", 40, "Сырьё для НПЗ."),
    ("gasoline", "Бензин", "product", "common", 90, "Топливо для АЗС."),
    ("diesel", "Дизель", "product", "common", 92, "Дизельное топливо."),
    ("jet_fuel", "Авиационное топливо", "product", "uncommon", 130, "Для аэропортов и авиации."),
    ("fuel_oil", "Мазут", "product", "common", 65, "Тяжёлое топливо для промышленности."),
    ("electricity", "Электроэнергия", "product", "common", 15, "Игровой товар: 1 единица = 1 МВт·ч."),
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
    "chief": {"credits.edit", "corp.edit", "travel.edit", "rep.edit", "market.edit", "asset.edit", "event.edit", "news.edit", "car.edit", "auction.edit", "player.view", "history.view", "money.edit", "item.edit", "vip.edit", "level.edit", "penalty.warn",
              "penalty.ban", "penalty.freeze", "catalog.edit", "settings.edit", "snapshot", "reset", "flags",
              "stats", "integrity", "backup", "adminlog", "errors"},
    "admin": {"credits.edit", "corp.edit", "travel.edit", "rep.edit", "market.edit", "asset.edit", "event.edit", "news.edit", "car.edit", "auction.edit", "player.view", "history.view", "money.edit", "item.edit", "vip.edit", "penalty.warn", "penalty.ban",
              "penalty.freeze", "snapshot", "flags", "stats", "integrity", "adminlog", "errors"},
    "moderator": {"rep.edit", "player.view", "history.view", "penalty.warn", "penalty.ban", "penalty.freeze", "flags", "stats"},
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
    # --- GURO ENERGY: нефть ---
    ("oil_rig_small", "Небольшая нефтяная вышка", "extractor", "common", 2_000_000, 300, "crude_oil", 30_000, 0, 24, 50, "Серия: 50 вышек на сервере."),
    ("oil_rig_industrial", "Промышленная нефтяная вышка", "extractor", "uncommon", 8_000_000, 800, "crude_oil", 80_000, 0, 24, 25, "Серия: 25 вышек."),
    ("oil_platform", "Крупная нефтяная платформа", "extractor", "rare", 30_000_000, 2_500, "crude_oil", 250_000, 0, 24, 10, "Серия: 10 платформ."),
    ("oil_offshore", "Морская нефтяная платформа", "extractor", "epic", 120_000_000, 8_000, "crude_oil", 800_000, 0, 24, 5, "Серия: 5 морских платформ."),
    ("oil_complex", "Сверхкрупный нефтяной комплекс", "extractor", "legendary", 600_000_000, 30_000, "crude_oil", 3_000_000, 0, 24, 2, "Серия: 2 комплекса на весь сервер."),
    # --- переработка и розница ---
    ("refinery_small", "Небольшой НПЗ", "factory", "uncommon", 5_000_000, 200, None, 0, 0, 24, None, "Бензин и дизель из нефти."),
    ("refinery_big", "Крупный НПЗ", "factory", "epic", 40_000_000, 400, None, 0, 0, 24, 5, "Серия: 5 заводов. Все виды топлива."),
    ("gas_small", "АЗС", "factory", "common", 800_000, 50, None, 0, 0, 24, None, "Продаёт бензин и дизель покупателям."),
    ("gas_network", "Региональная сеть АЗС", "factory", "rare", 30_000_000, 200, None, 0, 0, 24, 6, "Серия: 6 сетей. Продаёт все виды топлива."),
    # --- электроэнергетика ---
    ("power_solar", "Солнечная электростанция", "extractor", "common", 1_500_000, 150, "electricity", 100_000, 0, 24, None, "Чистая энергия без ограничений серии."),
    ("power_wind", "Ветровая электростанция", "extractor", "uncommon", 2_500_000, 250, "electricity", 130_000, 0, 24, None, "Ветряки на побережье."),
    ("power_thermal", "Тепловая электростанция", "extractor", "uncommon", 3_000_000, 600, "electricity", 220_000, 0, 24, None, "Надёжная выработка."),
    ("power_hydro", "Гидроэлектростанция", "extractor", "rare", 25_000_000, 4_000, "electricity", 1_000_000, 0, 24, 6, "Серия: 6 ГЭС."),
    ("power_nuclear", "Атомная электростанция", "extractor", "epic", 150_000_000, 20_000, "electricity", 6_000_000, 0, 24, 3, "Серия: 3 АЭС (игровая категория)."),
]
ENERGY_TYPE_IDS = ("oil_rig_small", "oil_rig_industrial", "oil_platform", "oil_offshore", "oil_complex", "refinery_small", "refinery_big", "gas_small",
                   "gas_network", "power_solar", "power_wind", "power_thermal", "power_hydro", "power_nuclear", "energy_holding")
ENERGY_ITEMS = ("crude_oil", "gasoline", "diesel", "jet_fuel", "fuel_oil", "electricity")
MARKET_FEE_PCT = 2
MARKET_MAX_OFFERS = 10
MARKET_PAGE = 6
SHARE_DAYS = 7
# id: (названия заводов, вход, выход, минут на 1 запуск)
RECIPES = {
    "parts": (("foundry",), {"res_iron": 50, "res_coal": 20}, {"parts_metal": 20}, 10, "Металлические детали"),
    "fuel": (("workshop", "foundry"), {"res_coal": 100}, {"fuel_industrial": 40}, 10, "Промышленное топливо"),
    "gold_bar": (("smelter",), {"res_gold": 30}, {"bar_gold": 10}, 20, "Золотой слиток"),
    "jewelry": (("jeweler",), {"res_diamond": 10, "bar_gold": 10}, {"jewelry_diamond": 10}, 30, "Ювелирное изделие"),
    "gasoline": (("refinery_small", "refinery_big"), {"crude_oil": 100}, {"gasoline": 50}, 15, "Бензин"),
    "diesel": (("refinery_small", "refinery_big"), {"crude_oil": 100}, {"diesel": 50}, 15, "Дизельное топливо"),
    "jet_fuel": (("refinery_big",), {"crude_oil": 100}, {"jet_fuel": 40}, 20, "Авиационное топливо"),
    "fuel_oil": (("refinery_big",), {"crude_oil": 100}, {"fuel_oil": 70}, 15, "Мазут"),
    "retail_gasoline": (("gas_small", "gas_network"), {"gasoline": 100}, {"G": 10_100}, 10, "Розница: бензин"),
    "retail_diesel": (("gas_small", "gas_network"), {"diesel": 100}, {"G": 10_300}, 10, "Розница: дизель"),
    "retail_jet": (("gas_network",), {"jet_fuel": 100}, {"G": 14_600}, 10, "Розница: авиатопливо"),
    "retail_fuel_oil": (("gas_network",), {"fuel_oil": 100}, {"G": 7_300}, 10, "Розница: мазут"),
}

# --- Репутация (этап 9) ---
REP_START = 70
REP_LEVELS = [(90, "БЕЗУПРЕЧНЫЙ"), (75, "НАДЁЖНЫЙ"), (60, "ХОРОШИЙ"), (40, "НЕЙТРАЛЬНЫЙ"), (25, "ПОДОЗРИТЕЛЬНЫЙ"), (10, "НИЗКОЕ ДОВЕРИЕ"), (1, "КРИТИЧЕСКИЙ")]
REP_DEAL_MIN = 1000                # сделки дешевле репутацию не дают (против накрутки мелкими сделками)
REP_PAIR_DAYS = 7                  # одна пара игроков даёт репутацию за сделку не чаще раза в неделю
REP_DAILY_GAIN_CAP = 5             # максимум прироста репутации за сутки из «обычных» источников
REP_REVIEW_WINDOW = 14 * 86400
REP_REVIEW_PAIR_DAYS = 30          # оценка одного и того же игрока меняет репутацию не чаще раза в 30 дней
REP_REVIEW_NEG_DAILY_CAP = 3       # массовая атака отзывами не опускает репутацию быстрее, чем на 3 в сутки
REP_STARS = {5: 2, 4: 1, 3: 0, 2: -1, 1: -2}
REP_RING_FLAG = 3                  # столько взаимных оценок за 30 дней — на проверку
REP_QUESTS = {
    "honest_deals": ("Честные сделки", "Завершить 5 сделок минимум с 3 разными игроками", 3, 7),
    "steady_play": ("Стабильная игра", "Забрать ежедневный бонус 7 раз", 2, 7),
    "clean_trader": ("Надёжный торговец", "Завершить 10 сделок без единой оценки ниже 3 звёзд", 4, 14),
}

# --- Города, поездки, региональные цены (этап 10) ---
CITY_COORDS = {"Москва": (55.75, 37.62), "Санкт-Петербург": (59.93, 30.34), "Казань": (55.79, 49.12), "Новосибирск": (55.03, 82.92),
               "Екатеринбург": (56.84, 60.61), "Сочи": (43.60, 39.73), "Владивосток": (43.12, 131.89)}
ROAD_FACTOR = 1.2
COST_PER_KM = {"Эконом": 5, "Средний": 8, "Спорт": 15, "Суперкар": 30, "Гиперкар": 60, "Эксклюзив": 100, "Секретный": 150}
TRIP_MIN_SECONDS = 600
TRIP_XP = 15
# множители NPC-цены продажи по городу и категории предмета (Москва — базовая цена; диапазон 90–115%)
CITY_PRICES = {
    "Казань": {"ore": 100, "product": 108},
    "Санкт-Петербург": {"ore": 95, "product": 106},
    "Новосибирск": {"ore": 115, "product": 92},
    "Екатеринбург": {"ore": 110, "product": 100},
    "Сочи": {"ore": 90, "product": 115},
    "Владивосток": {"ore": 105, "product": 112},
}
CONTRACT_COOLDOWN = 24 * 3600
CONTRACT_TIERS = {"common": 1, "rare": 2, "epic": 3, "legendary": 5}
# code, город, название, предмет, кол-во, награда G, редкость
CONTRACT_SEEDS = [
    ("msk_fuel", "Москва", "Снабжение столицы", "fuel_industrial", 200, 6_000, "common"),
    ("msk_crown", "Москва", "Заказ для ювелирного дома", "jewelry_diamond", 50, 48_000, "legendary"),
    ("spb_iron", "Санкт-Петербург", "Судоремонтная верфь", "res_iron", 100, 2_500, "common"),
    ("kzn_parts", "Казань", "Автозавод Поволжья", "parts_metal", 40, 3_600, "common"),
    ("nsk_coal", "Новосибирск", "Угольная теплоэлектростанция", "res_coal", 400, 4_000, "common"),
    ("ekb_iron", "Екатеринбург", "Металлургический комбинат", "res_iron", 300, 7_500, "common"),
    ("ekb_gold", "Екатеринбург", "Золотой запас банка", "bar_gold", 20, 7_000, "rare"),
    ("sochi_jewel", "Сочи", "Курортные бутики", "jewelry_diamond", 5, 4_500, "epic"),
    ("vvo_oil", "Владивосток", "Портовый терминал", "crude_oil", 500, 25_000, "rare"),
]


def city_price_pct(city: str, category: str) -> int:
    return CITY_PRICES.get(city, {}).get(category, 100)

# --- Корпорации (этап 11) ---
CORP_CREATE_COST = 1_000_000
CORP_MIN_LEVEL = 5
CORP_MIN_REP = 40
CORP_LOGOS = ("🦅", "🐺", "🦁", "🐉", "⚡", "🔥", "💎", "🚀", "🏛", "⚓")
CORP_BASE_MEMBERS = 10
CORP_MEMBERS_PER_LEVEL = 5
CORP_MAX_LEVEL = 10
CORP_LEAVE_COOLDOWN = 24 * 3600
CORP_INVITE_TTL = 3 * 86400
CORP_ROLES = {"president": 5, "vice": 4, "director": 3, "manager": 2, "member": 1}
CORP_ROLE_TITLES = {"president": "Президент", "vice": "Вице-президент", "director": "Директор", "manager": "Менеджер", "member": "Участник"}
CORP_DEPOSIT_STEPS = (10_000, 100_000, 1_000_000)
CORP_MIN_CHAMP_MEMBERS = 3
CORP_CHAMP_REWARDS = (2_000_000, 1_000_000, 500_000)
CORP_CHAMP_KEYS = ("income_collected", "ore_sold_value")
# квест: (название, ключ счётчика, цель на одного участника, базовая награда в казну, награда за участника)
CORP_QUESTS = {
    "mine": ("Корпоративная добыча", "mined_total", 150, 300_000, 20_000),
    "trade": ("Корпоративная торговля", "deals_done", 3, 400_000, 25_000),
    "earn": ("Корпоративный доход", "income_collected", 5_000, 500_000, 30_000),
}

# --- Кредиты, сертификаты, VIP, кейсы (этап 12) ---
BASE_BUSINESS_LIMIT = 10
# предмет-сертификат: (название, редкость, кредитов при обмене, шанс выпадения в шахте на 1 заход, в стотысячных)
CERTIFICATES = {
    "cert_common": ("Обычный сертификат", "common", 10, 800),
    "cert_silver": ("Серебряный сертификат", "uncommon", 30, 200),
    "cert_gold": ("Золотой сертификат", "rare", 100, 50),
    "cert_platinum": ("Платиновый сертификат", "epic", 350, 10),
    "cert_secret": ("Секретный сертификат", "secret", 2000, 1),
}
CONTRACT_CREDITS = {"common": 0, "rare": 5, "epic": 15, "legendary": 40}
# уровень: название, цена в кредитах (None — не продаётся), +мест предприятий, +% дохода, +% добычи, +% ежедневного бонуса, +% скорости производства
VIP_LEVELS = {
    1: ("Бронзовый", 300, 5, 5, 5, 10, 5),
    2: ("Серебряный", 700, 10, 8, 10, 20, 8),
    3: ("Золотой", 1500, 15, 12, 15, 35, 12),
    4: ("Алмазный", 3000, 20, 16, 20, 50, 16),
    5: ("Платиновый", 6000, 30, 20, 25, 75, 20),
    6: ("Секретный", None, 50, 25, 35, 100, 25),
}
VIP_SECRET_VALUE = 10_000          # «ценность» секретного VIP для компенсации дубля
VIP_TRANSFER_HOLD = 24 * 3600      # передать VIP можно не раньше чем через сутки после получения
CASE_TOTAL = 100_000               # сумма шансов любой таблицы = 100 %
# id: (название, валюта 'G'|'CR', цена, дневной лимит открытий, описание, таблица[(шанс, тип, ссылка, кол-во)])
CASES = {
    "bronze": ("Бронзовый кейс", "G", 50_000, 20, "Стартовые деньги и материалы.", [
        (35000, "money", None, 10_000), (20000, "money", None, 40_000), (4000, "money", None, 100_000), (15000, "item", "res_gold", 50),
        (15000, "item", "gasoline", 100), (9000, "item", "cert_common", 1), (1900, "item", "cert_silver", 1), (100, "vip", None, 1)]),
    "silver": ("Серебряный кейс", "G", 250_000, 10, "Деньги, слитки и сертификаты.", [
        (35000, "money", None, 50_000), (20000, "money", None, 200_000), (5000, "money", None, 500_000), (15000, "item", "bar_gold", 50),
        (12000, "item", "jewelry_diamond", 20), (9000, "item", "cert_silver", 1), (3700, "item", "cert_gold", 1), (300, "vip", None, 2)]),
    "gold": ("Золотой кейс", "G", 1_000_000, 5, "Крупные суммы и автомобиль.", [
        (35000, "money", None, 200_000), (20000, "money", None, 800_000), (4000, "money", None, 2_500_000), (5000, "car", "bmw_3", 1),
        (20000, "item", "bar_gold", 200), (12000, "item", "cert_gold", 1), (3500, "item", "cert_platinum", 1), (500, "vip", None, 3)]),
    "platinum": ("Платиновый кейс", "G", 5_000_000, 3, "Спортивные машины и платина.", [
        (34000, "money", None, 1_000_000), (20000, "money", None, 4_000_000), (3000, "money", None, 15_000_000), (2700, "money", None, 500_000),
        (3000, "car", "bmw_m5", 1), (20000, "item", "jewelry_diamond", 500), (16000, "item", "cert_platinum", 1), (500, "item", "cert_secret", 1), (800, "vip", None, 4)]),
    "diamond": ("Алмазный кейс", "G", 20_000_000, 2, "Суперкары и алмазные награды.", [
        (40000, "money", None, 5_000_000), (20000, "money", None, 15_000_000), (2500, "money", None, 60_000_000), (2000, "money", None, 2_000_000),
        (5000, "car", "porsche_911", 1), (800, "car", "lambo_huracan", 1), (25000, "item", "cert_platinum", 3), (4000, "item", "cert_secret", 1), (700, "vip", None, 5)]),
    "secret": ("Секретный кейс", "CR", 1500, 10, "Кредиты, платина и шанс на секретный VIP.", [
        (40000, "credits", None, 300), (20000, "credits", None, 800), (20000, "item", "cert_gold", 3), (12000, "item", "cert_platinum", 3),
        (3000, "item", "cert_secret", 1), (2000, "car", "lambo_huracan", 1), (2500, "vip", None, 5), (500, "vip", None, 6)]),
    "mythic": ("Мифический кейс", "CR", 5000, 5, "Гиперкары и самые редкие награды.", [
        (35000, "credits", None, 1000), (15000, "credits", None, 3000), (24000, "item", "cert_platinum", 5), (10000, "item", "cert_secret", 1),
        (8000, "money", None, 20_000_000), (1000, "car", "bugatti_chiron", 1), (1000, "car", "laferrari", 1), (1000, "vip", None, 6), (5000, "vip", None, 5)]),
    "millionaire": ("Кейс миллионера", "G", 12_000_000, 2, "Шанс сорвать миллиард G.", [
        (30000, "money", None, 1_000_000), (40000, "money", None, 5_000_000), (20000, "money", None, 10_000_000), (8000, "money", None, 25_000_000),
        (1900, "money", None, 100_000_000), (100, "money", None, 1_000_000_000)]),
    "credit": ("Кейс кредитов", "G", 300_000, 10, "Только кредиты.", [
        (50000, "credits", None, 5), (30000, "credits", None, 10), (15000, "credits", None, 25), (4500, "credits", None, 60), (500, "credits", None, 200)]),
    "vip": ("VIP-кейс", "CR", 800, 10, "Гарантированный VIP (или компенсация кредитами).", [
        (60000, "vip", None, 1), (25000, "vip", None, 2), (11000, "vip", None, 3), (3000, "vip", None, 4), (900, "vip", None, 5), (100, "vip", None, 6)]),
}
