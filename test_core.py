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
from guro_fmt import clip, esc, gshort, money, short
import guro_game_admin as admin
import guro_game_bank as bank
import guro_game_businesses as businesses
import guro_game_cities as cities
import guro_game_counters as counters
import guro_game_deposits as deposits
import guro_game_inventory as inventory
import guro_game_levels as levels
import guro_game_loans as loans
import guro_game_mining as mining
import guro_game_players as players
import guro_game_progression as progression
import guro_game_rewards as rewards
import guro_game_stats as stats
from guro_game_data import BUSINESSES, COOLDOWN, DEPOSIT_KINDS, LOAN_DAYS, LOAN_RATE_PCT, MAX_OPEN_DEPOSITS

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


class TestBankProducts(Base):
    def fund(self, u, cash=0, account=0, level=None):
        self.db.tx_sync(lambda c: c.execute(
            "UPDATE users SET balance=?, bank=?, level=COALESCE(?, level) WHERE user_id=?", (cash, account, level, u)))

    def test_deposit_matures_once_with_interest(self):
        u = self.user(); self.fund(u, 0, 10000)
        dep = self.db.tx_sync(deposits.open_deposit, u, "d3", 10000, 1000)
        self.assertEqual(self.row(u)["bank"], 0)
        self.assertEqual(self.db.tx_sync(deposits.settle, u, 1000 + 72 * 3600 - 1), [])
        notes = self.db.tx_sync(deposits.settle, u, 1000 + 72 * 3600)
        self.assertEqual(len(notes), 1)
        self.assertEqual(self.row(u)["bank"], 10800)  # +8 %
        self.assertEqual(self.db.tx_sync(deposits.settle, u, 10 ** 9), [])
        self.assertEqual(self.row(u)["bank"], 10800)
        self.assertEqual(self.db.read_sync(counters.all_stats, u)["interest_earned"], 800)

    def test_deposit_rules(self):
        u = self.user(); self.fund(u, 0, 100000)
        with self.assertRaises(GameError):
            self.db.tx_sync(deposits.open_deposit, u, "d7", 1000, 0)       # меньше минимума
        with self.assertRaises(GameError):
            self.db.tx_sync(deposits.open_deposit, u, "d1", 10 ** 9, 0)    # больше счёта/лимита
        with self.assertRaises(GameError):
            self.db.tx_sync(deposits.open_deposit, u, "нет", 1000, 0)
        for _ in range(MAX_OPEN_DEPOSITS):
            self.db.tx_sync(deposits.open_deposit, u, "d1", 1000, 0)
        with self.assertRaises(GameError):
            self.db.tx_sync(deposits.open_deposit, u, "d1", 1000, 0)

    def test_early_close_loses_interest_and_pays_fee(self):
        u = self.user(); self.fund(u, 0, 20000)
        dep = self.db.tx_sync(deposits.open_deposit, u, "d7", 20000, 0)
        self.assertEqual(self.db.tx_sync(deposits.close_early, u, dep, 100), 19000)
        self.assertEqual(self.row(u)["bank"], 19000)
        with self.assertRaises(GameError):
            self.db.tx_sync(deposits.close_early, u, dep, 100)
        self.assertEqual(self.db.tx_sync(deposits.settle, u, 10 ** 9), [])

    def test_other_player_cannot_close_my_deposit(self):
        a, b = self.user(1), self.user(2); self.fund(a, 0, 5000)
        dep = self.db.tx_sync(deposits.open_deposit, a, "d1", 5000, 0)
        with self.assertRaises(GameError):
            self.db.tx_sync(deposits.close_early, b, dep, 1)

    def test_loan_rules_and_repay(self):
        u = self.user()
        with self.assertRaises(GameError):
            self.db.tx_sync(loans.take, u, 1000, 0)               # уровень 1
        self.fund(u, 0, 0, level=5)
        with self.assertRaises(GameError):
            self.db.tx_sync(loans.take, u, 25000, 0)              # выше лимита 10 000
        self.db.tx_sync(loans.take, u, 5000, 0)
        self.assertEqual(self.row(u)["balance"], 5000)
        with self.assertRaises(GameError):
            self.db.tx_sync(loans.take, u, 1000, 0)               # уже есть кредит
        with self.assertRaises(GameError):
            self.db.tx_sync(loans.repay, u)                       # нет денег на 5500
        self.fund(u, 5500, 0)
        self.assertEqual(self.db.tx_sync(loans.repay, u), 5500)
        self.assertEqual(self.row(u)["balance"], 0)
        self.db.tx_sync(loans.take, u, 1000, 10)                  # после погашения можно снова
        self.assertEqual(len(self.db.read_sync(loans.history, u)), 2)

    def test_overdue_penalty_and_autopay(self):
        u = self.user(); self.fund(u, 0, 0, level=5)
        self.db.tx_sync(loans.take, u, 5000, 0)
        due_t = LOAN_DAYS * 86400
        self.assertEqual(self.db.tx_sync(loans.settle, u, due_t - 1), [])
        self.fund(u, 2000, 1000)
        notes = self.db.tx_sync(loans.settle, u, due_t + 1)
        self.assertTrue(notes)
        r = self.row(u)
        self.assertEqual((r["balance"], r["bank"]), (0, 0))      # всё списано, в минус не уходим
        loan = self.db.read_sync(loans.active_loan, u)
        self.assertEqual(loan["status"], "overdue")
        self.assertEqual(loans.amount_due(loan), 5000 + 500 + 250 - 3000)
        with self.assertRaises(GameError):
            self.db.tx_sync(loans.take, u, 1000, due_t + 5)       # просрочка блокирует новые кредиты
        self.fund(u, 5000, 0)
        self.db.tx_sync(loans.settle, u, due_t + 100)             # поступили деньги — долг закрыт
        self.assertIsNone(self.db.read_sync(loans.active_loan, u))
        self.assertEqual(self.row(u)["balance"], 5000 - 2750)

    def test_no_loan_arbitrage_invariant(self):
        # кредит дороже любого вклада, срок которого не длиннее срока кредита
        for spec in DEPOSIT_KINDS.values():
            if spec["hours"] <= LOAN_DAYS * 24:
                self.assertLess(spec["rate_pct"], LOAN_RATE_PCT)

    def test_race_double_take_and_close(self):
        u = self.user(); self.fund(u, 0, 5000, level=5)
        dep = self.db.tx_sync(deposits.open_deposit, u, "d1", 5000, 0)
        results, barrier = [], threading.Barrier(12)

        def w(kind):
            barrier.wait()
            try:
                if kind == "loan":
                    results.append(("loan", self.db.tx_sync(loans.take, u, 1000, 0)))
                else:
                    results.append(("close", self.db.tx_sync(deposits.close_early, u, dep, 1)))
            except GameError:
                pass
        ts = [threading.Thread(target=w, args=("loan" if i % 2 else "close",)) for i in range(12)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len([r for r in results if r[0] == "loan"]), 1)
        self.assertEqual(len([r for r in results if r[0] == "close"]), 1)
        self.assertEqual(self.row(u)["bank"], 4750)

    def test_random_operations_keep_ledger_consistent(self):
        u = self.user(); self.fund(u, 0, 0, level=10)
        base = 0
        # заранее фиксируем стартовое состояние как «ноль» для сверки журнала
        self.db.tx_sync(lambda c: c.execute("DELETE FROM ledger"))
        rnd = random.Random(7)
        t = 0
        for _ in range(300):
            t += rnd.randint(0, 100000)
            op = rnd.choice(["dep", "wd", "open", "close", "take", "repay", "settle", "daily"])
            try:
                if op == "dep":
                    self.db.tx_sync(bank.deposit, u, rnd.choice([500, 1000, 5000]))
                elif op == "wd":
                    self.db.tx_sync(bank.withdraw, u, rnd.choice([500, 1000]))
                elif op == "open":
                    self.db.tx_sync(deposits.open_deposit, u, rnd.choice(list(DEPOSIT_KINDS)), rnd.choice([1000, 5000, 20000]), t)
                elif op == "close":
                    ids = [d["id"] for d in self.db.read_sync(deposits.open_deposits, u)]
                    if ids:
                        self.db.tx_sync(deposits.close_early, u, rnd.choice(ids), t)
                elif op == "take":
                    self.db.tx_sync(loans.take, u, rnd.choice([1000, 5000]), t)
                elif op == "repay":
                    self.db.tx_sync(loans.repay, u)
                elif op == "settle":
                    self.db.tx_sync(bank.settle_all, u, t)
                else:
                    self.db.tx_sync(rewards.claim_daily, u, str(t))
            except GameError:
                pass
            r = self.row(u)
            self.assertGreaterEqual(r["balance"], 0)
            self.assertGreaterEqual(r["bank"], 0)
        total = self.db.read_sync(lambda c: c.execute("SELECT COALESCE(SUM(delta),0) FROM ledger WHERE user_id=?", (u,)).fetchone()[0])
        r = self.row(u)
        start = 0  # fund() обнулил балансы до записи в журнал
        self.assertEqual(total, r["balance"] + r["bank"] - start)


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
    def test_short_numbers(self):
        self.assertEqual(short(999), "999")
        self.assertEqual(short(1500), "1.5 тыс")
        self.assertEqual(short(999_950), "1 млн")
        self.assertEqual(short(2_300_000), "2.3 млн")
        self.assertEqual(short(-4_000_000_000), "-4 млрд")
        self.assertEqual(short(10 ** 18), "1000 квдрл")
        self.assertEqual(gshort(0), "0 G")
        self.assertEqual(clip("а" * 40, 10), "а" * 9 + "…")

    def test_money_and_escape(self):
        self.assertEqual(money(1234567), "1 234 567 G")
        self.assertEqual(esc("<b>Вася</b> & Ко"), "&lt;b&gt;Вася&lt;/b&gt; &amp; Ко")


if __name__ == "__main__":
    unittest.main()
