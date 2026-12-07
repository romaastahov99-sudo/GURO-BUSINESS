"""Тесты ядра (stdlib unittest, без aiogram). Запуск: python -m unittest discover -s tests -v"""
import os
import random
import sqlite3
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from guro_db_package import Database
from guro_db_migrations import LATEST, MIGRATIONS, get_version, migrate
from guro_errors import GameError
from guro_fmt import esc, money
import guro_game_admin as admin
import guro_game_bank as bank
import guro_game_businesses as businesses
import guro_game_cities as cities
import guro_game_counters as counters
import guro_game_inventory as inventory
import guro_game_levels as levels
import guro_game_mining as mining
import guro_game_players as players
import guro_game_progression as progression
import guro_game_rewards as rewards
import guro_game_stats as stats
from guro_game_data import BUSINESSES, COOLDOWN

OLD_SCHEMA = MIGRATIONS[0][2]  # точная схема версии 0.3


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "t.db")
        self.backups = os.path.join(self.tmp.name, "backups")
        migrate(self.path, self.backups)
        self.db = Database(self.path)
        self.db.open()

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def user(self, uid=1, name="A"):
        self.db.tx_sync(players.ensure_user, uid, "u", name)
        return uid

    def row(self, uid):
        return self.db.read_sync(lambda c: c.execute("SELECT * FROM users WHERE user_id=?", (uid,)).fetchone())


class TestMigration(unittest.TestCase):
    def test_legacy_db_keeps_all_data_and_gets_backup(self):
        with tempfile.TemporaryDirectory() as d:
            path, bdir = os.path.join(d, "old.db"), os.path.join(d, "bk")
            c = sqlite3.connect(path)
            c.executescript(OLD_SCHEMA)
            c.execute("INSERT INTO users(user_id,username,first_name,balance,bank,xp,level,city,last_mine,last_daily,vip,created_at)"
                      " VALUES(7,'x','Вася',4242,900,1234,3,'Казань',5,'2026-01-01',1,'2026-01-01T00:00:00')")
            c.execute("INSERT INTO inventory VALUES(7,'Золото',9)")
            c.execute("INSERT INTO businesses(user_id,name,level,last_claim) VALUES(7,'Завод',2,111)")
            c.commit(); c.close()
            self.assertEqual(migrate(path, bdir), LATEST)
            self.assertTrue(any(f.endswith(".db") for f in os.listdir(bdir)), "нет резервной копии")
            c = sqlite3.connect(path); c.row_factory = sqlite3.Row
            u = c.execute("SELECT * FROM users WHERE user_id=7").fetchone()
            self.assertEqual((u["balance"], u["bank"], u["xp"], u["level"], u["city"], u["vip"]), (4242, 900, 1234, 3, "Казань", 1))
            self.assertEqual(c.execute("SELECT amount FROM inventory WHERE user_id=7").fetchone()[0], 9)
            b = c.execute("SELECT name,level,last_claim FROM businesses WHERE user_id=7").fetchone()
            self.assertEqual(tuple(b), ("Завод", 2, 111))
            c.close()
            # повторный запуск ничего не меняет и новых копий не делает
            n = len(os.listdir(bdir))
            self.assertEqual(migrate(path, bdir), LATEST)
            self.assertEqual(len(os.listdir(bdir)), n)

    def test_fresh_db_no_backup(self):
        with tempfile.TemporaryDirectory() as d:
            path, bdir = os.path.join(d, "n.db"), os.path.join(d, "bk")
            self.assertEqual(migrate(path, bdir), LATEST)
            self.assertFalse(os.path.exists(bdir))

    def test_db_rejects_negative_values(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "n.db"); migrate(path, d)
            c = sqlite3.connect(path)
            c.execute("INSERT INTO users(user_id,created_at) VALUES(1,'x')")
            with self.assertRaises(sqlite3.DatabaseError):
                c.execute("UPDATE users SET balance=-1 WHERE user_id=1")


