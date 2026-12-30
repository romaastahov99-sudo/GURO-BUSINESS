from aiogram.utils.keyboard import InlineKeyboardBuilder

from guro_game_data import BANK_DEPOSIT_STEPS, BANK_WITHDRAW_STEPS, BUSINESSES, CITIES
from guro_fmt import gshort, money
from guro_game_stats import KINDS


def main_kb(staff: bool = False):
    kb = InlineKeyboardBuilder()
    for label, data in [
        ("👤 Профиль", "profile"), ("⛏ Шахта", "mine"),
        ("🏙 Города", "cities"), ("🏪 Бизнес", "business"),
        ("🏦 Банк", "bank"), ("🎒 Инвентарь", "inventory"),
        ("📦 Продать руду", "sell"), ("🎁 Ежедневный бонус", "daily"),
        ("🏆 Топ игроков", "top"), ("🔨 Аукцион", "auc"),
        ("🚗 Автомобили", "car"), ("🏭 Активы", "ast"), ("🏠 Недвижимость", "est"), ("⚡ Энергетика", "eng"), ("🛡 Репутация", "rep"), ("👥 Корпорация", "corp"), ("💎 Кредиты и VIP", "cred"), ("🎁 Кейсы", "cases"), ("🏅 Достижения", "ach"), ("🏺 Музей", "museum"), ("📋 Задания", "tasks"), ("🍂 Сезон", "season"), ("🎉 События", "ev"),
        ("📰 Новости", "news"), ("🏛 Зал славы", "hall"), ("📊 Статистика мира", "world"), ("❓ Помощь", "help"),
    ]:
        kb.button(text=label, callback_data=data)
    if staff:
        kb.button(text="🛠 Администрация", callback_data="adm")
    kb.adjust(*([2] * 15), 1, 1)
    return kb.as_markup()


def back_kb(extra=None):
    kb = InlineKeyboardBuilder()
    for text, data in extra or []:
        kb.button(text=text, callback_data=data)
    kb.button(text="⬅️ Меню", callback_data="home")
    kb.adjust(1)
    return kb.as_markup()


def confirm_kb(yes_data: str, back_data: str, yes_text="✅ Подтвердить"):
    kb = InlineKeyboardBuilder()
    kb.button(text=yes_text, callback_data=yes_data)
    kb.button(text="↩️ Отмена", callback_data=back_data)
    kb.adjust(2)
    return kb.as_markup()


def business_kb():
    kb = InlineKeyboardBuilder()
    for name in BUSINESSES:
        kb.button(text=f"🛒 {name} · {gshort(BUSINESSES[name]['price'])}", callback_data=f"buy:{name}")
    kb.button(text="💵 Собрать доход", callback_data="collect")
    kb.button(text="📍 Филиалы", callback_data="branches")
    kb.button(text="⬅️ Меню", callback_data="home")
    kb.adjust(1)
    return kb.as_markup()


def cities_kb(current: str):
    kb = InlineKeyboardBuilder()
    for name, spec in CITIES.items():
        if name != current:
            kb.button(text=f"Переехать: {name} ({money(spec['cost'])})", callback_data=f"city:{name}")
    kb.button(text="🚗 Поездка на автомобиле", callback_data="trv")
    kb.button(text="📜 Контракты города", callback_data="ctr")
    kb.button(text="🗺 Карта и цены", callback_data="cmap")
    kb.button(text="⬅️ Меню", callback_data="home")
    kb.adjust(1)
    return kb.as_markup()


def bank_kb():
    kb = InlineKeyboardBuilder()
    for amount in BANK_DEPOSIT_STEPS:
        kb.button(text=f"Внести {money(amount)}", callback_data=f"deposit:{amount}")
    for amount in BANK_WITHDRAW_STEPS:
        kb.button(text=f"Снять {money(amount)}", callback_data=f"withdraw:{amount}")
    kb.button(text="⬅️ Меню", callback_data="home")
    kb.adjust(2, 2, 2, 1)
    return kb.as_markup()


def top_kb(kind: str, user_ids):
    kb = InlineKeyboardBuilder()
    for key, (label, _, _) in KINDS.items():
        kb.button(text=("• " if key == kind else "") + label, callback_data=f"top:{key}")
    for i, uid in enumerate(user_ids, 1):
        kb.button(text=str(i), callback_data=f"pub:{uid}")
    kb.button(text="⬅️ Меню", callback_data="home")
    n = len(user_ids)
    rows = [2, 2] + [5] * (n // 5) + ([n % 5] if n % 5 else []) + [1]
    kb.adjust(*rows)
    return kb.as_markup()
