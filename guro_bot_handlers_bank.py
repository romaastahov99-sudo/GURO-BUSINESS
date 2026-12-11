import time

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder

from guro_bot_common import alert, render, reply
from guro_bot_keyboards import confirm_kb
from guro_errors import GameError
from guro_fmt import SEP, esc, fmt_wait, gshort, money
import guro_game_bank as bank
import guro_game_deposits as deposits
import guro_game_loans as loans
from guro_game_data import BANK_DEPOSIT_STEPS, BANK_WITHDRAW_STEPS, DEPOSIT_KINDS, DEPOSIT_STEPS, EARLY_CLOSE_FEE_PCT, LOAN_DAYS, LOAN_LATE_FEE_PCT, LOAN_MIN_LEVEL, LOAN_RATE_PCT, LOAN_STEPS, MAX_OPEN_DEPOSITS

router = Router()


# ---------- клавиатуры ----------
def _bank_kb():
    kb = InlineKeyboardBuilder()
    for amount in BANK_DEPOSIT_STEPS:
        kb.button(text=f"Внести {money(amount)}", callback_data=f"deposit:{amount}")
    for amount in BANK_WITHDRAW_STEPS:
        kb.button(text=f"Снять {money(amount)}", callback_data=f"withdraw:{amount}")
    kb.button(text="⬇️ Внести всё", callback_data="depositall")
    kb.button(text="⬆️ Снять всё", callback_data="withdrawall")
    kb.button(text="💼 Вклады", callback_data="deposits")
    kb.button(text="💳 Кредит", callback_data="loan")
    kb.button(text="📜 История", callback_data="bankhist")
    kb.button(text="⬅️ Меню", callback_data="home")
    kb.adjust(3, 2, 2, 2, 2)
    return kb.as_markup()


def _sub_kb(extra=None):
    kb = InlineKeyboardBuilder()
    for text, data in extra or []:
        kb.button(text=text, callback_data=data)
    kb.button(text="🏦 В банк", callback_data="bank")
    kb.button(text="⬅️ Меню", callback_data="home")
    kb.adjust(1)
    return kb.as_markup()


# ---------- экраны ----------
async def _settled(db, uid):
    """Начисления делаем при каждом открытии банка; возвращаем уведомления."""
    return await db.tx(bank.settle_all, uid)


def _main_text(o, notes):
    u, st = o["user"], o["stats"]
    expected = sum(d["interest"] for d in o["deposits"])
    lines = []
    if notes:
        lines += ["<b>🔔 Новости банка</b>"] + [esc(n) for n in notes] + [SEP]
    lines += [
        "🏦 <b>Международный банк GURO</b>",
        f"👛 Наличные: <b>{gshort(u['balance'])}</b>",
        f"💳 Счёт: <b>{gshort(u['bank'])}</b>",
        f"💼 Вклады: <b>{gshort(o['locked'])}</b> ({len(o['deposits'])}/{MAX_OPEN_DEPOSITS})  ·  ожидается +{gshort(expected)}",
    ]
    if o["loan"]:
        lines.append(f"💳 Долг по кредиту: <b>{gshort(loans.amount_due(o['loan']))}</b>")
    lines += [
        f"💎 Всего: <b>{gshort(u['balance'] + u['bank'] + o['locked'])}</b>",
        SEP,
        f"📊 Процентов получено: {gshort(st.get('interest_earned', 0))} · комиссий: {gshort(st.get('bank_fees_paid', 0))}",
    ]
    return "\n".join(lines)


@router.message(Command("bank"))
@router.callback_query(F.data == "bank")
async def bank_screen(event, db):
    notes = await _settled(db, event.from_user.id)
    o = await db.read(bank.overview, event.from_user.id)
    await reply(event, _main_text(o, notes), _bank_kb(), image="bank")


@router.callback_query(F.data.startswith(("deposit:", "withdraw:")))
async def cb_bank_op(c: CallbackQuery, db):
    op, _, raw = c.data.partition(":")
    amount = int(raw) if raw.isdigit() else 0
    allowed = BANK_DEPOSIT_STEPS if op == "deposit" else BANK_WITHDRAW_STEPS
    if amount not in allowed:
        await alert(c, "Некорректная сумма")
        return
    try:
        await db.tx(bank.deposit if op == "deposit" else bank.withdraw, c.from_user.id, amount)
    except GameError as e:
        await alert(c, str(e))
        return
    o = await db.read(bank.overview, c.from_user.id)
    await render(c, _main_text(o, []), _bank_kb(), image="bank")
    await c.answer("Операция выполнена")


@router.callback_query(F.data == "depositall")
@router.callback_query(F.data == "withdrawall")
async def cb_bank_all(c: CallbackQuery, db):
    try:
        amount = await db.tx(bank.deposit_all if c.data == "depositall" else bank.withdraw_all, c.from_user.id)
    except GameError as e:
        await alert(c, str(e))
        return
    o = await db.read(bank.overview, c.from_user.id)
    await render(c, _main_text(o, []), _bank_kb(), image="bank")
    await c.answer(f"Готово: {gshort(amount)}")


