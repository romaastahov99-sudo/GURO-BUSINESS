"""Дымовой прогон обработчиков на заглушках aiogram (если aiogram не установлен) и реальной БД.
Проверяет: нет исключений, экранирование HTML, у каждой кнопки есть обработчик, сценарии игры.
Запуск: python -m unittest discover -s tests -v"""
import asyncio
import importlib
import inspect
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import aiogram_stubs  # noqa: E402

STUBBED = aiogram_stubs.install()


def _m(path):
    for name in ("guro." + path, "guro_" + path.replace(".", "_")):
        try:
            return importlib.import_module(name)
        except ImportError:
            continue
    raise ImportError(path)


from aiogram import types as T  # noqa: E402

Database = _m("db.connection").Database
migrate = _m("db.migrations").migrate
players = _m("game.players")
HANDLER_NAMES = ["admin", "museum", "estate", "progress", "premium", "corps", "travel", "reputation", "energy", "assets", "events", "cars", "auction", "transfers", "start", "profile", "mine", "business", "cities", "bank", "inventory", "daily", "stats"]
ROUTERS = [_m("bot.handlers." + n).router for n in HANDLER_NAMES]
BAD_NAME = "<b>Хакер</b> & Ко"


class FakeUser:
    def __init__(self, uid, first_name=BAD_NAME):
        self.id, self.first_name, self.username, self.is_bot = uid, first_name, "u", False


class Settings:
    admin_ids = frozenset({1})
    backup_dir = ""
    backup_send_hours = 24


perms = _m("admin.perms")


def call(fn, event, **extra):
    names = inspect.signature(fn).parameters
    kwargs = {k: v for k, v in extra.items() if k in names}
    return asyncio.run(fn(event, **kwargs))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        path = os.path.join(self.tmp.name, "h.db")
        migrate(path, os.path.join(self.tmp.name, "bk"))
        self.db = Database(path)
        self.db.open()
        perms.configure({1})
        Settings.backup_dir = os.path.join(self.tmp.name, "bk")
        self.user = FakeUser(1)
        self.db.tx_sync(players.ensure_user, 1, "u", BAD_NAME)
        self.db.tx_sync(_m("game.catalog").seed)
        self.db.tx_sync(_m("game.cars").seed)
        self.db.tx_sync(_m("game.assets").seed)
        self.db.tx_sync(_m("game.contracts").seed)
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=200000 WHERE user_id=1"))

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def handler(self, kind, key):
        for r in ROUTERS:
            for k, filters, fn in r.handlers:
                if k != kind:
                    continue
                for f in filters:
                    if kind == "message" and f[0] == "cmd" and key in f[1]:
                        return fn
                    if kind == "callback" and f[0] == "eq" and f[2] == key:
                        return fn
                    if kind == "callback" and f[0] == "sw":
                        prefixes = f[2][0] if isinstance(f[2][0], tuple) else f[2]
                        if key.startswith(tuple(prefixes)):
                            return fn
        raise AssertionError(f"нет обработчика {kind}:{key}")

    def msg(self, command, args=None):
        m = T.Message("/" + command + (" " + args if args else ""), self.user)
        fn = self.handler("message", command)
        cmd = type("C", (), {"args": args})()
        call(fn, m, db=self.db, settings=Settings, command=cmd, is_new=False)
        return m

    def cb(self, data, photo=False):
        m = T.Message("", self.user, photo=photo)
        c = T.CallbackQuery(data, self.user, m)
        call(self.handler("callback", data), c, db=self.db, settings=Settings)
        return c, m


def texts(m):
    return " ".join(str(o[1]) for o in m.out if o[0] != "delete")


