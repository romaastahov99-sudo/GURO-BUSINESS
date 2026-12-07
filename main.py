import asyncio
import logging
import os
import random
import time
from datetime import datetime, date
from typing import Optional

import aiosqlite
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import Message, CallbackQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x.isdigit()}
DB_PATH = os.getenv("DB_PATH", "guro_business.db")
if not TOKEN:
    raise RuntimeError("Не задан BOT_TOKEN. Скопируй .env.example в .env и вставь токен от BotFather.")

logging.basicConfig(level=logging.INFO)
bot = Bot(TOKEN)
dp = Dispatcher()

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
MINING = [
    ("Уголь", 0.58, 1, 4), ("Железо", 0.27, 1, 3),
    ("Золото", 0.12, 1, 2), ("Алмаз", 0.03, 1, 1)
]
COOLDOWN = 45

def money(n):
    return f"{int(n):,}".replace(",", " ") + " G"

async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
            balance INTEGER NOT NULL DEFAULT 1000, bank INTEGER NOT NULL DEFAULT 0,
            xp INTEGER NOT NULL DEFAULT 0, level INTEGER NOT NULL DEFAULT 1,
            city TEXT NOT NULL DEFAULT 'Москва', last_mine INTEGER NOT NULL DEFAULT 0,
            last_daily TEXT, vip INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
        )""")
        await db.execute("""CREATE TABLE IF NOT EXISTS inventory(
            user_id INTEGER, item TEXT, amount INTEGER DEFAULT 0,
            PRIMARY KEY(user_id,item)
        )""")
        await db.execute("""CREATE TABLE IF NOT EXISTS businesses(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, name TEXT,
            level INTEGER DEFAULT 1, last_claim INTEGER DEFAULT 0
        )""")
        await db.execute("""CREATE TABLE IF NOT EXISTS audit(
            id INTEGER PRIMARY KEY AUTOINCREMENT, admin_id INTEGER, target_id INTEGER,
            action TEXT, amount INTEGER, created_at TEXT
        )""")
        await db.commit()

async def get_user(uid):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM users WHERE user_id=?", (uid,))
        return await cur.fetchone()

async def ensure_user(user, ref: Optional[int] = None):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT user_id FROM users WHERE user_id=?", (user.id,))
        exists = await cur.fetchone()
        if not exists:
            await db.execute("INSERT INTO users(user_id,username,first_name,created_at) VALUES(?,?,?,?)",
                             (user.id, user.username or "", user.first_name or "", datetime.now().isoformat()))
            if ref and ref != user.id:
                await db.execute("UPDATE users SET balance=balance+500 WHERE user_id=?", (ref,))
                await db.execute("UPDATE users SET balance=balance+250 WHERE user_id=?", (user.id,))
        else:
            await db.execute("UPDATE users SET username=?,first_name=? WHERE user_id=?",
                             (user.username or "", user.first_name or "", user.id))
        await db.commit()

async def change(uid, field, amount):
    if field not in ("balance", "bank", "xp"):
        return
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(f"UPDATE users SET {field}=MAX(0,{field}+?) WHERE user_id=?", (int(amount), uid))
        if field == "xp":
            await db.execute("UPDATE users SET level=1+(xp/500) WHERE user_id=?", (uid,))
        await db.commit()

async def inv(uid, item, amount):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""INSERT INTO inventory(user_id,item,amount) VALUES(?,?,?)
        ON CONFLICT(user_id,item) DO UPDATE SET amount=MAX(0,amount+excluded.amount)""",
                         (uid, item, amount))
        await db.commit()

async def get_inv(uid):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT item,amount FROM inventory WHERE user_id=? AND amount>0 ORDER BY amount DESC", (uid,))
        return await cur.fetchall()

def main_kb():
    kb = InlineKeyboardBuilder()
    for label, data in [
        ("👤 Профиль", "profile"), ("⛏ Шахта", "mine"),
        ("🏙 Города", "cities"), ("🏪 Бизнес", "business"),
        ("🏦 Банк", "bank"), ("🎒 Инвентарь", "inventory"),
        ("📦 Продать руду", "sell"), ("🎁 Ежедневный бонус", "daily"),
        ("🏆 Топ игроков", "top"), ("📊 Статистика мира", "world"),
        ("❓ Помощь", "help")
    ]:
        kb.button(text=label, callback_data=data)
    kb.adjust(2, 2, 2, 2, 2, 1)
    return kb.as_markup()

