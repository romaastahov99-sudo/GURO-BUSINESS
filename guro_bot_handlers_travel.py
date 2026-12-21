import time

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

import guro_admin_service as service
from guro_bot_common import alert, fail, notify, reply
from guro_bot_keyboards import confirm_kb
from guro_errors import GameError
from guro_fmt import SEP, clip, esc, fmt_wait, gshort, money
import guro_game_cars as cars
import guro_game_contracts as contracts
import guro_game_travel as travel
from guro_game_data import CITIES, COST_PER_KM, CITY_PRICES, CONTRACT_COOLDOWN

router = Router()
RARITY = {"common": "⚪", "rare": "🔵", "epic": "🟣", "legendary": "🟡"}
EVENTS = {"none": "", "bonus": "🎁 Попутчик оплатил часть дороги", "toll": "🚧 Платная трасса: +20% к стоимости", "delay": "🚦 Затор: поездка дольше на 25%"}


def _kb(rows, back=("⬅️ Города", "cities"), width=1):
    kb = InlineKeyboardBuilder()
    for text, data in rows:
        kb.button(text=text, callback_data=data)
    if back:
        kb.button(text=back[0], callback_data=back[1])
    kb.adjust(width)
    return kb.as_markup()


async def _tick(db, bot):
    notes = await db.tx(travel.settle_due)
    if notes:
        await notify(bot, notes)


async def _user(db, uid):
    return await db.read(lambda c, u: (c.execute("SELECT * FROM users WHERE user_id=?", (u,)).fetchone(), travel.active_trip(c, u)), uid)


# ---------- поездки ----------
@router.message(Command("travel"))
@router.callback_query(F.data == "trv")
async def travel_home(event, db):
    await _tick(db, event.bot)
    user, trip = await _user(db, event.from_user.id)
    now = int(time.time())
    lines = [f"🚗 <b>Поездки между городами</b>", f"Ты сейчас: <b>{esc(user['city'])}</b> · регион {esc(CITIES[user['city']]['region'])}"]
    rows = []
    if trip:
        left = trip["arrives_at"] - now
        lines += [SEP, f"В пути: {esc(trip['from_city'])} → <b>{esc(trip['to_city'])}</b> · {trip['distance']} км",
                  f"Прибытие через <b>{fmt_wait(left)}</b>", EVENTS.get(trip["event"], "")]
        rows.append(("🔄 Обновить", "trv"))
    else:
        lines.append("Выбери город назначения. Нужен свободный автомобиль: чем быстрее машина, тем короче дорога, чем дороже класс — тем дороже топливо.")
        for name in CITIES:
            if name != user["city"]:
                rows.append((f"{name} · {travel.distance(user['city'], name)} км", f"trvd:{name}"))
    rows.append(("🧾 История поездок", "trvh"))
    await reply(event, "\n".join(x for x in lines if x), _kb(rows), image="travel")


@router.callback_query(F.data.startswith("trvd:"))
async def cb_dest(c: CallbackQuery, db):
    dest = c.data.split(":", 1)[1]
    if dest not in CITIES:
        await alert(c, "Неизвестный город")
        return
    user, trip = await _user(db, c.from_user.id)
    free = await db.read(travel.free_cars, c.from_user.id)
    if trip:
        await alert(c, "Ты уже в пути")
        return
    rows = []
    for car in free:
        q = travel.quote(car, user["city"], dest)
        rows.append((f"{car['name']} #{car['id']} · {fmt_wait(q['seconds'])} · {gshort(q['cost'])}", f"trvc:{dest}:{car['id']}"))
    text = (f"🚗 <b>{esc(user['city'])} → {esc(dest)}</b> · {travel.distance(user['city'], dest)} км\n" + ("Выбери автомобиль:" if rows else
            "У тебя нет свободного автомобиля. Купи его в /cars (салон или рынок) — автомобили на рынке, аукционе и в пути заняты."))
    await reply(c, text, _kb(rows, back=("⬅️ Поездки", "trv")), image="travel")


@router.callback_query(F.data.startswith("trvc:"))
async def cb_confirm(c: CallbackQuery, db):
    _, dest, car_id = c.data.split(":")
    user, trip = await _user(db, c.from_user.id)
    car = await db.read(cars.get, int(car_id))
    if car is None or dest not in CITIES:
        await alert(c, "Не найдено")
        return
    q = travel.quote(car, user["city"], dest)
    await reply(c, f"🚗 <b>Подтверди поездку</b>\n{esc(user['city'])} → <b>{esc(dest)}</b> · {q['distance']} км\nАвтомобиль: {esc(car['model_name'])} #{car['id']} (⚡ {car['speed']})\n"
                   f"В пути: <b>{fmt_wait(q['seconds'])}</b> · топливо: <b>{money(q['cost'])}</b> ({COST_PER_KM.get(car['class'], 5)} G/км)\n"
                   "В дороге возможны события: платная трасса, затор, попутчик. Автомобиль на время поездки занят.",
                confirm_kb(f"trvok:{dest}:{car_id}", f"trvd:{dest}", "✅ Поехали"), image="travel")


@router.callback_query(F.data.startswith("trvok:"))
async def cb_start(c: CallbackQuery, db):
    _, dest, car_id = c.data.split(":")
    try:
        await db.tx(travel.start, c.from_user.id, int(car_id), dest)
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer("Поездка началась!")
    await travel_home(c, db)


