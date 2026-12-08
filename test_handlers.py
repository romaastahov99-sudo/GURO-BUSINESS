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
HANDLER_NAMES = ["admin", "start", "profile", "mine", "business", "cities", "bank", "inventory", "daily", "stats"]
ROUTERS = [_m("bot.handlers." + n).router for n in HANDLER_NAMES]
BAD_NAME = "<b>Хакер</b> & Ко"


class FakeUser:
    def __init__(self, uid, first_name=BAD_NAME):
        self.id, self.first_name, self.username, self.is_bot = uid, first_name, "u", False


class Settings:
    admin_ids = frozenset({1})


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
        self.user = FakeUser(1)
        self.db.tx_sync(players.ensure_user, 1, "u", BAD_NAME)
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
        m = T.Message("/" + command, self.user)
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
                    if b["callback_data"] not in seen and not b["callback_data"].startswith(("buyok:", "cityok:", "withdraw:", "deposit:", "depok:", "depcloseok:", "loanok:", "loanrepay", "withdrawall", "depositall")):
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

    def test_admin_only_for_admins(self):
        self.user = FakeUser(5)
        self.db.tx_sync(players.ensure_user, 5, "x", "Обычный")
        self.msg("grant", None)
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT balance FROM users WHERE user_id=5").fetchone()[0]), 1000)


if __name__ == "__main__":
    unittest.main()