async def profile_text(uid):
    u = await get_user(uid)
    owned = await get_businesses(uid)
    return (f"👤 <b>{u['first_name'] or 'Игрок'}</b>\n"
            f"🆔 <code>{uid}</code>\n"
            f"🏙 Город: <b>{u['city']}</b>\n"
            f"⭐ Уровень: <b>{u['level']}</b> · XP: {u['xp']}\n"
            f"💰 На руках: <b>{money(u['balance'])}</b>\n"
            f"🏦 В банке: <b>{money(u['bank'])}</b>\n"
            f"🏪 Предприятий: <b>{len(owned)}</b>\n"
            f"👑 VIP: {'Да' if u['vip'] else 'Нет'}")

async def get_businesses(uid):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT id,name,level,last_claim FROM businesses WHERE user_id=?", (uid,))
        return await cur.fetchall()

@dp.message(CommandStart())
async def start(m: Message):
    parts = (m.text or "").split(maxsplit=1)
    ref = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
    await ensure_user(m.from_user, ref)
    await m.answer(
        "🌐 <b>GURO BUSINESS</b>\nДобро пожаловать в деловой мир!\n\n"
        "Развивайся, добывай ресурсы, покупай предприятия, открывай новые города и соревнуйся с другими игроками.\n\n"
        "🎁 На старте у тебя 1 000 G. Нажми кнопку ниже.",
        reply_markup=main_kb())

@dp.message(Command("menu"))
async def menu(m: Message):
    await ensure_user(m.from_user)
    await m.answer("🌐 <b>Главное меню GURO BUSINESS</b>", reply_markup=main_kb())

@dp.message(Command("me"))
async def me(m: Message):
    await ensure_user(m.from_user)
    await m.answer(await profile_text(m.from_user.id), reply_markup=main_kb())

@dp.message(Command("myid"))
async def myid(m: Message):
    await m.answer(f"Твой Telegram ID: <code>{m.from_user.id}</code>")

@dp.callback_query(F.data == "profile")
async def cb_profile(c: CallbackQuery):
    await c.message.edit_text(await profile_text(c.from_user.id), reply_markup=main_kb())
    await c.answer()

@dp.callback_query(F.data == "mine")
async def cb_mine(c: CallbackQuery):
    await ensure_user(c.from_user)
    u = await get_user(c.from_user.id)
    now = int(time.time())
    wait = COOLDOWN - (now - u["last_mine"])
    if wait > 0:
        await c.answer(f"Шахта восстановится через {wait} сек.", show_alert=True)
        return
    r = random.random()
    acc = 0
    item = MINING[-1][0]
    qty = 1
    for name, chance, low, high in MINING:
        acc += chance
        if r <= acc:
            item, qty = name, random.randint(low, high)
            break
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET last_mine=? WHERE user_id=?", (now, c.from_user.id))
        await db.commit()
    await inv(c.from_user.id, item, qty)
    await change(c.from_user.id, "xp", 20)
    await c.message.edit_text(f"⛏ <b>Добыча завершена!</b>\nТы добыл: <b>{item} × {qty}</b>\n⭐ +20 XP\n\nСледующая добыча через {COOLDOWN} секунд.", reply_markup=main_kb())
    await c.answer("Ресурсы добавлены в инвентарь!")

@dp.callback_query(F.data == "cities")
async def cb_cities(c: CallbackQuery):
    u = await get_user(c.from_user.id)
    kb = InlineKeyboardBuilder()
    lines = ["🏙 <b>Города</b>", f"Твой город: {u['city']}", ""]
    for name, data in CITIES.items():
        lines.append(f"• <b>{name}</b> — {money(data['cost'])}. {data['desc']}")
        if name != u["city"]:
            kb.button(text=f"Переехать: {name}", callback_data=f"city:{name}")
    kb.button(text="⬅️ Меню", callback_data="home")
    kb.adjust(1)
    await c.message.edit_text("\n".join(lines), reply_markup=kb.as_markup())
    await c.answer()

@dp.callback_query(F.data.startswith("city:"))
async def cb_city(c: CallbackQuery):
    city = c.data.split(":",1)[1]
    if city not in CITIES:
        await c.answer("Неизвестный город", show_alert=True); return
    u = await get_user(c.from_user.id)
    cost = CITIES[city]["cost"]
    if u["balance"] < cost:
        await c.answer(f"Не хватает {money(cost-u['balance'])}", show_alert=True); return
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET balance=balance-?,city=? WHERE user_id=?", (cost,city,c.from_user.id))
        await db.commit()
    await c.answer(f"Ты переехал в {city}!")
    await cb_cities(c)