class TestPlayers(Base):
    def test_no_duplicates_and_name_update(self):
        self.assertTrue(self.db.tx_sync(players.ensure_user, 5, "a", "Имя"))
        self.assertFalse(self.db.tx_sync(players.ensure_user, 5, "b", "Новое"))
        self.assertEqual(self.row(5)["first_name"], "Новое")
        self.assertEqual(self.row(5)["balance"], 1000)

    def test_referral_only_for_new_and_real_inviter(self):
        a, b = self.user(1), self.user(2)
        self.assertFalse(self.db.tx_sync(players.apply_referral, b, b))
        self.assertFalse(self.db.tx_sync(players.apply_referral, b, 999))
        self.assertTrue(self.db.tx_sync(players.apply_referral, b, a))
        self.assertEqual((self.row(a)["balance"], self.row(b)["balance"]), (1500, 1250))

    def test_levels(self):
        u = self.user()
        self.db.tx_sync(progression.add_xp, u, 1200)
        self.assertEqual((self.row(u)["xp"], self.row(u)["level"]), (1200, 2))


class TestEconomy(Base):
    def test_buy_without_money_changes_nothing(self):
        u = self.user()
        with self.assertRaises(GameError):
            self.db.tx_sync(businesses.buy, u, "Завод")
        self.assertEqual(self.row(u)["balance"], 1000)
        self.assertEqual(len(self.db.read_sync(businesses.owned, u)), 0)

    def test_buy_two_and_summary(self):
        u = self.user()
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=10000 WHERE user_id=?", (u,)))
        self.db.tx_sync(businesses.buy, u, "Ларёк")
        self.db.tx_sync(businesses.buy, u, "Ларёк")
        self.db.tx_sync(businesses.buy, u, "Магазин")
        self.assertEqual(self.row(u)["balance"], 10000 - 1500 * 2 - 7000)
        s = {g["name"]: g for g in self.db.read_sync(businesses.summary, u)}
        self.assertEqual(s["Ларёк"]["count"], 2)
        self.assertEqual(s["Ларёк"]["per_hour"], 360)
        self.assertEqual(s["Магазин"]["count"], 1)

    def test_collect_pays_once(self):
        u = self.user()
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=2000 WHERE user_id=?", (u,)))
        self.db.tx_sync(businesses.buy, u, "Ларёк")
        t0 = self.db.read_sync(lambda c: c.execute("SELECT last_claim FROM businesses").fetchone()[0])
        before = self.row(u)["balance"]
        self.assertEqual(self.db.tx_sync(businesses.collect, u, t0 + 3 * 3600 + 5), 180 * 3)
        self.assertEqual(self.db.tx_sync(businesses.collect, u, t0 + 3 * 3600 + 5), 0)
        self.assertEqual(self.row(u)["balance"], before + 540)

    def test_collect_cap_keeps_backlog(self):
        u = self.user()
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=2000 WHERE user_id=?", (u,)))
        self.db.tx_sync(businesses.buy, u, "Ларёк")
        t0 = self.db.read_sync(lambda c: c.execute("SELECT last_claim FROM businesses").fetchone()[0])
        self.assertEqual(self.db.tx_sync(businesses.collect, u, t0 + 30 * 3600), 180 * 24)
        self.assertEqual(self.db.tx_sync(businesses.collect, u, t0 + 30 * 3600), 180 * 6)

    def test_unknown_business_does_not_crash_collect(self):
        u = self.user()
        self.db.tx_sync(lambda c: c.execute("INSERT INTO businesses(user_id,name,last_claim) VALUES(?,?,0)", (u, "Устарело")))
        self.assertEqual(self.db.tx_sync(businesses.collect, u, 10 ** 9), 0)

    def test_bank_cannot_create_money(self):
        u = self.user()
        with self.assertRaises(GameError):
            self.db.tx_sync(bank.deposit, u, 5000)
        with self.assertRaises(GameError):
            self.db.tx_sync(bank.withdraw, u, 500)
        self.db.tx_sync(bank.deposit, u, 500)
        self.db.tx_sync(bank.withdraw, u, 500)
        r = self.row(u)
        self.assertEqual((r["balance"], r["bank"]), (1000, 0))

    def test_city_cost_and_same_city(self):
        u = self.user()
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=3000 WHERE user_id=?", (u,)))
        self.db.tx_sync(cities.move, u, "Казань")
        self.assertEqual(self.row(u)["balance"], 500)
        with self.assertRaises(GameError):
            self.db.tx_sync(cities.move, u, "Казань")
        self.assertEqual(self.row(u)["balance"], 500)

    def test_sell_ores(self):
        u = self.user()
        with self.assertRaises(GameError):
            self.db.tx_sync(inventory.sell_ores, u)
        self.db.tx_sync(inventory.add_item, u, "Уголь", 10)
        self.db.tx_sync(inventory.add_item, u, "Алмаз", 2)
        total, _ = self.db.tx_sync(inventory.sell_ores, u)
        self.assertEqual(total, 10 * 8 + 2 * 250)
        self.assertEqual(self.row(u)["balance"], 1000 + total)
        with self.assertRaises(GameError):
            self.db.tx_sync(inventory.sell_ores, u)

    def test_ledger_matches_balance(self):
        u = self.user()
        self.db.tx_sync(bank.deposit, u, 500)
        self.db.tx_sync(rewards.claim_daily, u, "2026-12-07")
        s = self.db.read_sync(lambda c: c.execute("SELECT SUM(delta) FROM ledger WHERE user_id=?", (u,)).fetchone()[0])
        r = self.row(u)
        self.assertEqual(1000 + s, r["balance"] + r["bank"])


