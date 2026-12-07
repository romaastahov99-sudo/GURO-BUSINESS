from aiogram.utils.keyboard import InlineKeyboardBuilder

from guro_game_data import BANK_DEPOSIT_STEPS, BANK_WITHDRAW_STEPS, BUSINESSES, CITIES
from guro_fmt import money


def main_kb():
    kb = InlineKeyboardBuilder()
    for label, data in [
        ("👤 Профиль", "profile"), ("⛏ Шахта", "mine"),
        ("🏙 Города", "cities"), ("🏪 Бизнес", "business"),
        ("🏦 Банк", "bank"), ("🎒 Инвентарь", "inventory"),
        ("📦 Продать руду", "sell"), ("🎁 Ежедневный бонус", "daily"),
        ("🏆 Топ игроков", "top"), ("📊 Статистика мира", "world"),
        ("❓ Помощь", "help"),
    ]:
        kb.button(text=label, callback_data=data)
    kb.adjust(2, 2, 2, 2, 2, 1)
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
        kb.button(text=f"Купить: {name}", callback_data=f"buy:{name}")
    kb.button(text="💵 Собрать доход", callback_data="collect")
    kb.button(text="⬅️ Меню", callback_data="home")
    kb.adjust(1)
    return kb.as_markup()


def cities_kb(current: str):
    kb = InlineKeyboardBuilder()
    for name, spec in CITIES.items():
        if name != current:
            kb.button(text=f"Переехать: {name} ({money(spec['cost'])})", callback_data=f"city:{name}")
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