@dp.callback_query(F.data == "business")
async def cb_business(c: CallbackQuery):
    u = await get_user(c.from_user.id)
    owned = await get_businesses(c.from_user.id)
    kb = InlineKeyboardBuilder()
    lines = ["🏪 <b>Бизнес-центр</b>", f"Твой баланс: {money(u['balance'])}", "", "<b>Доступные предприятия:</b>"]
    for name, data in BUSINESSES.items():
        lines.append(f"• {name}: цена {money(data['price'])}, доход {money(data['income'])} за сбор")
        kb.button(text=f"Купить: {name}", callback_data=f"buy:{name}")
    lines += ["", f"Твоих предприятий: {len(owned)}", "Нажми «Собрать доход», чтобы получить прибыль."]
    kb.button(text="💵 Собрать доход", callback_data="collect")
    kb.button(text="⬅️ Меню", callback_data="home")
    kb.adjust(1)
    await c.message.edit_text("\n".join(lines), reply_markup=kb.as_markup())
    await c.answer()

@dp.callback_query(F.data.startswith("buy:"))
async def cb_buy(c: CallbackQuery):
    name = c.data.split(":",1)[1]
    if name not in BUSINESSES: await c.answer("Нет такого бизнеса", show_alert=True); return
    data = BUSINESSES[name]
    u = await get_user(c.from_user.id)
    if u["balance"] < data["price"]:
        await c.answer(f"Не хватает {money(data['price']-u['balance'])}", show_alert=True); return
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET balance=balance-? WHERE user_id=?", (data["price"],c.from_user.id))
        await db.execute("INSERT INTO businesses(user_id,name,last_claim) VALUES(?,?,?)", (c.from_user.id,name,int(time.time())))
        await db.commit()
    await c.answer(f"Куплено: {name}!")
    await cb_business(c)

@dp.callback_query(F.data == "collect")
async def cb_collect(c: CallbackQuery):
    owned = await get_businesses(c.from_user.id)
    now = int(time.time())
    total = 0
    async with aiosqlite.connect(DB_PATH) as db:
        for bid, name, level, last in owned:
            cycles = min(24, max(0, (now-last)//3600))
            if cycles:
                income = BUSINESSES[name]["income"] * level * cycles
                total += income
                await db.execute("UPDATE businesses SET last_claim=? WHERE id=?", (last+cycles*3600,bid))
        await db.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (total,c.from_user.id))
        await db.commit()
    if total:
        await c.answer(f"Получено {money(total)}")
    else:
        await c.answer("Пока нет дохода. Доход начисляется раз в час.", show_alert=True)
    await cb_business(c)

@dp.callback_query(F.data == "bank")
async def cb_bank(c: CallbackQuery):
    u = await get_user(c.from_user.id)
    kb = InlineKeyboardBuilder()
    kb.button(text="Внести 500 G", callback_data="deposit:500")
    kb.button(text="Внести 1 000 G", callback_data="deposit:1000")
    kb.button(text="Внести 5 000 G", callback_data="deposit:5000")
    kb.button(text="Снять 500 G", callback_data="withdraw:500")
    kb.button(text="Снять 1 000 G", callback_data="withdraw:1000")
    kb.button(text="⬅️ Меню", callback_data="home")
    kb.adjust(2,2,1)
    await c.message.edit_text(f"🏦 <b>Банк GURO</b>\nНаличные: {money(u['balance'])}\nНа счету: {money(u['bank'])}\n\nПока доступны операции фиксированными суммами.", reply_markup=kb.as_markup())
    await c.answer()

@dp.callback_query(F.data.startswith(("deposit:","withdraw:")))
async def cb_bank_op(c: CallbackQuery):
    op, raw = c.data.split(":")
    amount = int(raw)
    u = await get_user(c.from_user.id)
    if op == "deposit":
        if u["balance"] < amount: await c.answer("Недостаточно денег на руках", show_alert=True); return
        await change(c.from_user.id,"balance",-amount); await change(c.from_user.id,"bank",amount)
    else:
        if u["bank"] < amount: await c.answer("Недостаточно средств в банке", show_alert=True); return
        await change(c.from_user.id,"bank",-amount); await change(c.from_user.id,"balance",amount)
    await c.answer("Операция выполнена")
    await cb_bank(c)

@dp.callback_query(F.data == "inventory")
async def cb_inventory(c: CallbackQuery):
    items = await get_inv(c.from_user.id)
    lines = ["🎒 <b>Инвентарь</b>"]
    if items:
        lines += [f"• {name}: ×{amount}" for name,amount in items]
    else: lines.append("Пока пусто. Попробуй сходить в шахту.")
    kb = InlineKeyboardBuilder(); kb.button(text="⬅️ Меню",callback_data="home")
    await c.message.edit_text("\n".join(lines),reply_markup=kb.as_markup()); await c.answer()

@dp.callback_query(F.data == "sell")
async def cb_sell(c: CallbackQuery):
    items = await get_inv(c.from_user.id)
    total = 0
    async with aiosqlite.connect(DB_PATH) as db:
        for name, amount in items:
            if name in ORE_PRICE:
                total += amount*ORE_PRICE[name]
                await db.execute("UPDATE inventory SET amount=0 WHERE user_id=? AND item=?", (c.from_user.id,name))
        await db.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (total,c.from_user.id))
        await db.commit()
    await c.message.edit_text(f"📦 Продажа завершена.\nПолучено: <b>{money(total)}</b>",reply_markup=main_kb())
    await c.answer()