# ---------- вклады ----------
def _deposits_text(o):
    now = int(time.time())
    lines = ["💼 <b>Срочные вклады</b>", f"💳 На счёте: <b>{gshort(o['user']['bank'])}</b>", SEP]
    for key, spec in DEPOSIT_KINDS.items():
        lines.append(f"• <b>{esc(spec['name'])}</b>: {spec['hours'] // 24} дн., +{spec['rate_pct']}% "
                     f"(от {gshort(spec['min'])})")
    lines += [SEP, "<b>Твои вклады</b>"]
    if o["deposits"]:
        for d in o["deposits"]:
            name = DEPOSIT_KINDS.get(d["kind"], {}).get("name", d["kind"])
            lines.append(f"#{d['id']} {esc(name)}: {gshort(d['principal'])} → "
                         f"{gshort(d['principal'] + d['interest'])} · {fmt_wait(d['matures_at'] - now)}")
    else:
        lines.append("Пока нет.")
    lines += [SEP, f"Деньги и проценты придут на счёт по окончании срока. Досрочно: проценты сгорают, комиссия {EARLY_CLOSE_FEE_PCT}%."]
    return "\n".join(lines)


def _deposits_kb(o):
    kb = InlineKeyboardBuilder()
    for key, spec in DEPOSIT_KINDS.items():
        kb.button(text=f"Открыть: {spec['name']} +{spec['rate_pct']}%", callback_data=f"dep:{key}")
    for d in o["deposits"]:
        kb.button(text=f"Закрыть досрочно #{d['id']}", callback_data=f"depclose:{d['id']}")
    kb.button(text="🏦 В банк", callback_data="bank")
    kb.adjust(1)
    return kb.as_markup()


async def _show_deposits(event, db):
    await _settled(db, event.from_user.id)
    o = await db.read(bank.overview, event.from_user.id)
    await reply(event, _deposits_text(o), _deposits_kb(o), image="deposits")


@router.callback_query(F.data == "deposits")
async def cb_deposits(c: CallbackQuery, db):
    await _show_deposits(c, db)


@router.callback_query(F.data.startswith("dep:"))
async def cb_dep_pick(c: CallbackQuery, db):
    key = c.data.split(":", 1)[1]
    spec = DEPOSIT_KINDS.get(key)
    if spec is None:
        await alert(c, "Неизвестный вид вклада")
        return
    o = await db.read(bank.overview, c.from_user.id)
    options = [a for a in DEPOSIT_STEPS if spec["min"] <= a <= o["user"]["bank"]]
    kb = InlineKeyboardBuilder()
    for a in options:
        kb.button(text=money(a), callback_data=f"depok:{key}:{a}")
    kb.button(text="↩️ Назад", callback_data="deposits")
    kb.adjust(2)
    if options:
        text = (f"💼 <b>{esc(spec['name'])}</b>: {spec['hours'] // 24} дн., +{spec['rate_pct']}%\n"
                f"На счёте: {money(o['user']['bank'])}\nВыбери сумму:")
    else:
        text = (f"💼 <b>{esc(spec['name'])}</b>\nНужно минимум {money(spec['min'])} на банковском счёте "
                f"(сейчас {money(o['user']['bank'])}). Внеси деньги на счёт в разделе «Банк».")
    await render(c, text, kb.as_markup(), image="deposits")
    await c.answer()


@router.callback_query(F.data.startswith("depok:"))
async def cb_dep_open(c: CallbackQuery, db):
    _, key, raw = c.data.split(":", 2)
    amount = int(raw) if raw.isdigit() else 0
    if amount not in DEPOSIT_STEPS:
        await alert(c, "Некорректная сумма")
        return
    try:
        await db.tx(deposits.open_deposit, c.from_user.id, key, amount)
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer("Вклад открыт!")
    await _show_deposits(c, db)


@router.callback_query(F.data.startswith("depclose:"))
async def cb_dep_close_confirm(c: CallbackQuery):
    dep_id = c.data.split(":", 1)[1]
    await render(
        c,
        f"⚠️ <b>Досрочное закрытие вклада #{esc(dep_id)}</b>\nПроценты сгорят, комиссия {EARLY_CLOSE_FEE_PCT}% от суммы.",
        confirm_kb(f"depcloseok:{dep_id}", "deposits", "✅ Закрыть"),
        image="deposits",
    )
    await c.answer()


@router.callback_query(F.data.startswith("depcloseok:"))
async def cb_dep_close(c: CallbackQuery, db):
    raw = c.data.split(":", 1)[1]
    if not raw.isdigit():
        await alert(c, "Некорректный вклад")
        return
    try:
        payout = await db.tx(deposits.close_early, c.from_user.id, int(raw))
    except GameError as e:
        await alert(c, str(e))
        await _show_deposits(c, db)
        return
    await c.answer(f"Возвращено {money(payout)}")
    await _show_deposits(c, db)


