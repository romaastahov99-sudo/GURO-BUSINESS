"""Недвижимость и энергосети."""
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from guro_bot_common import alert, fail, reply
from guro_errors import GameError
from guro_fmt import SEP, clip, esc, gshort, money, parse_amount
import guro_game_grid as grid
import guro_game_inventory as inventory
import guro_game_players as players
from guro_game_data import ESTATE_CITY, GRID_MAX_FEE, GRIDS

router = Router()


def _kb(rows, back=("⬅️ Меню", "home")):
    kb = InlineKeyboardBuilder()
    for text, data in rows:
        kb.button(text=text, callback_data=data)
    if back:
        kb.button(text=back[0], callback_data=back[1])
    kb.adjust(1)
    return kb.as_markup()


def _my_estate(conn, uid):
    return conn.execute("SELECT a.id, a.level, a.status, t.id AS type_id, t.name, t.income_per_hour AS income FROM assets a JOIN asset_types t ON t.id=a.type_id "
                        "WHERE a.owner_id=? AND t.category='estate' ORDER BY t.price DESC, a.id LIMIT 12", (uid,)).fetchall()


@router.message(Command("estate"))
@router.callback_query(F.data == "est")
async def estate_home(event, db):
    mine = await db.read(_my_estate, event.from_user.id)
    lines = ["🏠 <b>Недвижимость GURO</b>", "Квартиры, склады, офисы, виллы и частные острова приносят аренду (копится до 24 ч).",
             "Своя недвижимость в городе даёт бесплатный переезд туда.", SEP, f"Твоих объектов: {len(mine)}"]
    rows = [(f"🏠 {clip(a['name'], 28)} · ур.{a['level']}", f"asta:{a['id']}") for a in mine]
    rows += [("🛒 Купить недвижимость", "astsh:estate:0"), ("🏪 Рынок недвижимости", "astmk:estate:0"), ("📖 Реестр редких объектов", "astreg"), ("🔨 Мега-аукцион", "aucl:asset:end:0")]
    lines.append("Аукцион и продажа: /astaucnew, /astsell; передача: /sendasset.")
    await reply(event, "\n".join(lines), _kb(rows), image="estate")


async def _grid_screen(event, db, prefix=""):
    uid = event.from_user.id
    d = await db.read(grid.info, uid)
    g = d["grid"]
    lines = [f"🔌 <b>Энергосеть: {esc(d['city'])}</b>", f"Тариф через сеть: <b>{d['tariff']} G</b> за МВт·ч (NPC платит меньше)", f"Твоя энергия: {d['have']} МВт·ч", SEP]
    rows = []
    if g is None:
        lines.append("Сеть ещё не куплена. Купивший получает комиссию с чужих продаж и продаёт свою энергию без комиссии.")
        rows.append(("🛒 Купить сеть города", f"astt:{d['type_id']}"))
    else:
        lines += [f"Владелец: {esc(clip(g['owner_name'] or g['owner_id'], 18))} · ур. {g['level']}", f"Комиссия: {d['fee']}%",
                  f"Свободно за 24 ч: <b>{d['left']}</b> из {d['capacity']} МВт·ч"]
        sellable = min(d["have"], d["left"])
        if g["status"] == "owned" and sellable > 0:
            for q in (1_000, 10_000, 100_000):
                if q < sellable:
                    rows.append((f"⚡ Продать {q} · ~{gshort(q * d['tariff'])}", f"gsell:{q}"))
            rows.append((f"⚡ Продать всё ({sellable})", f"gsell:{sellable}"))
        if g["owner_id"] == uid:
            lines.append(f"Комиссий получено за 24 ч: {gshort(d['earned'])}")
            rows += [(f"Комиссия {p}%", f"gfee:{g['id']}:{p}") for p in (0, 5, 10, 15, GRID_MAX_FEE)]
            rows.append(("🏭 Карточка сети", f"asta:{g['id']}"))
    lines.append("Переезд в другой город меняет и сеть: /city. Продажа вручную: /gridsell КОЛ-ВО")
    rows.append(("🗺 Все сети", "gmap"))
    await reply(event, prefix + "\n".join(lines), _kb(rows, back=("⬅️ GURO ENERGY", "eng")), image="grid")


@router.message(Command("grid"))
@router.callback_query(F.data == "grid")
async def grid_home(event, db):
    await _grid_screen(event, db)


def _result(res) -> str:
    fee = f" · комиссия сети {money(res['fee'])}" if res["fee"] else ""
    return f"✅ Продано {res['qty']} МВт·ч: получено <b>{money(res['net'])}</b>{fee}\n\n"


@router.callback_query(F.data.startswith("gsell:"))
async def cb_sell(c: CallbackQuery, db):
    raw = c.data.split(":", 1)[1]
    try:
        res = await db.tx(grid.sell, c.from_user.id, int(raw) if raw.isdigit() else 0)
    except GameError as e:
        await alert(c, str(e))
        return
    await _grid_screen(c, db, _result(res))


@router.message(Command("gridsell"))
async def cmd_sell(m: Message, db):
    p = (m.text or "").split()[1:]
    qty = parse_amount(p[0]) if p else None
    if qty is None:
        await m.answer("Формат: /gridsell КОЛ-ВО (например /gridsell 5000)")
        return
    try:
        res = await db.tx(grid.sell, m.from_user.id, qty)
    except GameError as e:
        await m.answer(f"⚠️ {esc(e)}")
        return
    await m.answer(_result(res).strip())


@router.callback_query(F.data.startswith("gfee:"))
async def cb_fee(c: CallbackQuery, db):
    _, asset_id, pct = c.data.split(":")
    try:
        await db.tx(grid.set_fee, c.from_user.id, int(asset_id), int(pct))
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer(f"Комиссия: {pct}%")
    await _grid_screen(c, db)


@router.callback_query(F.data == "gmap")
async def cb_map(c: CallbackQuery, db):
    def work(conn):
        out = []
        for city, (_, tariff) in GRIDS.items():
            g = grid.grid_of(conn, city)
            out.append((city, tariff, (g["owner_name"] or g["owner_id"]) if g else None, grid.fee_of(conn, g) if g else None))
        return out
    lines = ["🗺 <b>Энергосети GURO</b>"]
    for city, tariff, owner, fee in await db.read(work):
        lines.append(f"<b>{esc(city)}</b>: {tariff} G/МВт·ч · " + (f"{esc(clip(owner, 14))}, комиссия {fee}%" if owner else "свободна"))
    await reply(c, "\n".join(lines), _kb([], back=("⬅️ Сеть", "grid")), image="grid")