@router.callback_query(F.data == "trvh")
async def cb_history(c: CallbackQuery, db):
    rows = await db.read(travel.history, c.from_user.id, 6)
    lines = ["🧾 <b>История поездок</b>"] + [
        f"{time.strftime('%d.%m %H:%M', time.localtime(t['started_at']))} · {esc(t['from_city'])} → {esc(t['to_city'])} · {t['distance']} км · {esc(t['car_name'])} · "
        f"{'✅' if t['status'] == 'arrived' else '🚗'} {gshort(t['cost'])}" + (f" · {EVENTS[t['event']]}" if t["event"] != "none" else "") for t in rows] or ["Поездок пока не было."]
    await reply(c, "\n".join(lines), _kb([], back=("⬅️ Поездки", "trv")), image="travel")


# ---------- контракты города ----------
@router.message(Command("contracts"))
@router.callback_query(F.data == "ctr")
async def contracts_home(event, db):
    user, _ = await _user(db, event.from_user.id)
    items = await db.read(contracts.for_city, event.from_user.id, user["city"])
    lines = [f"📜 <b>Контракты города «{esc(user['city'])}»</b>", "Сдать товар можно только здесь. Повтор одного контракта — раз в сутки.", SEP]
    rows = []
    for c in items:
        state = f"⏳ через {fmt_wait(c['wait'])}" if c["wait"] else (f"✅ есть {c['have']}/{c['qty']}" if c["have"] >= c["qty"] else f"есть {c['have']}/{c['qty']}")
        lines.append(f"{RARITY.get(c['rarity'], '')} <b>{esc(c['title'])}</b>: {c['qty']} × {esc(c['item_name'])} → {gshort(c['reward'])} · {state}")
        rows.append((f"{RARITY.get(c['rarity'], '')} {clip(c['title'], 22)} · {gshort(c['reward'])}", f"ctrd:{c['id']}"))
    if not items:
        lines.append("В этом городе пока нет контрактов.")
    await reply(event, "\n".join(lines), _kb(rows), image="contracts")


@router.callback_query(F.data.startswith("ctrd:"))
async def cb_ctr_confirm(c: CallbackQuery, db):
    cid = int(c.data.split(":", 1)[1])
    ct = await db.read(contracts.get, cid)
    if ct is None:
        await alert(c, "Контракт не найден")
        return
    await reply(c, f"📜 <b>{esc(ct['title'])}</b>\nСдать {ct['qty']} × {esc(ct['item_name'])}\nНаграда: <b>{money(ct['reward'])}</b>", confirm_kb(f"ctrok:{cid}", "ctr", "✅ Сдать"), image="contracts")


@router.callback_query(F.data.startswith("ctrok:"))
async def cb_ctr_do(c: CallbackQuery, db):
    try:
        res = await db.tx(contracts.deliver, c.from_user.id, int(c.data.split(":", 1)[1]))
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer(f"Награда {gshort(res['reward'])}!")
    await contracts_home(c, db)


@router.message(Command("cdeliver"))
async def cmd_deliver(m: Message, db):
    p = (m.text or "").split()[1:]
    if not p or not p[0].isdigit():
        await m.answer("Формат: /cdeliver НОМЕР_КОНТРАКТА (список: /contracts)")
        return
    try:
        res = await db.tx(contracts.deliver, m.from_user.id, int(p[0]))
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await m.answer(f"✅ {esc(res['title'])}: сдано {res['qty']} × {esc(res['item'])}, награда {money(res['reward'])}.")


# ---------- карта и цены ----------
@router.callback_query(F.data == "cmap")
async def cb_map(c: CallbackQuery, db):
    user, _ = await _user(db, c.from_user.id)
    lines = ["🗺 <b>Карта GURO</b>", "Цены NPC на руду и товары зависят от города (Москва — базовые 100%)."]
    for name, spec in CITIES.items():
        pr = CITY_PRICES.get(name, {})
        lines.append(f"{'📍' if name == user['city'] else '•'} <b>{esc(name)}</b> · {esc(spec['region'])} — руда {pr.get('ore', 100)}% · товары {pr.get('product', 100)}%")
    lines.append("Везти товар в выгодный город можно на автомобиле: /travel.")
    await reply(c, "\n".join(lines), _kb([("🚗 Поездка", "trv")]), image="cities")


# ---------- админ ----------
@router.message(Command("ccnew"))
async def cmd_ccnew(m: Message, db):
    parts = [x.strip() for x in (m.text or "").partition(" ")[2].split("|")]
    nums = [int(parts[i]) if len(parts) > i and parts[i].isdigit() else None for i in (4, 5)]
    if len(parts) < 7 or None in nums:
        await m.answer("Формат: /ccnew код|Город|Название|предмет|кол-во|награда|редкость(common/rare/epic/legendary)")
        return
    try:
        cid = await db.tx(service.contract_create, m.from_user.id, parts[0], parts[1], parts[2], parts[3], nums[0], nums[1], parts[6])
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await m.answer(f"Контракт #{cid} создан.")


@router.message(Command("ccoff", "ccon"))
async def cmd_ccoff(m: Message, db):
    p = (m.text or "").split()[1:]
    if not p or not p[0].isdigit():
        await m.answer("Формат: /ccoff НОМЕР или /ccon НОМЕР")
        return
    try:
        await db.tx(lambda c, a, i, v: service.contract_toggle(c, a, i, v) or True, m.from_user.id, int(p[0]), not (m.text or "").startswith("/ccoff"))
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await m.answer("Готово.")


@router.message(Command("tripend"))
async def cmd_tripend(m: Message, db):
    p = (m.text or "").split()[1:]
    if not p or not p[0].isdigit():
        await m.answer("Формат: /tripend НОМЕР_ПОЕЗДКИ [причина] — завершить застрявшую поездку")
        return
    notes = []
    try:
        await db.tx(lambda c, a, i, r, n: service.trip_force(c, a, i, r, n), m.from_user.id, int(p[0]), " ".join(p[1:]) or "—", notes)
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await notify(m.bot, notes)
    await m.answer("Поездка завершена, автомобиль освобождён.")