# ---------- кредит ----------
def _loan_text(o):
    u, loan = o["user"], o["loan"]
    lines = ["💳 <b>Кредит</b>"]
    if loan:
        now = int(time.time())
        left = loan["due_at"] - now
        lines += [
            f"Взято: {money(loan['principal'])} · проценты {money(loan['interest'])}",
            f"К оплате: <b>{money(loans.amount_due(loan))}</b>",
            ("Срок: " + (f"{fmt_wait(left)}" if left > 0 else "просрочен")),
            "Погашать нужно наличными. При просрочке деньги спишутся автоматически.",
        ]
    elif u["level"] < LOAN_MIN_LEVEL:
        lines.append(f"Кредиты доступны с уровня {LOAN_MIN_LEVEL}. Твой уровень: {u['level']}.")
    else:
        lines += [
            f"Твой лимит: <b>{money(o['loan_limit'])}</b>",
            f"Ставка: {LOAN_RATE_PCT}% на {LOAN_DAYS} дн. Штраф за просрочку: {LOAN_LATE_FEE_PCT}% от суммы.",
            "Одновременно можно иметь один кредит.",
        ]
    lines += ["", "<b>Кредитная история:</b>"]
    if o["loan_history"]:
        names = {"repaid": "погашен", "active": "активен", "overdue": "просрочен"}
        for ln in o["loan_history"]:
            lines.append(f"• {fmt_date_ts(ln['taken_at'])}: {money(ln['principal'])} — {names.get(ln['status'], ln['status'])}")
    else:
        lines.append("Пока пусто.")
    return "\n".join(lines)


def fmt_date_ts(ts) -> str:
    return time.strftime("%d.%m.%Y", time.gmtime(ts))


def _loan_kb(o):
    kb = InlineKeyboardBuilder()
    if o["loan"]:
        kb.button(text="✅ Погасить кредит", callback_data="loanrepay")
    elif o["loan_limit"]:
        for a in LOAN_STEPS:
            if a <= o["loan_limit"]:
                kb.button(text=f"Взять {money(a)}", callback_data=f"loantake:{a}")
    kb.button(text="🏦 В банк", callback_data="bank")
    kb.adjust(1)
    return kb.as_markup()


async def _show_loan(event, db):
    notes = await _settled(db, event.from_user.id)
    o = await db.read(bank.overview, event.from_user.id)
    text = _loan_text(o)
    if notes:
        text = "\n".join(esc(n) for n in notes) + "\n\n" + text
    await reply(event, text, _loan_kb(o), image="loan")


@router.callback_query(F.data == "loan")
async def cb_loan(c: CallbackQuery, db):
    await _show_loan(c, db)


@router.callback_query(F.data.startswith("loantake:"))
async def cb_loan_confirm(c: CallbackQuery):
    raw = c.data.split(":", 1)[1]
    amount = int(raw) if raw.isdigit() else 0
    if amount not in LOAN_STEPS:
        await alert(c, "Недопустимая сумма")
        return
    interest = max(1, amount * LOAN_RATE_PCT // 100)
    await render(
        c,
        f"💳 <b>Подтверди кредит</b>\nСумма: {money(amount)}\nК возврату: {money(amount + interest)} "
        f"через {LOAN_DAYS} дн.\nШтраф за просрочку: {LOAN_LATE_FEE_PCT}%.",
        confirm_kb(f"loanok:{amount}", "loan", "✅ Взять"),
        image="loan",
    )
    await c.answer()


@router.callback_query(F.data.startswith("loanok:"))
async def cb_loan_take(c: CallbackQuery, db):
    raw = c.data.split(":", 1)[1]
    amount = int(raw) if raw.isdigit() else 0
    try:
        await db.tx(loans.take, c.from_user.id, amount)
    except GameError as e:
        await alert(c, str(e))
        await _show_loan(c, db)
        return
    await c.answer(f"Кредит {money(amount)} зачислен на руки")
    await _show_loan(c, db)


@router.callback_query(F.data == "loanrepay")
async def cb_loan_repay(c: CallbackQuery, db):
    try:
        paid = await db.tx(loans.repay, c.from_user.id)
    except GameError as e:
        await alert(c, str(e))
        return
    await c.answer(f"Кредит погашен: {money(paid)}")
    await _show_loan(c, db)


# ---------- выписка ----------
@router.callback_query(F.data == "bankhist")
async def cb_hist(c: CallbackQuery, db):
    rows = await db.read(bank.statement, c.from_user.id, 10)
    lines = ["📜 <b>Последние операции</b>"]
    titles = {"bank_deposit": "Пополнение счёта", "bank_withdraw": "Снятие со счёта", "term_open": "Открыт вклад",
              "term_payout": "Вклад завершён", "term_early": "Досрочное закрытие", "loan_take": "Кредит получен",
              "loan_repay": "Кредит погашен", "loan_autopay": "Автосписание по кредиту"}
    for r in rows:
        title = titles.get(r["reason"].split(":", 1)[0], r["reason"].split(":", 1)[0])
        sign = "+" if r["delta"] > 0 else ""
        lines.append(f"{time.strftime('%d.%m %H:%M', time.gmtime(r['created_at']))} · {esc(title)}: {sign}{money(r['delta'])}")
    if not rows:
        lines.append("Пока операций нет.")
    await render(c, "\n".join(lines), _sub_kb(), image="bank")
    await c.answer()