@dp.callback_query(F.data == "daily")
async def cb_daily(c: CallbackQuery):
    today = date.today().isoformat()
    u = await get_user(c.from_user.id)
    if u["last_daily"] == today:
        await c.answer("Ежедневный бонус уже получен сегодня.",show_alert=True); return
    reward = 500 + u["level"]*50
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET balance=balance+?,last_daily=? WHERE user_id=?", (reward,today,c.from_user.id))
        await db.commit()
    await c.message.edit_text(f"🎁 Ежедневный бонус получен!\n+<b>{money(reward)}</b>",reply_markup=main_kb())
    await c.answer("Заглядывай завтра!")

@dp.callback_query(F.data == "top")
async def cb_top(c: CallbackQuery):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT first_name,level,balance FROM users ORDER BY balance DESC LIMIT 10")
        rows = await cur.fetchall()
    lines = ["🏆 <b>Топ-10 игроков по наличным</b>"]
    for i,(name,level,balance) in enumerate(rows,1):
        lines.append(f"{i}. {name or 'Игрок'} · ур. {level} · {money(balance)}")
    kb=InlineKeyboardBuilder();kb.button(text="⬅️ Меню",callback_data="home")
    await c.message.edit_text("\n".join(lines),reply_markup=kb.as_markup());await c.answer()

@dp.callback_query(F.data == "world")
async def cb_world(c: CallbackQuery):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT COUNT(*),COALESCE(SUM(balance+bank),0) FROM users")
        count,total = await cur.fetchone()
        cur = await db.execute("SELECT COUNT(*) FROM businesses")
        businesses = (await cur.fetchone())[0]
    kb=InlineKeyboardBuilder();kb.button(text="⬅️ Меню",callback_data="home")
    await c.message.edit_text(f"📊 <b>Статистика мира</b>\nИгроков: {count}\nПредприятий: {businesses}\nДенег в экономике: {money(total)}",reply_markup=kb.as_markup())
    await c.answer()

@dp.callback_query(F.data == "help")
async def cb_help(c: CallbackQuery):
    text = ("❓ <b>Помощь GURO BUSINESS</b>\n"
            "/start — начать игру\n/menu — главное меню\n/me — профиль\n/myid — твой ID\n\n"
            "⛏ Шахта: добывай ресурсы раз в 45 секунд.\n"
            "📦 Продажа: продаёт всю добытую руду.\n"
            "🏪 Бизнес: покупай предприятия; доход копится каждый час, максимум 24 часа между сборами.\n"
            "🏦 Банк: переводи деньги между наличными и счётом.\n"
            "🎁 Ежедневный бонус: забирай награду раз в день.")
    kb=InlineKeyboardBuilder();kb.button(text="⬅️ Меню",callback_data="home")
    await c.message.edit_text(text,reply_markup=kb.as_markup());await c.answer()

@dp.callback_query(F.data == "home")
async def cb_home(c: CallbackQuery):
    await c.message.edit_text("🌐 <b>Главное меню GURO BUSINESS</b>",reply_markup=main_kb())
    await c.answer()