class TestHandlers(Base):
    def test_all_commands_run_and_escape(self):
        for c in ["start", "menu", "me", "mine", "sell", "inventory", "business", "city", "bank", "daily", "top", "world", "help", "myid"]:
            m = self.msg(c)
            t = texts(m)
            self.assertTrue(t, f"/{c} ничего не ответил")
            self.assertNotIn("<b>Хакер", t, f"/{c}: имя не экранировано")
            self.assertEqual(t.count("<b>"), t.count("</b>"), f"/{c}: теги не сбалансированы")

    def test_profile_shows_escaped_name_and_progress(self):
        t = texts(self.msg("me"))
        self.assertIn("&lt;b&gt;Хакер&lt;/b&gt; &amp; Ко", t)
        self.assertIn("▱", t)
        self.assertIn("Новичок", t)

    def test_every_button_has_handler_and_runs(self):
        seen, queue = set(), ["home"]
        while queue:
            data = queue.pop()
            if data in seen:
                continue
            seen.add(data)
            c, m = self.cb(data)
            markup = [o[2] for o in m.out if o[2]]
            for kb in markup:
                for b in kb:
                    if b["callback_data"] not in seen and not b["callback_data"].startswith(("buyok:", "cityok:", "withdraw:", "deposit:", "depok:", "depcloseok:", "loanok:", "loanrepay", "withdrawall", "depositall", "admbk", "admm:", "aucbid:", "aucbuyok:", "aucwok:", "auccok:", "carbuyok:", "carsellok:", "carlbuyok:", "carlc:", "astbuyok:", "astuok:", "astsellok:", "astlbuyok:", "astlc:", "astj:", "astc:", "astjc:", "sellgoods", "mkbuyok:", "mkc:", "revs:", "pathc:", "trvok:", "ctrok:", "corpd:", "corpuok", "corpleaveok", "corpdisok", "corpbb:", "corpbc", "corpbs:", "corpiy:", "corpin:", "corpry:", "corprn:", "corpqc:", "certx:", "vipok:", "vipg:", "casebok:", "caseo:", "taskc:", "gsell:", "gfee:", "msetc:", "bmoveok:")):
                        queue.append(b["callback_data"])
        self.assertGreater(len(seen), 15)

    def test_buy_flow_shows_property_and_levelup(self):
        c, m = self.cb("buy:Нефтекомпания")
        self.assertIn("Подтверди", texts(m))
        c, m = self.cb("buyok:Нефтекомпания")
        t = texts(m)
        self.assertIn("Куплено", t)
        self.assertIn("Нефтекомпания ×1", t)
        self.assertIn("Новый уровень", t)  # 900 XP за покупку -> уровень 2
        p = self.db.read_sync(players.profile, 1)
        self.assertEqual(sum(g["count"] for g in p["owned"]), 1)

    def test_double_tap_buy_charges_once(self):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1500 WHERE user_id=1"))
        self.cb("buyok:Ларёк")
        c, m = self.cb("buyok:Ларёк")
        self.assertTrue(c.alerts and c.alerts[0][1], "второй клик должен дать предупреждение")
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT COUNT(*) FROM businesses").fetchone()[0]), 1)

    def test_mine_cooldown_alert_and_sell(self):
        self.msg("mine")
        m = self.msg("mine")
        self.assertIn("восстановится", texts(m))
        c, m = self.cb("mine")
        self.assertTrue(c.alerts[0][1])
        self.assertIn("Продажа завершена", texts(self.msg("sell")))
        self.assertIn("Нечего продавать", texts(self.msg("sell")))

    def test_bank_and_city_and_daily(self):
        self.cb("deposit:500")
        self.cb("withdraw:500")
        self.cb("cityok:Казань")
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT city FROM users").fetchone()[0]), "Казань")
        self.msg("daily")
        self.assertIn("уже получен", texts(self.msg("daily")))

    def test_top_tabs_and_public_profile(self):
        self.db.tx_sync(players.ensure_user, 2, "v", "Вторая")
        for kind in ("money", "level", "mined", "business"):
            c, m = self.cb("top:" + kind)
            self.assertIn("Топ-10", texts(m))
        c, m = self.cb("pub:2")
        self.assertIn("Вторая", texts(m))
        c, m = self.cb("pub:999")
        self.assertTrue(c.alerts)
        self.assertIn("Вторая", texts(self.msg("profile", "2")))

    def test_bank_screens_deposit_and_loan_flow(self):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET bank=50000, level=5 WHERE user_id=1"))
        t = texts(self.msg("bank"))
        self.assertIn("Процентов получено", t)
        c, m = self.cb("deposits")
        self.assertIn("Срочные вклады", texts(m))
        c, m = self.cb("dep:d3")
        self.assertIn("Выбери сумму", texts(m))
        c, m = self.cb("depok:d3:5000")
        self.assertIn("#1", texts(m))
        c, m = self.cb("depclose:1")
        self.assertIn("Досрочное", texts(m))
        c, m = self.cb("depcloseok:1")
        self.assertIn("Пока нет", texts(m))
        c, m = self.cb("loan")
        self.assertIn("Твой лимит", texts(m))
        c, m = self.cb("loantake:5000")
        self.assertIn("Подтверди кредит", texts(m))
        c, m = self.cb("loanok:5000")
        self.assertIn("К оплате", texts(m))
        c, m = self.cb("loanok:5000")
        self.assertTrue(c.alerts and c.alerts[0][1])
        c, m = self.cb("loanrepay")
        self.assertIn("Кредитная история", texts(m))
        c, m = self.cb("bankhist")
        self.assertIn("Кредит получен", texts(m))
        c, m = self.cb("dep:d7")
        self.assertIn("Выбери сумму", texts(m))

    def test_cards_use_photo_and_fit_caption_limit(self):
        # худший случай: длинное имя, все предприятия, 3 вклада, кредит
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1000000000000, bank=100000000000, level=9, first_name=? WHERE user_id=1",
                                            ("<" * 64,)))
        for name in ("Ларёк", "Магазин", "Завод", "Нефтекомпания"):
            self.cb("buyok:" + name)
        for kind in ("d1", "d3", "d7"):
            self.cb(f"depok:{kind}:20000")
        self.cb("loanok:5000")
        for cmd in ("me", "business", "bank", "city", "inventory", "top", "menu", "world", "help"):
            m = self.msg(cmd)
            kinds = [o[0] for o in m.out]
            self.assertIn("photo", kinds, f"/{cmd}: ожидалась карточка с фото")
            for o in m.out:
                if o[0] == "photo":
                    self.assertLessEqual(len(o[1]), 1024, f"/{cmd}: подпись длиннее лимита Telegram")
        for data in ("deposits", "loan", "bankhist", "mine", "daily"):
            c, m = self.cb(data)
            for o in m.out:
                if o[0] in ("photo", "editmedia"):
                    self.assertLessEqual(len(o[1]), 1024, f"{data}: подпись длиннее лимита")

    def test_button_on_photo_message_edits_media_and_on_text_replaces(self):
        c, m = self.cb("business", photo=True)
        self.assertEqual([o[0] for o in m.out], ["editmedia"])
        c, m = self.cb("business", photo=False)
        self.assertEqual([o[0] for o in m.out], ["delete", "photo"])

    def test_long_text_falls_back_to_plain_message(self):
        import asyncio
        common = _m("bot.common")
        m = T.Message("/x", self.user)
        asyncio.run(common.render(m, "я" * 1500, None, image="main"))
        self.assertEqual([o[0] for o in m.out], ["answer"])
        asyncio.run(common.render(m, "коротко", None, image="нет_такой_картинки"))
        self.assertEqual(m.out[-1][0], "answer")

    def test_bank_all_buttons(self):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=3000, bank=0 WHERE user_id=1"))
        self.cb("depositall")
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT balance,bank FROM users").fetchone()[:]), (0, 3000))
        c, m = self.cb("depositall")
        self.assertTrue(c.alerts[0][1])
        self.cb("withdrawall")
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT balance,bank FROM users").fetchone()[:]), (3000, 0))

    def test_all_images_exist_and_are_light(self):
        media = _m("bot.media")
        for key in ("main", "profile", "bank", "deposits", "loan", "business", "mine", "cities", "inventory", "top", "daily"):
            path = media._find(key)
            self.assertIsNotNone(path, f"нет картинки {key}")
            self.assertLess(os.path.getsize(path), 200 * 1024)

    # ---------- администрация ----------
    def _confirm_token(self, m):
        for o in m.out:
            for b in (o[2] or []):
                if b["callback_data"].startswith("admc:"):
                    return b["callback_data"]
        raise AssertionError("нет кнопки подтверждения")

    def test_admin_panel_and_sections_open(self):
        self.db.tx_sync(players.ensure_user, 2, "bob", "Боб")
        t = texts(self.msg("admin"))
        self.assertIn("Администрация", t)
        self.assertIn("Владелец", t)
        for data in ("adm", "admpl", "admp:2", "admh:2:all:a:0", "admh:2:money:d:0", "admi:2", "admpen:2", "admpena", "admfl", "admst",
                     "admint", "admerr", "admlog:0", "admset", "admit:0", "admiti:res_coal", "admsnap:2"):
            c, m = self.cb(data)
            self.assertFalse(c.alerts and c.alerts[0][1], f"{data}: неожиданная ошибка {c.alerts}")
            self.assertTrue(texts(m) or c.alerts, f"{data}: пустой экран")
        self.assertIn("Каталог", texts(self.cb("admit:0")[1]))

    def test_non_staff_has_no_access(self):
        self.user = FakeUser(5)
        self.db.tx_sync(players.ensure_user, 5, "x", "Обычный")
        self.assertIn("только администрации", texts(self.msg("admin")))
        for data in ("adm", "admpl", "admst", "admit:0"):
            c, m = self.cb(data)
            self.assertTrue(c.alerts and c.alerts[0][1], data)
        self.msg("givemoney", "5 1000000")
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT balance FROM users WHERE user_id=5").fetchone()[0]), 1000)
        self.assertIn("Недостаточно прав", texts(self.msg("giveitem", "5 res_coal 5")))
        c, m = self.cb("admm:5:1000000")
        self.assertTrue(c.alerts[0][1])
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT balance FROM users WHERE user_id=5").fetchone()[0]), 1000)

    def test_main_menu_shows_admin_button_only_for_staff(self):
        c, m = self.cb("home")
        self.assertIn("adm", [b["callback_data"] for o in m.out for b in (o[2] or [])])
        self.user = FakeUser(7)
        self.db.tx_sync(players.ensure_user, 7, "z", "Z")
        c, m = self.cb("home")
        self.assertNotIn("adm", [b["callback_data"] for o in m.out for b in (o[2] or [])])

    def test_admin_commands_end_to_end(self):
        self.db.tx_sync(players.ensure_user, 2, "bob", "Боб")
        found = self.msg("find", "боб")
        self.assertIn("Боб", " ".join(b["text"] for o in found.out for b in (o[2] or [])))
        self.assertIn("изменён", texts(self.msg("givemoney", "2 500 бонус")))
        self.assertIn("Выдано", texts(self.msg("giveitem", "2 Золото 3 тест")))
        self.assertIn("Изъято", texts(self.msg("takeitem", "2 res_gold 1")))
        found = self.msg("item", "золото")
        self.assertIn("Золото", " ".join(b["text"] for o in found.out for b in (o[2] or [])))
        self.assertIn("Предмет создан", texts(self.msg("newitem", "gem_ruby|Рубин|gem|legendary|5000000|Редкий")))
        self.assertIn("Сохранено", texts(self.msg("itemset", "gem_ruby value 6000000")))
        self.assertIn("Предупреждение", texts(self.msg("warn", "2 мат")))
        self.assertIn("Наказание применено", texts(self.msg("ban", "2 2h спам")))
        self.assertIn("снята", texts(self.msg("unban", "2")))
        self.assertIn("Формат", texts(self.msg("ban", "2")))
        self.assertIn("Снимок", texts(self.msg("snapshot", "2")))
        self.assertIn("Снимки", texts(self.msg("snapshots", "2")))
        self.assertIn("Администрация", texts(self.msg("roles")))
        row = self.db.read_sync(lambda c: c.execute("SELECT balance FROM users WHERE user_id=2").fetchone()[0])
        self.assertEqual(row, 1500)
        n = self.db.read_sync(lambda c: c.execute("SELECT COUNT(*) FROM admin_log").fetchone()[0])
        self.assertGreaterEqual(n, 9)

    def test_dangerous_commands_need_confirmation(self):
        self.db.tx_sync(players.ensure_user, 2, "bob", "Боб")
        m = self.msg("setbalance", "2 777 причина")
        self.assertIn("Подтверди", texts(m))
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT balance FROM users WHERE user_id=2").fetchone()[0]), 1000)
        token = self._confirm_token(m)
        self.cb(token)
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT balance FROM users WHERE user_id=2").fetchone()[0]), 777)
        c, m2 = self.cb(token)   # повторное нажатие
        self.assertTrue(c.alerts[0][1])
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT balance FROM users WHERE user_id=2").fetchone()[0]), 777)

    def test_permanent_ban_blocks_player_in_middleware(self):
        import asyncio as aio
        self.db.tx_sync(players.ensure_user, 2, "bob", "Боб")
        m = self.msg("ban", "2 perm мошенничество")
        self.cb(self._confirm_token(m))
        mw = _m("bot.middlewares").EnsureUserMiddleware()
        called = []

        async def handler(event, data):
            called.append(1)
        bob = FakeUser(2)
        ev = T.Message("/me", bob)
        aio.run(mw(handler, ev, {"event_from_user": bob, "db": self.db}))
        self.assertEqual(called, [])
        self.assertIn("заблокирован", texts(ev))
        cb_ev = T.CallbackQuery("profile", bob, T.Message("", bob))
        aio.run(mw(handler, cb_ev, {"event_from_user": bob, "db": self.db}))
        self.assertTrue(cb_ev.alerts[0][1])
        self.assertEqual(called, [])
        carol = FakeUser(3)                                  # обычный игрок проходит
        ev2 = T.Message("/me", carol)
        aio.run(mw(handler, ev2, {"event_from_user": carol, "db": self.db}))
        self.assertEqual(called, [1])
        owner_ev = T.Message("/me", self.user)               # владельца заблокировать нельзя
        aio.run(mw(handler, owner_ev, {"event_from_user": self.user, "db": self.db}))
        self.assertEqual(called, [1, 1])

    def test_flag_screens(self):
        economy = _m("game.economy")
        self.db.tx_sync(lambda c: economy.add_money(c, 1, 6_000_000, "sell_ores"))
        c, m = self.cb("admfl")
        self.assertIn("Подозрительные", texts(m))
        c, m = self.cb("admf:1")
        self.assertIn("big_gain", texts(m))
        c, m = self.cb("admfa:1:ok")
        self.assertFalse(c.alerts and c.alerts[0][1])
        c, m = self.cb("admfa:1:ok")
        self.assertTrue(c.alerts[0][1])

    def test_admin_cards_fit_telegram_limit(self):
        self.db.tx_sync(players.ensure_user, 2, "bob", "<b>" * 20)
        for i in range(30):
            self.db.tx_sync(lambda c, i=i: _m("game.inventory").add_item(c, 2, "res_coal", 1, "mining"))
        for data in ("admp:2", "admh:2:all:a:0", "admlog:0", "admi:2"):
            c, m = self.cb(data)
            for o in m.out:
                self.assertLessEqual(len(str(o[1])), 4096, data)

    # ---------- переводы и аукцион ----------
    def _second(self):
        self.db.tx_sync(players.ensure_user, 2, "bob", "Боб")
        return FakeUser(2, "Боб")

    def test_pay_by_reply_notifies_and_is_idempotent(self):
        bob = self._second()
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET level=5, balance=50000 WHERE user_id=1"))
        reply_to = T.Message("привет", bob)
        m = T.Message("/pay 1k", self.user, reply_to=reply_to)
        call(self.handler("message", "pay"), m, db=self.db)
        self.assertIn("перевёл", texts(m))
        bal = lambda u: self.db.read_sync(lambda c: c.execute("SELECT balance FROM users WHERE user_id=?", (u,)).fetchone()[0])
        self.assertEqual((bal(1), bal(2)), (50000 - 1010, 2000))
        call(self.handler("message", "pay"), m, db=self.db)               # то же сообщение повторно
        self.assertEqual(bal(2), 2000)
        m2 = T.Message("/pay 2 1000000000", self.user)
        call(self.handler("message", "pay"), m2, db=self.db)
        self.assertIn("лимит", texts(m2))
        self.assertEqual(bal(2), 2000)
        m3 = T.Message("/pay 1 5", self.user)
        call(self.handler("message", "pay"), m3, db=self.db)
        self.assertIn("самому себе", texts(m3))
        self.assertIn("Переводы", texts(self.msg("pay")))
        self.assertIn("Последние переводы", texts(self.msg("transfers")))

    def test_send_item_by_reply(self):
        bob = self._second()
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET level=5 WHERE user_id=1"))
        self.db.tx_sync(_m("game.inventory").add_item, 1, "res_gold", 4)
        m = T.Message("/send Золото 3", self.user, reply_to=T.Message("x", bob))
        call(self.handler("message", "send"), m, db=self.db)
        self.assertIn("передал", texts(m))
        self.assertEqual(self.db.read_sync(_m("game.inventory").amount_of, 2, "res_gold"), 3)

    def test_auction_flow_through_telegram_layer(self):
        bob = self._second()
        inv = _m("game.inventory")
        self.db.tx_sync(inv.add_item, 1, "res_gold", 10)
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=100000 WHERE user_id IN (1,2)"))
        m = self.msg("aucnew", "Золото 4 1k 24 выкуп=20k резерв=5k для коллекции")
        self.assertIn("Лот #1", texts(m))
        self.assertIn("Резервная цена", texts(m))
        self.assertIn("Аукцион", texts(self.msg("auction")))
        self.assertIn("Лоты", texts(self.cb("aucl:all:end:0")[1]))
        found = self.msg("aucfind", "золото")
        self.assertIn("Найдено: 1", texts(found))
        self.assertIn("Золото", " ".join(b["text"] for o in found.out for b in (o[2] or [])))
        self.user = bob
        c, m = self.cb("auc:1")
        self.assertIn("Следующая от", texts(m))
        c, m = self.cb("aucbid:1:min")
        self.assertIn("лидирует", texts(m))
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT balance FROM users WHERE user_id=2").fetchone()[0]), 99000)
        self.assertIn("Ставка принята", texts(self.msg("bid", "1 2k")))
        c, m = self.cb("aucb")
        self.assertIn("Мои ставки", texts(m))
        c, m = self.cb("aucc:1")
        self.assertIn("Отменить ставку", texts(m))
        c, m = self.cb("auccok:1")
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT balance FROM users WHERE user_id=2").fetchone()[0]), 100000)
        c, m = self.cb("aucbuy:1")
        self.assertIn("Выкуп", texts(m))
        c, m = self.cb("aucbuyok:1")
        self.assertIn("Покупка завершена", texts(m))
        self.assertEqual(self.db.read_sync(inv.amount_of, 2, "res_gold"), 4)
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT balance FROM users WHERE user_id=1").fetchone()[0]), 100000 + 19000)
        self.user = FakeUser(1)
        for data in ("aucm", "auch", "auchr", "aucbh:1", "auchelp", "admauc"):
            c, m = self.cb(data)
            self.assertFalse(c.alerts and c.alerts[0][1], data)
        self.assertIn("не найден", texts(self.cb("auc:999")[1]) or str(self.cb("auc:999")[0].alerts))

    def test_admin_cancels_auction_via_confirmation(self):
        self._second()
        inv = _m("game.inventory")
        self.db.tx_sync(inv.add_item, 1, "res_gold", 5)
        self.msg("aucnew", "Золото 2 1k 24")
        c, m = self.cb("admauc")
        self.assertIn("Активные аукционы", texts(m))
        c, m = self.cb("admaucx:1")
        token = self._confirm_token(m)
        self.cb(token)
        self.assertEqual(self.db.read_sync(inv.amount_of, 1, "res_gold"), 5)
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT status FROM auctions WHERE id=1").fetchone()[0]), "cancelled")

    # ---------- автомобили ----------
    def test_cars_menu_salon_buy_collection(self):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1000000000 WHERE user_id=1"))
        self.assertIn("Автомобили GURO", texts(self.msg("cars")))
        c, m = self.cb("carsal:all:price:0")
        self.assertIn("Автосалон", texts(m))
        self.assertTrue(any("Lada Granta" in b["text"] for o in m.out for b in (o[2] or [])))
        for data in ("carsal:legendary:speed:0", "carmod:bugatti_chiron", "carmod:guro_one", "carhelp", "carreg", "carls", "carmk:all:price:0", "carm:0"):
            c, m = self.cb(data)
            self.assertFalse(c.alerts and c.alerts[0][1], data)
        c, m = self.cb("carbuy:lada_granta")
        self.assertIn("Подтверди", texts(m))
        c, m = self.cb("carbuyok:lada_granta")
        self.assertIn("Покупка завершена", texts(m))
        self.assertIn("История владельцев", texts(m))
        c, m = self.cb("carbuyok:guro_one")
        self.assertTrue(c.alerts[0][1])
        self.assertIn("Lada Granta", " ".join(b["text"] for o in self.cb("carm:0")[1].out for b in (o[2] or [])))
        self.assertIn("Автосалон", texts(self.msg("carfind", "lada")))
        self.assertIn("Lada Granta", texts(self.msg("car", "1")))

    def test_cars_market_flow_between_players(self):
        bob = self._second()
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1000000000"))
        self.cb("carbuyok:porsche_911")
        c, m = self.cb("carsell:1:100")
        self.assertIn("Выставить на рынок", texts(m))
        c, m = self.cb("carsellok:1:100")
        self.assertIn("Объявление #1", texts(m))
        self.assertIn("Автомобиль занят", texts(self.msg("sendcar", "1 2")))
        self.user = bob
        c, m = self.cb("carl:1")
        self.assertIn("Купить", " ".join(b["text"] for o in m.out for b in (o[2] or [])))
        self.cb("carlbuyok:1")
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT owner_id FROM cars WHERE id=1").fetchone()[0]), 2)
        c, m = self.cb("carlbuyok:1")
        self.assertTrue(c.alerts[0][1])
        self.assertIn("передан", texts(self.msg("sendcar", "1 1")))
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT owner_id FROM cars WHERE id=1").fetchone()[0]), 1)
        self.assertIn("Формат", texts(self.msg("carsell")))
        self.user = FakeUser(1)
        self.assertIn("Лот #1", texts(self.msg("caraucnew", "1 10m 24 выкуп=50m резерв=20m")))
        c, m = self.cb("auc:1")
        self.assertIn("Экземпляр #1", texts(m))
        self.assertIn("Резервная", texts(m))

    def test_registry_and_admin_car_commands(self):
        self._second()
        self.assertIn("Выдан", texts(self.msg("givecar", "2 guro_one событие")))
        self.assertIn("полностью выпущена", texts(self.msg("givecar", "1 guro_one")))
        self.assertIn("GURO One", texts(self.cb("carreg")[1]))
        self.assertIn("1/1", texts(self.cb("carreg")[1]))
        self.assertIn("guro_one", texts(self.msg("carmodels")))
        self.assertIn("Модель создана", texts(self.msg("newcar", "guro_x|GURO X|Эксклюзив|mythic|0|1000000|400|2")))
        self.assertIn("Сохранено", texts(self.msg("carset", "guro_x speed 410")))
        self.assertIn("теперь у игрока", texts(self.msg("takecar", "1 1 проверка")))
        self.user = FakeUser(7)
        self.db.tx_sync(players.ensure_user, 7, "z", "Z")
        self.assertIn("Недостаточно прав", texts(self.msg("givecar", "7 lada_granta")))

    def test_car_cards_fit_caption_limit(self):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1000000000, first_name=? WHERE user_id=1", ("<" * 64,)))
        self.cb("carbuyok:bmw_m5")
        self.msg("givecar", "1 guro_royal_gt")
        for cmd, args in (("cars", None), ("car", "1"), ("car", "2")):
            m = self.msg(cmd, args)
            for o in m.out:
                if o[0] == "photo":
                    self.assertLessEqual(len(o[1]), 1024, cmd)
        for data in ("carc:2", "carreg", "carm:0", "carmod:guro_royal_gt"):
            c, m = self.cb(data)
            for o in m.out:
                if o[0] in ("photo", "editmedia"):
                    self.assertLessEqual(len(o[1]), 1024, data)
                else:
                    self.assertLessEqual(len(str(o[1])), 4096, data)

    def test_all_car_images_exist(self):
        media = _m("bot.media")
        models = self.db.read_sync(lambda c: c.execute("SELECT id FROM car_models").fetchall())
        for r in models:
            self.assertIsNotNone(media._find(f"car_{r['id']}"), r["id"])
        self.assertIsNotNone(media._find("cars"))
        self.assertIsNotNone(media._find("auction"))

    # ---------- события, новости, зал славы ----------
    def test_events_full_flow_through_telegram_layer(self):
        bob = self._second()
        self.assertIn("Событие #1 создано", texts(self.msg("eventnew", "Гонка шахтёров|mined_total|24|Копай больше всех")))
        self.assertIn("Формат", texts(self.msg("eventnew", "только название")))
        self.assertIn("Награда добавлена", texts(self.msg("eventreward", "1 1 money 5000")))
        self.assertIn("Награда добавлена", texts(self.msg("eventreward", "1 2-3 item res_gold 2")))
        self.assertIn("Награда добавлена", texts(self.msg("eventreward", "1 1 car guro_one")))
        self.assertIn("запущено", texts(self.msg("eventstart", "1")))
        self.assertIn("Гонка шахтёров", texts(self.msg("eventlist")))
        self.assertIn("Идёт сейчас: 1", texts(self.msg("events")))
        c, m = self.cb("evc:1")
        self.assertIn("Награды", texts(m))
        self.assertIn("Участвовать", " ".join(b["text"] for o in m.out for b in (o[2] or [])))
        self.cb("evj:1")
        self.user = bob
        self.cb("evj:1")
        c, m = self.cb("evj:1")
        self.assertTrue(c.alerts[0][1])                                      # повторное вступление
        for _ in range(3):
            self.db.tx_sync(_m("game.counters").bump, 2, "mined_total", 10)
        self.user = FakeUser(1)
        self.db.tx_sync(_m("game.counters").bump, 1, "mined_total", 5)
        self.assertIn("Событие завершено", texts(self.msg("eventend", "1")))
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT owner_id FROM cars WHERE model_id='guro_one'").fetchone()[0]), 2)
        c, m = self.cb("evc:1")
        self.assertIn("завершено", texts(m))
        self.assertIn("Завершилось", " ".join(b["text"] for o in self.cb("news")[1].out for b in (o[2] or [])))
        for data in ("newsl:event:0", "newsl:all:0", "newsd", "newssub:1", "newssub:0", "hall", "halll", "hallr:all", "hallr:event_winner", "ev"):
            c, m = self.cb(data)
            self.assertFalse(c.alerts and c.alerts[0][1], data)
        news_id = self.db.read_sync(lambda c: c.execute("SELECT id FROM news ORDER BY id DESC LIMIT 1").fetchone()[0])
        self.assertTrue(texts(self.cb(f"newsc:{news_id}")[1]))
        self.assertIn("Победитель события", texts(self.cb("hallr:all")[1]))

    def test_admin_news_commands_and_permissions(self):
        self.assertIn("опубликована", texts(self.msg("newspost", "Привет|Это тест")))
        nid = self.db.read_sync(lambda c: c.execute("SELECT id FROM news ORDER BY id DESC LIMIT 1").fetchone()[0])
        self.assertIn("скрыта", texts(self.msg("newshide", str(nid))))
        self.assertNotIn("Привет", " ".join(b["text"] for o in self.cb("news")[1].out for b in (o[2] or [])))
        self.assertIn("Формат", texts(self.msg("newspost", "без текста")))
        self.user = FakeUser(9)
        self.db.tx_sync(players.ensure_user, 9, "x", "Икс")
        self.assertIn("Недостаточно прав", texts(self.msg("newspost", "Взлом|Текст")))
        self.assertIn("Недостаточно прав", texts(self.msg("eventnew", "X|mined_total|5")))
        self.assertIn("только администрации", texts(self.msg("eventlist")))
        self.assertIn("Зал славы", texts(self.msg("hall")))

    def test_event_and_news_screens_fit_limits(self):
        self._second()
        self.msg("eventnew", "Очень длинное название события для проверки лимитов подписи|mined_total|24|" + "описание " * 30)
        self.msg("eventreward", "1 1 money 5000")
        self.msg("eventreward", "1 2-5 item res_gold 2")
        self.msg("eventstart", "1")
        self.cb("evj:1")
        for data in ("evc:1", "ev", "news", "hall", "halll"):
            c, m = self.cb(data)
            for o in m.out:
                if o[0] in ("photo", "editmedia"):
                    self.assertLessEqual(len(o[1]), 1024, data)
                elif o[0] != "delete":
                    self.assertLessEqual(len(str(o[1])), 4096, data)

    # ---------- копии и восстановление ----------
    def _doc(self, path, name="copy.db"):
        import types as _t
        fid = f"f{os.path.getsize(path)}{name}"
        sys.modules["_stub_bot"].FakeBot.files[fid] = path
        return _t.SimpleNamespace(file_id=fid, file_name=name, file_size=os.path.getsize(path))

    def _owner_msg(self, text, doc=None, user=None):
        reply = T.Message("файл", self.user, document=doc) if doc else None
        return T.Message(text, user or self.user, reply_to=reply)

    def test_backup_and_dbinfo_commands(self):
        sys.modules["_stub_bot"].FakeBot.sent.clear()
        self.msg("backup")
        self.assertTrue(any(x[0] == "doc" for x in sys.modules["_stub_bot"].FakeBot.sent))
        t = texts(self.msg("dbinfo"))
        self.assertIn("База данных", t)
        self.assertIn("игроков 1", t)
        self.assertIn("ещё не отправлялась", t)
        self.user = FakeUser(9)
        self.db.tx_sync(players.ensure_user, 9, "x", "Икс")
        self.assertIn("только администрации", texts(self.msg("dbinfo")))

    def test_restoredb_full_flow_and_safety(self):
        bk = _m("db.backup")
        path, _ = bk.backup_verified(self.db.path, os.path.join(self.tmp.name, "src"), "t")
        self.db.tx_sync(players.ensure_user, 2, "b", "Боб")
        self.db.tx_sync(players.ensure_user, 3, "c", "Вика")
        count = lambda: self.db.read_sync(lambda c: c.execute("SELECT COUNT(*) FROM users").fetchone()[0])
        self.assertEqual(count(), 3)
        m = self._owner_msg("/restoredb", self._doc(path))
        call(self.handler("message", "restoredb"), m, db=self.db, settings=Settings)
        t = texts(m)
        self.assertIn("Восстановление базы", t)
        self.assertIn("В файле: игроков 1", t)
        self.assertIn("Сейчас:  игроков 3", t)
        self.assertEqual(count(), 3)                                   # до подтверждения ничего не меняется
        token = next(b["callback_data"] for o in m.out for b in (o[2] or []) if b["callback_data"].startswith("dbr:"))
        c = T.CallbackQuery(token, self.user, T.Message("", self.user))
        call(self.handler("callback", token), c, db=self.db, settings=Settings)
        self.assertEqual(count(), 1)
        self.assertIn("База восстановлена", texts(c.message))
        self.assertEqual(len(os.listdir(Settings.backup_dir)) > 0, True)
        c2 = T.CallbackQuery(token, self.user, T.Message("", self.user))
        call(self.handler("callback", token), c2, db=self.db, settings=Settings)
        self.assertTrue(c2.alerts[0][1])                               # повторное подтверждение отклонено
        self.assertEqual(count(), 1)
        self.db.tx_sync(players.ensure_user, 4, "d", "Дима")           # база после восстановления рабочая
        self.assertEqual(count(), 2)

    def test_restoredb_rejects_bad_file_non_owner_and_cancel(self):
        bad = os.path.join(self.tmp.name, "junk.db")
        with open(bad, "w") as f:
            f.write("мусор" * 600)
        m = self._owner_msg("/restoredb", self._doc(bad, "junk.db"))
        call(self.handler("message", "restoredb"), m, db=self.db, settings=Settings)
        self.assertIn("нельзя использовать", texts(m))
        m0 = self._owner_msg("/restoredb")
        call(self.handler("message", "restoredb"), m0, db=self.db, settings=Settings)
        self.assertIn("Ответь командой", texts(m0))
        bk = _m("db.backup")
        path, _ = bk.backup_verified(self.db.path, os.path.join(self.tmp.name, "src"), "t")
        stranger = FakeUser(9)
        self.db.tx_sync(players.ensure_user, 9, "x", "Икс")
        m2 = self._owner_msg("/restoredb", self._doc(path), stranger)
        call(self.handler("message", "restoredb"), m2, db=self.db, settings=Settings)
        self.assertIn("только владельцу", texts(m2))
        m3 = self._owner_msg("/restoredb", self._doc(path))
        call(self.handler("message", "restoredb"), m3, db=self.db, settings=Settings)
        token = next(b["callback_data"] for o in m3.out for b in (o[2] or []) if b["callback_data"].startswith("dbr:"))
        c = T.CallbackQuery(token.replace("dbr:", "dbx:"), self.user, T.Message("", self.user))
        call(self.handler("callback", "dbx:"), c, db=self.db)
        self.assertIn("Отменено", texts(c.message))
        c = T.CallbackQuery(token, stranger, T.Message("", stranger))
        call(self.handler("callback", token), c, db=self.db, settings=Settings)
        self.assertTrue(c.alerts[0][1])                                # чужой не может подтвердить

    # ---------- активы и производство ----------
    def test_assets_shop_buy_collect_upgrade(self):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1000000000 WHERE user_id=1"))
        self.assertIn("Активы GURO", texts(self.msg("assets")))
        c, m = self.cb("astsh:all:0")
        self.assertIn("Магазин активов", texts(m))
        self.assertTrue(any("Угольный разрез" in b["text"] for o in m.out for b in (o[2] or [])))
        for data in ("astsh:extractor:0", "astt:gold_field", "astt:energy_holding", "asthelp", "astreg", "astls", "astmk:all:0", "astm:0"):
            c, m = self.cb(data)
            self.assertFalse(c.alerts and c.alerts[0][1], data)
        self.assertIn("Подтверди", texts(self.cb("astbuy:coal_mine")[1]))
        c, m = self.cb("astbuyok:coal_mine")
        self.assertIn("Покупка завершена", texts(m))
        self.assertIn("Накоплено", texts(m))
        c, m = self.cb("astbuyok:energy_holding")
        self.assertTrue(c.alerts[0][1])
        self.db.tx_sync(lambda c: c.execute("UPDATE assets SET last_claim=last_claim-18000 WHERE id=1"))
        c, m = self.cb("astc:1")
        self.assertIn("Собрано", c.alerts[0][0])
        self.assertEqual(self.db.read_sync(_m("game.inventory").amount_of, 1, "res_coal"), 500)
        c, m = self.cb("astc:1")
        self.assertTrue(c.alerts[0][1])
        self.assertIn("Улучшить", texts(self.cb("astu:1")[1]))
        c, m = self.cb("astuok:1")
        self.assertIn("ур. 2/10", texts(m))
        self.assertIn("Угольный разрез", texts(self.msg("asset", "1")))

    def test_assets_factory_flow_and_goods(self):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1000000000 WHERE user_id=1"))
        self.cb("astbuyok:workshop")
        self.db.tx_sync(_m("game.inventory").add_item, 1, "res_coal", 200)
        c, m = self.cb("asta:1")
        self.assertIn("Линии: 0/1", texts(m))
        self.assertIn("Промышленное топливо", texts(self.cb("astrc:1:fuel")[1]))
        c, m = self.cb("astj:1:fuel:1")
        self.assertIn("Промышленное топливо ×1", texts(m))
        c, m = self.cb("astj:1:fuel:1")
        self.assertTrue(c.alerts[0][1])                                     # линия занята
        c, m = self.cb("astjc:1")
        self.assertTrue(c.alerts[0][1])                                     # ещё не готово
        self.db.tx_sync(lambda c: c.execute("UPDATE production_jobs SET finish_at=0"))
        c, m = self.cb("astjc:1")
        self.assertIn("Получено", c.alerts[0][0])
        self.assertEqual(self.db.read_sync(_m("game.inventory").amount_of, 1, "fuel_industrial"), 40)
        self.assertIn("Товары проданы", texts(self.msg("sellgoods")))
        self.assertIn("Нечего продавать", texts(self.msg("sellgoods")))

    def test_assets_market_auction_transfer_between_players(self):
        bob = self._second()
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=2000000000"))
        self.cb("astbuyok:iron_quarry")
        c, m = self.cb("astsell:1:100")
        self.assertIn("Выставить на рынок", texts(m))
        self.assertIn("Объявление #1", texts(self.cb("astsellok:1:100")[1]))
        self.user = bob
        c, m = self.cb("astl:1")
        self.assertIn("Купить", " ".join(b["text"] for o in m.out for b in (o[2] or [])))
        self.assertIn("Покупка завершена", texts(self.cb("astlbuyok:1")[1]))
        c, m = self.cb("astlbuyok:1")
        self.assertTrue(c.alerts[0][1])
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT owner_id FROM assets WHERE id=1").fetchone()[0]), 2)
        self.assertIn("Формат", texts(self.msg("astsell")))
        self.db.tx_sync(lambda c: c.execute("UPDATE assets SET last_claim=strftime('%s','now')"))
        self.assertIn("Лот #1", texts(self.msg("astaucnew", "1 10m 24 выкуп=50m резерв=20m")))
        c, m = self.cb("auc:1")
        self.assertIn("Резервная", texts(m))
        self.cb("aucl:asset:end:0")
        self.assertIn("занят", texts(self.msg("sendasset", "1 1")).lower())

    def test_assets_admin_commands_and_limits(self):
        self._second()
        self.assertIn("Выдан", texts(self.msg("giveasset", "2 energy_holding приз")))
        self.assertIn("полностью выпущена", texts(self.msg("giveasset", "1 energy_holding")))
        self.assertIn("energy_holding", texts(self.msg("assettypes")))
        self.assertIn("Тип актива создан", texts(self.msg("newasset", "gem_palace|Дворец GURO|legendary|1000000|1000|50000|2")))
        self.assertIn("Сохранено", texts(self.msg("assetset", "gem_palace price 2000000")))
        self.assertIn("теперь у игрока", texts(self.msg("takeasset", "1 1 проверка")))
        self.assertIn("Энергетический холдинг", texts(self.cb("astreg")[1]))
        self.user = FakeUser(7)
        self.db.tx_sync(players.ensure_user, 7, "z", "Z")
        self.assertIn("Недостаточно прав", texts(self.msg("giveasset", "7 coal_mine")))

    def test_asset_screens_fit_limits_and_images_exist(self):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1000000000, first_name=? WHERE user_id=1", ("<" * 64,)))
        self.cb("astbuyok:jeweler")
        self.msg("giveasset", "1 port")
        for data in ("asta:1", "asta:2", "astt:jeweler", "astreg", "astm:0", "astrc:1:jewelry"):
            c, m = self.cb(data)
            for o in m.out:
                if o[0] in ("photo", "editmedia"):
                    self.assertLessEqual(len(o[1]), 1024, data)
                elif o[0] != "delete":
                    self.assertLessEqual(len(str(o[1])), 4096, data)
        media = _m("bot.media")
        types = self.db.read_sync(lambda c: c.execute("SELECT id FROM asset_types").fetchall())
        for r in types:
            self.assertIsNotNone(media._find(f"asset_{r['id']}"), r["id"])
        self.assertIsNotNone(media._find("assets"))

    # ---------- GURO ENERGY ----------
    def test_energy_hub_market_flow(self):
        bob = self._second()
        inv = _m("game.inventory")
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1000000000"))
        self.db.tx_sync(inv.add_item, 1, "gasoline", 300)
        self.assertIn("GURO ENERGY", texts(self.msg("energy")))
        for data in ("eng", "enghelp", "engsh", "mk:all:price:0", "mk:gasoline:new:0", "mkm", "mkh:gasoline", "astsh:energy:0"):
            c, m = self.cb(data)
            self.assertFalse(c.alerts and c.alerts[0][1], data)
        self.assertIn("Энергорынок", texts(self.msg("market")))
        self.assertIn("Предложение #1", texts(self.msg("mksell", "Бензин 200 95")))
        self.assertIn("Формат", texts(self.msg("mksell", "Бензин")))
        self.assertIn("Нажми, чтобы открыть", texts(self.cb("mkm")[1]))
        self.user = bob
        c, m = self.cb("mko:1")
        self.assertIn("осталось <b>200</b>", texts(m))
        self.assertIn("Подтверди", texts(self.cb("mkbuy:1:10")[1]))
        c, m = self.cb("mkbuyok:1:10")
        self.assertIn("Куплено 10 шт.", texts(m))
        self.assertEqual(inv.amount_of(self.db._conn, 2, "gasoline"), 10)
        self.assertIn("Куплено", texts(self.msg("mkbuy", "1 5")))
        c, m = self.cb("mkbuyok:1:9999")
        self.assertTrue(c.alerts[0][1])
        self.assertIn("История сделок", texts(self.cb("mkh:gasoline")[1]))
        self.user = FakeUser(1)
        c, m = self.cb("mkc:1")
        self.assertIn("снято", c.alerts[0][0].lower())
        self.assertEqual(inv.amount_of(self.db._conn, 1, "gasoline"), 300 - 15)
        self.assertIn("Доли рынка", texts(self.cb("engsh")[1]))

    def test_energy_shares_screen_and_admin_cancel(self):
        self._second()
        inv = _m("game.inventory")
        self.db.tx_sync(inv.add_item, 1, "diesel", 40)
        self.msg("mksell", "Дизель 40 100")
        self.assertIn("снято", texts(self.msg("mkcancel", "1 проверка")))
        self.assertEqual(inv.amount_of(self.db._conn, 1, "diesel"), 40)
        self.user = FakeUser(9)
        self.db.tx_sync(players.ensure_user, 9, "x", "Икс")
        self.assertIn("Недостаточно прав", texts(self.msg("mkcancel", "1")))

    def test_energy_screens_fit_limits_and_images(self):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET first_name=? WHERE user_id=1", ("<" * 64,)))
        for data in ("eng", "enghelp", "engsh", "mk:all:price:0"):
            c, m = self.cb(data)
            for o in m.out:
                if o[0] in ("photo", "editmedia"):
                    self.assertLessEqual(len(o[1]), 1024, data)
                elif o[0] != "delete":
                    self.assertLessEqual(len(str(o[1])), 4096, data)
        media = _m("bot.media")
        for key in ("energy", "market"):
            self.assertIsNotNone(media._find(key), key)

    # ---------- репутация ----------
    def _deal_between(self):
        bob = self._second()
        inv = _m("game.inventory")
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1000000000, level=10"))
        self.db.tx_sync(inv.add_item, 1, "gasoline", 100)
        self.msg("mksell", "Бензин 100 100")
        self.user = bob
        self.cb("mkbuyok:1:100")
        return bob

    def test_reputation_card_deals_review_flow(self):
        bob = self._deal_between()                                              # продавец 1, покупатель bob (2)
        t = texts(self.msg("rep"))
        self.assertIn("Репутация: 71/100", t)
        self.assertIn("ХОРОШИЙ", t)
        self.assertIn("Ограничения:", t)
        c, m = self.cb("repd")
        self.assertIn("Сделки без вашей оценки", texts(m))
        self.assertIn("#1", " ".join(b["text"] for o in m.out for b in (o[2] or [])))
        c, m = self.cb("revw:1")
        self.assertIn("Оцените сделку #1", texts(m))
        c, m = self.cb("revs:1:5")
        self.assertIn("Все сделки оценены", texts(m))
        c, m = self.cb("revs:1:5")
        self.assertTrue(c.alerts[0][1])                                         # оценку менять нельзя
        self.assertEqual(self.db.read_sync(_m("game.reputation").score, 1), 73)
        self.user = FakeUser(1)
        self.assertIn("Оценка сохранена", texts(self.msg("review", "1 4 быстро и честно")))
        self.assertIn("Боб", texts(self.msg("reviews")))                        # мои отзывы: оценка от Боба
        self.assertIn("быстро и честно", texts(self.msg("reviews", "2")))       # отзывы о Бобе
        self.assertIn("72/100", texts(self.msg("rep", "2")))
        self.assertIn("Формат", texts(self.msg("review")))
        self.assertIn("Игрок не найден", texts(self.msg("rep", "999")))

    def test_reputation_path_report_appeal_and_admin_tools(self):
        bob = self._deal_between()
        c, m = self.cb("path")
        self.assertIn("Путь к уважению", texts(m))
        c, m = self.cb("pathc:honest_deals")
        self.assertTrue(c.alerts[0][1])
        self.db.tx_sync(_m("game.reputation").review, 1, 1, 2, "жалоба тут", _m("game.economy").now())   # продавец оценил покупателя
        self.user = bob
        self.assertIn("Жалоба принята", texts(self.msg("repreport", "1 оценка не по делу")))
        self.assertIn("уже жаловался", texts(self.msg("repreport", "1 снова")))
        self.assertIn("Апелляция #1", texts(self.msg("repappeal", "меня оклеветали, проверьте сделку 1")))
        self.assertIn("подробнее", texts(self.msg("repappeal", "коротко")).lower())
        self.user = FakeUser(1)
        self.assertIn("Апелляции", texts(self.msg("appeals")))
        self.assertIn("Решение записано", texts(self.msg("appealdo", "1 accept 3 проверено")))
        self.assertIn("→", texts(self.msg("repadjust", "2 -10 подтверждённое нарушение")))
        self.assertIn("Формат", texts(self.msg("repadjust", "2 -10")))
        self.assertIn("История", texts(self.msg("repinfo", "2")))
        self.assertIn("удалена", texts(self.msg("revdel", "1 оценка не по делу")))
        self.assertIn("Нельзя применять", texts(self.msg("repadjust", "1 -10 к самому себе")))      # владельца не трогать
        self.user = FakeUser(9)
        self.db.tx_sync(players.ensure_user, 9, "x", "Икс")
        self.assertIn("Недостаточно прав", texts(self.msg("repadjust", "2 -5 хулиганство")))
        self.assertIn("Недостаточно прав", texts(self.msg("repinfo", "2")))

    def test_restrictions_visible_through_telegram(self):
        bob = self._second()
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1000000000, level=10"))
        self.assertIn("→ 10", texts(self.msg("repadjust", "2 -60 тест ограничений")))
        self.user = bob
        t = texts(self.msg("rep"))
        self.assertIn("Репутация: 10/100", t)
        self.assertIn("переводы и передачи заблокированы", t)
        m = T.Message("/pay 1 100", bob)
        call(self.handler("message", "pay"), m, db=self.db)
        self.assertIn("Репутация 10", texts(m))
        self.db.tx_sync(_m("game.inventory").add_item, 2, "res_gold", 1)
        self.assertIn("Новые объявления", texts(self.msg("aucnew", "Золото 1 1k 24")))
        self.user = FakeUser(1)
        self.msg("repadjust", "2 +60 восстановлено")
        self.user = bob
        self.assertIn("Репутация: 70/100", texts(self.msg("rep")))

    def test_reputation_screens_fit_limits_and_image(self):
        self._deal_between()
        self.user = FakeUser(1)
        for data in ("rep", "repd", "path", "reps:1", "reps:2"):
            c, m = self.cb(data)
            for o in m.out:
                if o[0] in ("photo", "editmedia"):
                    self.assertLessEqual(len(o[1]), 1024, data)
                elif o[0] != "delete":
                    self.assertLessEqual(len(str(o[1])), 4096, data)
        self.assertIsNotNone(_m("bot.media")._find("rep"))

    # ---------- города, поездки, контракты ----------
    def test_travel_flow_through_telegram(self):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1000000000 WHERE user_id=1"))
        self.assertIn("Поездки между городами", texts(self.msg("travel")))
        c, m = self.cb("trvd:Казань")
        self.assertIn("нет свободного автомобиля", texts(m))
        self.cb("carbuyok:lada_granta")
        c, m = self.cb("trvd:Казань")
        self.assertIn("Выбери автомобиль", texts(m))
        self.assertTrue(any("Lada Granta" in b["text"] for o in m.out for b in (o[2] or [])))
        c, m = self.cb("trvc:Казань:1")
        self.assertIn("Подтверди поездку", texts(m))
        c, m = self.cb("trvok:Казань:1")
        self.assertIn("В пути", texts(m))
        c, m = self.cb("trvok:Казань:1")
        self.assertTrue(c.alerts[0][1])                                         # уже в пути
        c, m = self.cb("cityok:Сочи")
        self.assertTrue(c.alerts and "в пути" in c.alerts[0][0].lower())
        self.assertIn("занят", texts(self.msg("carsell", "1 5k")).lower())
        self.db.tx_sync(lambda c: c.execute("UPDATE trips SET arrives_at=0"))
        self.assertIn("Ты сейчас: <b>Казань</b>", texts(self.msg("travel")))
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT status FROM cars WHERE id=1").fetchone()[0]), "owned")
        self.assertIn("Казань", texts(self.cb("trvh")[1]))

    def test_contracts_and_map_screens(self):
        inv = _m("game.inventory")
        self.db.tx_sync(inv.add_item, 1, "fuel_industrial", 200)
        self.assertIn("Контракты города «Москва»", texts(self.msg("contracts")))
        c, m = self.cb("ctrd:1")
        self.assertIn("Сдать 200", texts(m))
        c, m = self.cb("ctrok:1")
        self.assertIn("Контракты города", texts(m))
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT balance FROM users WHERE user_id=1").fetchone()[0]), 200000 + 6000)
        c, m = self.cb("ctrok:1")
        self.assertTrue(c.alerts[0][1])                                         # кулдаун
        self.assertIn("Формат", texts(self.msg("cdeliver")))
        c, m = self.cb("cmap")
        self.assertIn("Карта GURO", texts(m))
        self.assertIn("Владивосток", texts(m))
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET city='Сочи' WHERE user_id=1"))
        self.assertIn("«Сочи»", texts(self.msg("contracts")))
        self.assertIn("только в городе", texts(self.msg("cdeliver", "1")))
        self.assertIn("Поездка на автомобиле", " ".join(b["text"] for o in self.cb("cities")[1].out for b in (o[2] or [])))

    def test_admin_contract_and_trip_tools(self):
        self.assertIn("Контракт #", texts(self.msg("ccnew", "test_c|Москва|Тест|res_coal|10|200|rare")))
        self.assertIn("Формат", texts(self.msg("ccnew", "кривой")))
        self.assertIn("Готово", texts(self.msg("ccoff", "10")))
        self.assertIn("Готово", texts(self.msg("ccon", "10")))
        self.assertIn("Формат", texts(self.msg("tripend")))
        self.user = FakeUser(9)
        self.db.tx_sync(players.ensure_user, 9, "x", "Икс")
        self.assertIn("Недостаточно прав", texts(self.msg("ccnew", "a|Москва|Т|res_coal|1|10|common")))

    def test_travel_screens_fit_limits_and_images(self):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1000000000, first_name=? WHERE user_id=1", ("<" * 64,)))
        self.cb("carbuyok:bugatti_chiron")
        for data in ("trv", "trvd:Владивосток", "trvc:Владивосток:1", "trvh", "ctr", "cmap", "cities"):
            c, m = self.cb(data)
            for o in m.out:
                if o[0] in ("photo", "editmedia"):
                    self.assertLessEqual(len(o[1]), 1024, data)
                elif o[0] != "delete":
                    self.assertLessEqual(len(str(o[1])), 4096, data)
        for key in ("travel", "contracts"):
            self.assertIsNotNone(_m("bot.media")._find(key), key)

    # ---------- корпорации ----------
    def _rich(self):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1000000000, level=10"))

    def test_corp_create_invite_accept_and_treasury(self):
        bob = self._second()
        self._rich()
        self.assertIn("без корпорации", texts(self.msg("corp")))
        self.assertIn("Формат", texts(self.msg("corpnew")))
        self.assertIn("Корпорация создана", texts(self.msg("corpnew", "Альфа Групп|Лучшие|🦅")))
        self.assertIn("Альфа Групп", texts(self.msg("corp")))
        m = T.Message("/corpinvite", self.user, reply_to=T.Message("x", bob))
        call(self.handler("message", "corpinvite"), m, db=self.db)
        self.assertIn("Приглашение отправлено", texts(m))
        owner = self.user
        self.user = bob
        c, m = self.cb("corpinv")
        self.assertIn("Альфа Групп", " ".join(b["text"] for o in m.out for b in (o[2] or [])))
        c, m = self.cb("corpiy:1")
        self.assertIn("Участников: 2", texts(m))
        self.assertIn("Внесено", texts(self.msg("corpdeposit", "200k")))
        c, m = self.cb("corpd:100000")
        self.assertIn("Казна", texts(m))
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT treasury FROM corporations").fetchone()[0]), 300_000)
        c, m = self.cb("corpu")
        self.assertIn("Улучшить корпорацию", texts(m))
        c, m = self.cb("corpuok")
        self.assertTrue(c.alerts[0][1])                                          # участник не может улучшать
        self.user = owner
        for data in ("corpm", "corpdep", "corpb", "corpq", "corplog", "corpr", "corpt:treasury", "corpt:members", "corpu"):
            c, m = self.cb(data)
            self.assertFalse(c.alerts and c.alerts[0][1], data)
        c, m = self.cb("corpbb:Ларёк")
        self.assertIn("Ларёк", texts(m))
        c, m = self.cb("corpleaveok")
        self.assertIn("Президент не может", c.alerts[0][0])                         # президент выйти не может
        self.assertIn("Покинуть", texts(self.cb("corpleave")[1]))

    def test_corp_requests_roles_leave_and_disband(self):
        bob = self._second()
        self._rich()
        self.msg("corpnew", "Бета Групп||🔥")
        owner = self.user
        self.user = bob
        self.assertIn("Заявка отправлена", texts(self.msg("corpjoin", "1 возьмите меня")))
        self.user = owner
        c, m = self.cb("corpr")
        self.assertIn("Заявки на вступление", texts(m))
        c, m = self.cb("corpry:1")
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT COUNT(*) FROM corp_members").fetchone()[0]), 2)
        self.assertIn("Должность изменена", texts(self.msg("corprole", "2 director")))
        self.assertIn("Описание обновлено", texts(self.msg("corpdesc", "Новое описание")))
        self.assertIn("Президентство передано", texts(self.msg("corppresident", "2")))
        c, m = self.cb("corpleaveok")
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT COUNT(*) FROM corp_members").fetchone()[0]), 1)
        self.user = bob
        self.assertIn("Распустить", texts(self.cb("corpdis")[1]))
        self.cb("corpdisok")
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT status FROM corporations").fetchone()[0]), "disbanded")

    def test_corp_admin_and_limits(self):
        self._rich()
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET first_name=? WHERE user_id=1", ("<" * 64,)))
        self.msg("corpnew", "Гамма Групп|" + "описание " * 30)
        for data in ("corp", "corpm", "corpb", "corpq", "corplog", "corpt:business", "corpdep", "corpinv"):
            c, m = self.cb(data)
            for o in m.out:
                if o[0] in ("photo", "editmedia"):
                    self.assertLessEqual(len(o[1]), 1024, data)
                elif o[0] != "delete":
                    self.assertLessEqual(len(str(o[1])), 4096, data)
        self.assertIn("Гамма Групп", texts(self.msg("acorpinfo", "1")))
        self.assertIn("распущена", texts(self.msg("acorpdisband", "1 нарушение правил")))
        self.assertIn("Формат", texts(self.msg("acorpdisband", "1")))
        self.user = FakeUser(9)
        self.db.tx_sync(players.ensure_user, 9, "x", "Икс")
        self.assertIn("Недостаточно прав", texts(self.msg("acorpinfo", "1")))
        self.assertIsNotNone(_m("bot.media")._find("corp"))

    # ---------- кредиты, VIP, кейсы ----------
    def test_credits_vip_and_cases_through_telegram(self):
        _m("bot.handlers.premium").OPEN_DELAY = 0
        inv = _m("game.inventory")
        self.db.tx_sync(_m("game.credits").seed_items)
        self.db.tx_sync(_m("game.cases").seed_items)
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=100000000 WHERE user_id=1"))
        self.db.tx_sync(inv.add_item, 1, "cert_gold", 5)
        self.assertIn("Кредиты: 0", texts(self.msg("credits")))
        c, m = self.cb("certx:cert_gold:all")
        self.assertIn("Кредиты: 500", texts(m))
        self.assertIn("VIP-статусы", texts(self.msg("vipshop")))
        c, m = self.cb("vipb:1")
        self.assertIn("Бронзовый", texts(m))
        c, m = self.cb("vipok:1")
        self.assertIn("твой: <b>Бронзовый</b>", texts(m))
        c, m = self.cb("vipok:1")
        self.assertTrue(c.alerts[0][1])
        self.assertIn("Бронзовый", texts(self.msg("me")))
        self.assertIn("Кейсы", texts(self.msg("cases")))
        c, m = self.cb("case:bronze")
        self.assertIn("Шансы", texts(m))
        self.assertIn("35%", texts(m))
        self.cb("casebok:bronze")
        c, m = self.cb("case:bronze")
        data = [b["callback_data"] for o in m.out for b in (o[2] or []) if b["callback_data"].startswith("caseo:")]
        self.assertTrue(data)
        c, m = self.cb(data[0])
        self.assertIn("Выпало", texts(m))
        c, m = self.cb(data[0])
        self.assertTrue(c.alerts[0][1])                                         # та же кнопка второй раз
        self.assertIn("Мои награды", texts(self.cb("caseh")[1]))
        bob = self._second()
        msg = T.Message("/vipgift", self.user, reply_to=T.Message("x", bob))
        call(self.handler("message", "vipgift"), msg, db=self.db)
        self.assertIn("Передать", texts(msg))
        c, m = self.cb("vipg:2")
        self.assertIn("через сутки", c.alerts[0][0])

    def test_premium_admin_commands_screens_and_images(self):
        self.db.tx_sync(_m("game.credits").seed_items)
        self.db.tx_sync(_m("game.cases").seed_items)
        self._second()
        self.assertIn("+100", texts(self.msg("givecredit", "2 100 приз")))
        self.assertIn("-40", texts(self.msg("takecredit", "2 40")))
        self.assertIn("Алмазный", texts(self.msg("givevip", "2 алмазный")))
        self.assertIn("Формат", texts(self.msg("givevip", "2 9")))
        for data in ("cred", "vip", "cases", "case:mythic", "case:millionaire", "case:vip", "caseh"):
            c, m = self.cb(data)
            for o in m.out:
                if o[0] in ("photo", "editmedia"):
                    self.assertLessEqual(len(o[1]), 1024, data)
                elif o[0] != "delete":
                    self.assertLessEqual(len(str(o[1])), 4096, data)
        media = _m("bot.media")
        for cid in _m("game.data").CASES:
            self.assertIsNotNone(media._find(f"case_{cid}"), cid)
        for key in ("cases", "vip", "credits"):
            self.assertIsNotNone(media._find(key), key)
        self.user = FakeUser(9)
        self.db.tx_sync(players.ensure_user, 9, "x", "Икс")
        self.assertIn("Недостаточно прав", texts(self.msg("givecredit", "2 5")))

    # ---------- достижения, задания, сезоны ----------
    def test_progress_screens_and_season_commands(self):
        self.db.tx_sync(_m("game.credits").seed_items)
        self.db.tx_sync(_m("game.counters").bump, 1, "mined_total", 200)
        self.db.tx_sync(_m("game.counters").bump, 1, "mine_actions", 5)
        t = texts(self.msg("ach"))
        self.assertIn("Достижения", t)
        self.assertIn("Новые!", t)
        self.assertNotIn("Новые!", texts(self.msg("ach")))
        c, m = self.cb("achc:0")
        self.assertIn("Шахтёр", texts(m))
        self.assertIn("Задания", texts(self.msg("tasks")))
        c, m = self.cb("taskc:d_mine")
        self.assertIn("получено", texts(m))
        c, m = self.cb("taskc:d_mine")
        self.assertTrue(c.alerts[0][1])
        self.assertIn("сезон не идёт", texts(self.msg("season")))
        self.assertIn("Формат", texts(self.msg("seasonnew", "x")))
        self.assertIn("запущен", texts(self.msg("seasonnew", "Зима|7")))
        self.assertIn("Зима", texts(self.msg("season")))
        self.assertIn("Сезон завершён", texts(self.msg("seasonend")))
        self.assertIn("Итоги сезона", texts(self.cb("seasonr:1")[1]))
        for data in ("ach", "achc:3", "tasks", "season"):
            c, m = self.cb(data)
            for o in m.out:
                if o[0] in ("photo", "editmedia"):
                    self.assertLessEqual(len(o[1]), 1024, data)
                elif o[0] != "delete":
                    self.assertLessEqual(len(str(o[1])), 4096, data)
        for key in ("ach", "tasks", "season"):
            self.assertIsNotNone(_m("bot.media")._find(key), key)
        self.user = FakeUser(9)
        self.db.tx_sync(players.ensure_user, 9, "x", "Икс")
        self.assertIn("Недостаточно прав", texts(self.msg("seasonnew", "Взлом|7")))

    # ---------- недвижимость и энергосети ----------
    def test_estate_and_grid_through_telegram(self):
        bob = self._second()
        inv = _m("game.inventory")
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=100000000"))
        self.assertIn("Недвижимость GURO", texts(self.msg("estate")))
        c, m = self.cb("astsh:estate:0")
        self.assertIn("Квартира в Казани", " ".join(b["text"] for o in m.out for b in (o[2] or [])))
        c, m = self.cb("astbuyok:flat_kzn")
        self.assertIn("Недвижимость", texts(m))
        self.assertIn("Доход", texts(m))
        self.db.tx_sync(inv.add_item, 1, "electricity", 5000)
        self.assertIn("ещё не куплена", texts(self.msg("grid")))
        self.cb("astbuyok:grid_msk")
        c, m = self.cb("grid")
        self.assertIn("Комиссия: 10%", texts(m))
        gid = self.db.read_sync(lambda c: c.execute("SELECT id FROM assets WHERE type_id='grid_msk'").fetchone()[0])
        c, m = self.cb(f"asta:{gid}")
        self.assertIn("Энергосеть", texts(m))
        c, m = self.cb(f"gfee:{gid}:20")
        self.assertIn("Комиссия: 20%", texts(m))
        self.assertIn("Продано 1000", texts(self.msg("gridsell", "1000")))
        self.user = bob
        self.db.tx_sync(inv.add_item, 2, "electricity", 2000)
        c, m = self.cb("gsell:2000")
        self.assertIn("комиссия сети", texts(m))
        c, m = self.cb(f"gfee:{gid}:0")
        self.assertTrue(c.alerts[0][1])                                        # чужая сеть
        self.assertIn("мощность", texts(self.msg("gridsell", "999999")))
        self.assertIn("Формат", texts(self.msg("gridsell")))
        self.assertIn("Энергосети GURO", texts(self.cb("gmap")[1]))
        for data in ("est", "grid", "gmap", "astmk:estate:0", "astt:island_lagoon", "eng"):
            c, m = self.cb(data)
            for o in m.out:
                if o[0] in ("photo", "editmedia"):
                    self.assertLessEqual(len(o[1]), 1024, data)
                elif o[0] != "delete":
                    self.assertLessEqual(len(str(o[1])), 4096, data)
        media = _m("bot.media")
        for row in _m("game.data").ASSET_TYPES:
            self.assertIsNotNone(media._find(f"asset_{row[0]}"), row[0])
        for key in ("estate", "grid"):
            self.assertIsNotNone(media._find(key), key)

    # ---------- музей и корпоративные соревнования ----------
    def test_museum_and_collection_claim(self):
        self.db.tx_sync(_m("game.credits").seed_items)
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=10000000"))
        self.assertIn("Пока пусто", texts(self.msg("museum")))
        for model in ("lada_granta", "lada_vesta", "kia_rio", "hyundai_solaris", "vw_polo"):
            self.cb(f"carbuyok:{model}")
        c, m = self.cb("mset")
        self.assertIn("5/5", texts(m))
        c, m = self.cb("msetc:starter_cars")
        self.assertIn("получено", texts(m))
        c, m = self.cb("msetc:starter_cars")
        self.assertTrue(c.alerts[0][1])
        self.assertIn("Музей", texts(self.msg("museum", "1")))
        self.assertIn("собрано коллекций: 1", texts(self.cb("museum")[1]))
        self.assertIsNotNone(_m("bot.media")._find("museum"))

    def test_corp_event_commands(self):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=100000000, level=10"))
        self.assertIn("создано", texts(self.msg("corpeventnew", "Битва корпораций|mined_total|24|Кто добудет больше")))
        self.assertIn("только деньгами", texts(self.msg("eventreward", "1 1 item res_gold 5")))
        self.assertIn("Награда добавлена", texts(self.msg("eventreward", "1 1 money 500000")))
        self.msg("eventstart", "1")
        c, m = self.cb("evc:1")
        self.assertIn("Соревнование корпораций", texts(m))
        c, m = self.cb("evj:1")
        self.assertIn("вступи в корпорацию", c.alerts[0][0])
        self.msg("corpnew", "Альфа Групп")
        self.cb("evj:1")
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT corp_id FROM event_participants").fetchone()[0]), 1)

    # ---------- филиалы ----------
    def test_branches_through_telegram(self):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1000000 WHERE user_id=1"))
        c, m = self.cb("buy:Ларёк")
        self.assertIn("Филиал: Москва (+0%", texts(m))
        self.cb("buyok:Ларёк")
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET city='Новосибирск' WHERE user_id=1"))
        self.assertIn("+15%", texts(self.msg("business")))
        c, m = self.cb("branches")
        self.assertIn("Выбери предприятие", texts(m))
        c, m = self.cb("bmove:1")
        self.assertIn("Перенести Ларёк", texts(m))
        c, m = self.cb("bmoveok:1")
        self.assertIn("Филиал перенесён", texts(m))
        self.assertIn("Новосибирск ×1 (+15%)", texts(self.msg("business")))
        c, m = self.cb("bmoveok:1")
        self.assertTrue(c.alerts[0][1])
        self.assertIn("бизнес +15%", texts(self.cb("cities")[1]))
        for data in ("cities", "branches", "business"):
            c, m = self.cb(data)
            for o in m.out:
                if o[0] in ("photo", "editmedia"):
                    self.assertLessEqual(len(o[1]), 1024, data)

    def test_admin_only_for_admins(self):
        self.user = FakeUser(5)
        self.db.tx_sync(players.ensure_user, 5, "x", "Обычный")
        self.msg("grant", None)
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT balance FROM users WHERE user_id=5").fetchone()[0]), 1000)


if __name__ == "__main__":
    unittest.main()