class TestAntiDuplicate(Base):
    def test_mine_cooldown(self):
        u = self.user()
        rng = random.Random(1)
        self.db.tx_sync(mining.mine, u, rng, 1000)
        with self.assertRaises(GameError):
            self.db.tx_sync(mining.mine, u, rng, 1000 + COOLDOWN - 1)
        self.db.tx_sync(mining.mine, u, rng, 1000 + COOLDOWN)
        self.assertEqual(self.row(u)["xp"], 40)
        self.assertEqual(self.db.read_sync(counters.all_stats, u)["mine_actions"], 2)

    def test_daily_once_per_day(self):
        u = self.user()
        self.assertEqual(self.db.tx_sync(rewards.claim_daily, u, "2026-12-07"), 550)
        with self.assertRaises(GameError):
            self.db.tx_sync(rewards.claim_daily, u, "2026-12-07")
        self.assertEqual(self.db.tx_sync(rewards.claim_daily, u, "2026-12-08"), 550)

    def test_race_daily(self):
        u = self.user()
        results = []
        barrier = threading.Barrier(16)

        def w():
            barrier.wait()
            try:
                results.append(self.db.tx_sync(rewards.claim_daily, u, "2026-12-07"))
            except GameError:
                results.append(None)
        ts = [threading.Thread(target=w) for _ in range(16)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len([r for r in results if r]), 1)
        self.assertEqual(self.row(u)["balance"], 1550)

    def test_race_buy_only_once_affordable(self):
        u = self.user()  # 1000 G, ларёк 1500 -> не купить вообще
        results = []
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1500 WHERE user_id=?", (u,)))
        barrier = threading.Barrier(12)

        def w():
            barrier.wait()
            try:
                results.append(self.db.tx_sync(businesses.buy, u, "Ларёк"))
            except GameError:
                results.append(None)
        ts = [threading.Thread(target=w) for _ in range(12)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len([r for r in results if r]), 1)
        self.assertEqual(self.row(u)["balance"], 0)
        self.assertEqual(len(self.db.read_sync(businesses.owned, u)), 1)

    def test_race_collect_and_sell(self):
        u = self.user()
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=2000 WHERE user_id=?", (u,)))
        self.db.tx_sync(businesses.buy, u, "Ларёк")
        self.db.tx_sync(inventory.add_item, u, "Золото", 4)
        t0 = self.db.read_sync(lambda c: c.execute("SELECT last_claim FROM businesses").fetchone()[0])
        base = self.row(u)["balance"]
        barrier = threading.Barrier(10)

        def w():
            barrier.wait()
            try:
                self.db.tx_sync(businesses.collect, u, t0 + 2 * 3600)
            except GameError:
                pass
            try:
                self.db.tx_sync(inventory.sell_ores, u)
            except GameError:
                pass
        ts = [threading.Thread(target=w) for _ in range(10)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(self.row(u)["balance"], base + 360 + 4 * 75)


class TestProgression(Base):
    def test_curve_is_increasing_and_consistent(self):
        prev = 0
        for n in range(2, 60):
            need = levels.xp_for_level(n) - levels.xp_for_level(n - 1)
            self.assertGreater(need, prev)
            prev = need
            self.assertEqual(levels.level_for_xp(levels.xp_for_level(n)), n)
            self.assertEqual(levels.level_for_xp(levels.xp_for_level(n) - 1), n - 1)

    def test_levelup_reward_and_event(self):
        u = self.user()
        ev = []
        self.db.tx_sync(progression.add_xp, u, 500, ev)
        self.assertEqual((ev[0].old, ev[0].new, ev[0].reward), (1, 2, 200))
        self.assertEqual(self.row(u)["balance"], 1200)

    def test_level_never_decreases(self):
        u = self.user()
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET xp=1200, level=3 WHERE user_id=?", (u,)))
        self.db.tx_sync(progression.add_xp, u, 10)
        self.assertEqual(self.row(u)["level"], 3)
        cur, nxt, frac = levels.progress(1210, 3)
        self.assertTrue(0.0 <= frac <= 1.0)

    def test_titles(self):
        self.assertEqual(levels.title_for_level(1), "Новичок")
        self.assertEqual(levels.title_for_level(8), "Бизнесмен")
        self.assertEqual(levels.title_for_level(99), "Император бизнеса")

    def test_actions_give_xp_and_stats(self):
        u = self.user()
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=2000 WHERE user_id=?", (u,)))
        self.db.tx_sync(businesses.buy, u, "Ларёк")
        self.assertEqual(self.row(u)["xp"], 15)
        st = self.db.read_sync(counters.all_stats, u)
        self.assertEqual(st["business_bought"], 1)

    def test_profile_and_rankings(self):
        a, b = self.user(1, "A"), self.user(2, "B")
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=5000 WHERE user_id=?", (b,)))
        self.db.tx_sync(mining.mine, a, random.Random(3), 1000)
        p = self.db.read_sync(players.profile, a)
        self.assertEqual(p["rank_money"], 2)
        self.assertEqual(self.db.read_sync(stats.rank_of, b, "money"), 1)
        self.assertEqual(self.db.read_sync(stats.rank_of, a, "mined"), 1)
        for kind in stats.KINDS:
            self.assertEqual(len(self.db.read_sync(stats.top, kind, 10)), 2)
        self.assertEqual(p["net_worth"], 1000)


class TestAdmin(Base):
    def test_grant_clamps_and_audits(self):
        u = self.user()
        self.assertEqual(self.db.tx_sync(admin.grant, 99, u, 500), 500)
        self.assertEqual(self.db.tx_sync(admin.grant, 99, u, -10 ** 6), -1500)
        self.assertEqual(self.row(u)["balance"], 0)
        with self.assertRaises(GameError):
            self.db.tx_sync(admin.grant, 99, 12345, 10)
        n = self.db.read_sync(lambda c: c.execute("SELECT COUNT(*) FROM audit").fetchone()[0])
        self.assertEqual(n, 2)

    def test_vip_and_ore(self):
        u = self.user()
        self.db.tx_sync(admin.set_vip, 99, u)
        self.assertEqual(self.row(u)["vip"], 1)
        self.db.tx_sync(admin.give_ore, 99, u, "Железо", 5)
        self.assertEqual(self.db.tx_sync(admin.give_ore, 99, u, "Железо", -50), -5)
        with self.assertRaises(GameError):
            self.db.tx_sync(admin.give_ore, 99, u, "Мусор", 1)


class TestFmt(unittest.TestCase):
    def test_money_and_escape(self):
        self.assertEqual(money(1234567), "1 234 567 G")
        self.assertEqual(esc("<b>Вася</b> & Ко"), "&lt;b&gt;Вася&lt;/b&gt; &amp; Ко")


if __name__ == "__main__":
    unittest.main()