@dp.message(Command("top"))
async def cmd_top(m: Message):
    await ensure_user(m.from_user)
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT first_name,level,balance FROM users ORDER BY balance DESC LIMIT 10")
        rows = await cur.fetchall()
    lines=["🏆 <b>Топ-10 игроков</b>"]
    for i,(name,level,balance) in enumerate(rows,1):
        lines.append(f"{i}. {name or 'Игрок'} · ур. {level} · {money(balance)}")
    await m.answer("\\n".join(lines))

@dp.message(Command("mine"))
async def cmd_mine(m: Message):
    await ensure_user(m.from_user)
    u=await get_user(m.from_user.id); now=int(time.time())
    wait=COOLDOWN-(now-u["last_mine"])
    if wait>0: await m.answer(f"⏳ Подожди ещё {wait} сек."); return
    r=random.random();acc=0;item,qty="Уголь",1
    for name,chance,low,high in MINING:
        acc+=chance
        if r<=acc: item,qty=name,random.randint(low,high);break
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET last_mine=? WHERE user_id=?",(now,m.from_user.id));await db.commit()
    await inv(m.from_user.id,item,qty);await change(m.from_user.id,"xp",20)
    await m.answer(f"⛏ Добыто: {item} ×{qty}. +20 XP")

@dp.message(Command("daily"))
async def cmd_daily(m: Message):
    await ensure_user(m.from_user)
    today=date.today().isoformat();u=await get_user(m.from_user.id)
    if u["last_daily"]==today: await m.answer("Бонус уже получен сегодня.");return
    reward=500+u["level"]*50
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET balance=balance+?,last_daily=? WHERE user_id=?",(reward,today,m.from_user.id));await db.commit()
    await m.answer(f"🎁 Получено {money(reward)}")

@dp.message(Command("admin"))
async def admin_panel(m: Message):
    if m.from_user.id not in ADMIN_IDS:
        await m.answer("⛔ Эта команда доступна только администратору."); return
    await m.answer("🛠 <b>Панель администратора</b>\\n"
                   "/grant ID СУММА — выдать валюту\\n"
                   "/vip ID — выдать VIP\\n"
                   "/ore ID РЕСУРС КОЛИЧЕСТВО — выдать руду\\n"
                   "/world — статистика мира")

@dp.message(Command("grant"))
async def admin_grant(m: Message):
    if m.from_user.id not in ADMIN_IDS: return
    p=(m.text or "").split()
    if len(p)!=3 or not p[1].isdigit() or not p[2].lstrip("-").isdigit():
        await m.answer("Формат: /grant ID СУММА");return
    target,amount=int(p[1]),int(p[2])
    if not await get_user(target): await m.answer("Игрок не найден.");return
    await change(target,"balance",amount)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT INTO audit(admin_id,target_id,action,amount,created_at) VALUES(?,?,?,?,?)",
                         (m.from_user.id,target,"grant",amount,datetime.now().isoformat()));await db.commit()
    await m.answer(f"Готово: баланс игрока {target} изменён на {money(amount)}.")

@dp.message(Command("vip"))
async def admin_vip(m: Message):
    if m.from_user.id not in ADMIN_IDS: return
    p=(m.text or "").split()
    if len(p)!=2 or not p[1].isdigit(): await m.answer("Формат: /vip ID");return
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET vip=1 WHERE user_id=?",(int(p[1]),));await db.commit()
    await m.answer("VIP выдан, если игрок зарегистрирован.")

@dp.message(Command("ore"))
async def admin_ore(m: Message):
    if m.from_user.id not in ADMIN_IDS: return
    p=(m.text or "").split()
    if len(p)!=4 or not p[1].isdigit() or p[3].lstrip("-").isdigit() is False or p[2] not in ORE_PRICE:
        await m.answer("Формат: /ore ID Уголь|Железо|Золото|Алмаз КОЛИЧЕСТВО");return
    await inv(int(p[1]),p[2],int(p[3]))
    await m.answer("Ресурс выдан.")

async def health(request):
    return web.json_response({"status": "ok", "service": "GURO BUSINESS"})

async def start_health_server():
    # Render requires a web service to listen on the assigned PORT.
    port = int(os.getenv("PORT", "10000"))
    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host="0.0.0.0", port=port)
    await site.start()
    logging.info("Health server listening on 0.0.0.0:%s", port)
    return runner

async def main():
    await init_db()
    runner = await start_health_server()
    try:
        # Telegram updates are received through long polling; the HTTP server
        # keeps the Render Web Service port open for platform health checks.
        await dp.start_polling(bot)
    finally:
        await runner.cleanup()
        await bot.session.close()

if __name__ == "__main__":
    asyncio.run(main())
