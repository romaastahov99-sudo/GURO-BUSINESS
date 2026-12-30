"""Тесты ядра (stdlib unittest, без aiogram). Запуск: python -m unittest discover -s tests -v"""
import gzip
import json
import os
import time
import random
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from guro_db_package import Database
import guro_db_backup as bk
import guro_db_migrations as mg
import guro_boot as boot_mod
from guro_config import Settings, load_settings
from guro_db_migrations import LATEST, MIGRATIONS, get_version, migrate
from guro_errors import GameError
from guro_fmt import clip, esc, gshort, money, short
import guro_game_antifraud as antifraud
import guro_game_corps as corps
import guro_game_achievements as achievements
import guro_game_seasons as seasons
import guro_game_cases as cases
import guro_game_museum as museum
import guro_game_grid as grid
from guro_game_data import ESTATE_CITY, GRIDS
from guro_game_data import BRANCH_BONUS, BUSINESSES
import guro_game_credits as credits
import guro_game_vip as vip
from guro_game_data import CASES, CASE_TOTAL, CERTIFICATES, VIP_LEVELS
import guro_game_cities as cities
import guro_game_contracts as contracts
import guro_game_travel as travel
import guro_game_assets as assets
import guro_game_auction as auction
import guro_game_market as market
import guro_game_reputation as reputation
import guro_game_cars as cars
import guro_game_events as events
import guro_game_hall as hall
import guro_game_news as news
import guro_game_transfers as transfers
import guro_game_bank as bank
import guro_game_businesses as businesses
import guro_game_catalog as catalog
import guro_game_cities as cities
import guro_game_counters as counters
import guro_game_deposits as deposits
import guro_game_inventory as inventory
import guro_game_levels as levels
import guro_game_loans as loans
import guro_game_mining as mining
import guro_game_penalties as penalties
import guro_game_players as players
import guro_game_progression as progression
import guro_game_rewards as rewards
import guro_game_settings as settings
import guro_game_stats as stats
import guro_admin_history as history
import guro_admin_perms as perms
import guro_admin_service as adm
import guro_game_economy as economy
from guro_game_data import CITIES, CITY_PRICES, CONTRACT_SEEDS, ASSET_TYPES, RECIPES, BUSINESSES, COOLDOWN, DEPOSIT_KINDS, LOAN_DAYS, LOAN_RATE_PCT, MAX_OPEN_DEPOSITS

OLD_SCHEMA = MIGRATIONS[0][2]  # точная схема версии 0.3


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "t.db")
        self.backups = os.path.join(self.tmp.name, "backups")
        migrate(self.path, self.backups)
        self.db = Database(self.path)
        self.db.open()
        perms.configure({99})
        self.db.tx_sync(catalog.seed)
        self.db.tx_sync(cars.seed)
        self.db.tx_sync(assets.seed)
        self.db.tx_sync(contracts.seed)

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
            self.assertEqual(tuple(c.execute("SELECT item,amount FROM inventory WHERE user_id=7").fetchone()), ("res_gold", 9))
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
        self.db.tx_sync(inventory.add_item, u, "res_coal", 10)
        self.db.tx_sync(inventory.add_item, u, "res_diamond", 2)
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
        self.db.tx_sync(inventory.add_item, u, "res_gold", 4)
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
        ledger0 = self.db.read_sync(lambda c: c.execute("SELECT COALESCE(SUM(delta),0) FROM ledger WHERE user_id=?", (u,)).fetchone()[0])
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
        self.assertEqual(total - ledger0, r["balance"] + r["bank"])  # fund() обнулил балансы
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])


class TestAdmin(Base):
    def setUp(self):
        super().setUp()
        self.u = self.user(1, "Игрок")
        self.mod = self.user(50, "Модер")
        self.adm_ = self.user(60, "Админ")
        self.db.tx_sync(perms.set_role, 99, 50, "moderator")
        self.db.tx_sync(perms.set_role, 99, 60, "admin")

    def log_count(self):
        return self.db.read_sync(lambda c: c.execute("SELECT COUNT(*) FROM admin_log").fetchone()[0])

    # --- права ---
    def test_permissions_server_side(self):
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.money_edit, 1, self.u, 100)          # обычный игрок
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.money_edit, 50, self.u, 100)         # модератор не правит деньги
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.give_item, 50, self.u, "res_coal", 1)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.server_stats, 1)
        self.assertEqual(self.db.tx_sync(adm.money_edit, 60, self.u, 100), 100)
        self.assertEqual(self.log_count(), 1)                        # одно действие в журнале

    def test_only_owner_manages_roles(self):
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.role_set, 60, self.u, "admin")
        self.db.tx_sync(adm.role_set, 99, self.u, "moderator")
        self.assertEqual(self.db.read_sync(perms.role_of, self.u), "moderator")
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.role_set, 99, 99, "admin")           # владельца менять нельзя
        self.db.tx_sync(adm.role_del, 99, self.u)
        self.assertIsNone(self.db.read_sync(perms.role_of, self.u))

    def test_cannot_punish_higher_or_equal_rank(self):
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.punish, 50, 60, "warn", None, "x")   # модератор -> админ
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.punish, 60, 99, "ban", 60, "x")      # админ -> владелец

    # --- деньги / предметы / vip ---
    def test_money_edit_clamps_and_logs(self):
        self.assertEqual(self.db.tx_sync(adm.money_edit, 99, self.u, 500, "тест"), 500)
        self.assertEqual(self.db.tx_sync(adm.money_edit, 99, self.u, -10 ** 6), -1500)
        self.assertEqual(self.row(self.u)["balance"], 0)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.money_edit, 99, 12345, 10)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.money_edit, 99, self.u, 0)
        row = self.db.read_sync(lambda c: c.execute("SELECT * FROM ledger WHERE reason LIKE 'admin_money%' ORDER BY id").fetchall())
        self.assertEqual([r["actor"] for r in row], ["admin:99", "admin:99"])
        self.assertTrue(all(r["op_id"] for r in row))

    def test_give_take_items_by_id_and_name(self):
        item, after = self.db.tx_sync(adm.give_item, 99, self.u, "res_iron", 5)
        self.assertEqual(after, 5)
        self.db.tx_sync(adm.give_item, 99, self.u, "Золото", 2)      # по названию
        item, taken = self.db.tx_sync(adm.take_item, 99, self.u, "res_iron", 50)
        self.assertEqual(taken, 5)                                    # нельзя уйти в минус
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.give_item, 99, self.u, "нет_такого", 1)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.take_item, 99, self.u, "res_iron", 1)
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_vip_and_level(self):
        self.db.tx_sync(adm.set_vip, 99, self.u, 1)
        self.assertEqual(self.row(self.u)["vip"], 1)
        self.db.tx_sync(adm.set_level, 99, self.u, 10)
        self.assertEqual((self.row(self.u)["level"], self.row(self.u)["xp"]), (10, levels.xp_for_level(10)))
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.set_level, 99, self.u, 0)

    # --- журналы append-only ---
    def test_journals_are_append_only(self):
        self.db.tx_sync(adm.money_edit, 99, self.u, 100)
        self.db.tx_sync(adm.give_item, 99, self.u, "res_coal", 1)
        self.db.tx_sync(adm.punish, 99, self.u, "warn", None, "тест")
        for sql in ("UPDATE ledger SET delta=1", "DELETE FROM ledger", "UPDATE item_journal SET delta=1",
                    "DELETE FROM item_journal", "UPDATE admin_log SET reason='x'", "DELETE FROM admin_log",
                    "DELETE FROM penalties"):
            with self.assertRaises(sqlite3.DatabaseError, msg=sql):
                self.db.tx_sync(lambda c, q=sql: c.execute(q))

    # --- наказания ---
    def test_ban_blocks_expires_and_unban(self):
        self.db.tx_sync(adm.punish, 99, self.u, "ban", 3600, "тест")
        self.assertIsNotNone(self.db.tx_sync(players.on_update, self.u, "u", "n")[1])
        self.assertIsNone(self.db.tx_sync(penalties.active_block, self.u, penalties.now() + 7200))   # истёк
        self.db.tx_sync(adm.punish, 99, self.u, "freeze", None, "навсегда")
        self.assertEqual(self.db.tx_sync(adm.unpunish, 99, self.u), 1)
        self.assertIsNone(self.db.tx_sync(players.on_update, self.u, "u", "n")[1])
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.punish, 99, self.u, "ban", 60, "—")     # причина обязательна
        self.db.tx_sync(adm.punish, 50, self.u, "warn", None, "мат")    # модератор может warn

    # --- подозрения ---
    def test_flags_big_gain_dedupe_and_review(self):
        self.db.tx_sync(lambda c: economy.add_money(c, self.u, 6_000_000, "sell_ores"))
        self.db.tx_sync(lambda c: economy.add_money(c, self.u, 6_000_000, "sell_ores"))
        flags = self.db.tx_sync(adm.flags_open, 99)
        self.assertEqual(len(flags), 1)                                  # дубль в 10 минут не плодится
        self.assertEqual(flags[0]["rule"], "big_gain")
        self.assertEqual(self.row(self.u)["balance"], 1000 + 12_000_000)  # автоматических наказаний нет
        self.db.tx_sync(adm.flag_resolve, 60, flags[0]["id"], "ok")
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.flag_resolve, 60, flags[0]["id"], "ok")  # повторно нельзя
        self.assertEqual(self.db.tx_sync(adm.flags_open, 99), [])

    def test_admin_grants_do_not_raise_flags(self):
        self.db.tx_sync(adm.money_edit, 99, self.u, 900_000_000)
        self.assertEqual(self.db.tx_sync(adm.flags_open, 99), [])

    def test_flag_freeze_action_freezes(self):
        self.db.tx_sync(lambda c: economy.add_money(c, self.u, 6_000_000, "daily_bonus"))
        fid = self.db.tx_sync(adm.flags_open, 99)[0]["id"]
        self.db.tx_sync(adm.flag_resolve, 99, fid, "freeze")
        self.assertIsNotNone(self.db.read_sync(penalties.active_block, self.u))
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.flag_resolve, 50, fid, "ok")

    # --- история ---
    def test_history_filters_periods_pagination(self):
        self.db.tx_sync(adm.money_edit, 99, self.u, 700, "бонус")
        self.db.tx_sync(adm.give_item, 99, self.u, "res_coal", 3)
        self.db.tx_sync(adm.punish, 99, self.u, "warn", None, "тест")
        rows, total = self.db.tx_sync(adm.player_history, 99, self.u, "all", "a", 0)
        kinds = {r["kind"] for r in rows}
        self.assertTrue({"money", "item", "admin", "pen"} <= kinds)
        money_row = [r for r in rows if r["kind"] == "money"][0]
        self.assertEqual(money_row["after"] - money_row["delta"], 1000)   # «было» → «стало»
        self.assertEqual(money_row["actor"], "admin:99")
        self.assertEqual(self.db.tx_sync(adm.player_history, 99, self.u, "money", "a", 0)[1], 1)
        self.assertEqual(self.db.tx_sync(adm.player_history, 99, self.u, "items", "d", 0)[1], 1)
        self.assertEqual(self.db.tx_sync(adm.player_history, 99, self.u, "susp", "a", 0)[1], 0)
        for i in range(10):
            self.db.tx_sync(adm.money_edit, 99, self.u, 1)
        page0, total = history.query(self.db._conn, self.u, "money", "a", 0)
        page1, _ = history.query(self.db._conn, self.u, "money", "a", 1)
        self.assertEqual((len(page0), len(page1), total), (8, 3, 11))
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.player_history, 1, self.u)

    # --- целостность ---
    def test_integrity_detects_tampering(self):
        self.db.tx_sync(adm.money_edit, 99, self.u, 100)
        self.assertEqual(self.db.tx_sync(adm.integrity, 99), [])
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=balance+777 WHERE user_id=?", (self.u,)))
        issues = self.db.tx_sync(adm.integrity, 99)
        self.assertTrue(any("balance" in i for i in issues))

    # --- подтверждения, снимки, сброс ---
    def test_confirmation_is_single_use_and_owned(self):
        token, preview = self.db.tx_sync(adm.request, 99, "set_balance", {"target": self.u, "value": 5000}, "тест")
        self.assertEqual(self.row(self.u)["balance"], 1000)             # пока не выполнено
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.confirm, 60, token)                     # чужой токен
        self.db.tx_sync(adm.confirm, 99, token)
        self.assertEqual(self.row(self.u)["balance"], 5000)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.confirm, 99, token)                     # повтор
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.request, 50, "set_balance", {"target": self.u, "value": 1}, "x")  # нет права

    def test_race_double_confirm(self):
        token, _ = self.db.tx_sync(adm.request, 99, "set_balance", {"target": self.u, "value": 0}, "x")
        ok = []
        barrier = threading.Barrier(8)

        def w():
            barrier.wait()
            try:
                self.db.tx_sync(adm.confirm, 99, token); ok.append(1)
            except GameError:
                pass
        ts = [threading.Thread(target=w) for _ in range(8)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len(ok), 1)

    def test_reset_and_restore_roundtrip(self):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=50000, bank=7000, level=4, xp=2000, vip=1, city='Казань' WHERE user_id=?", (self.u,)))
        self.db.tx_sync(inventory.add_item, self.u, "res_gold", 6)
        self.db.tx_sync(lambda c: c.execute("INSERT INTO businesses(user_id,name,level,last_claim) VALUES(?, 'Завод', 2, 5)", (self.u,)))
        token, preview = self.db.tx_sync(adm.request, 99, "reset", {"target": self.u}, "тест")
        self.assertIn("СБРОС", preview)
        self.db.tx_sync(adm.confirm, 99, token)
        r = self.row(self.u)
        self.assertEqual((r["balance"], r["bank"], r["level"], r["vip"], r["city"]), (1000, 0, 1, 0, "Москва"))
        self.assertEqual(self.db.read_sync(inventory.list_items, self.u), [])
        self.assertEqual(len(self.db.read_sync(businesses.owned, self.u)), 0)
        snaps = self.db.tx_sync(adm.snapshots_of, 99, self.u)
        self.assertTrue(snaps)
        first = snaps[-1]["id"]                                         # снимок «до сброса»
        token, _ = self.db.tx_sync(adm.request, 99, "restore", {"target": self.u, "snap": first}, "откат")
        self.db.tx_sync(adm.confirm, 99, token)
        r = self.row(self.u)
        self.assertEqual((r["balance"], r["bank"], r["level"], r["vip"], r["city"], r["xp"]), (50000, 7000, 4, 1, "Казань", 2000))
        self.assertEqual(self.db.read_sync(inventory.amount_of, self.u, "res_gold"), 6)
        self.assertEqual([b["name"] for b in self.db.read_sync(businesses.owned, self.u)], ["Завод"])
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.request, 60, "reset", {"target": self.u}, "x")   # у admin нет права reset

    # --- каталог и настройки ---
    def test_catalog_create_edit_disable_and_mining_skips(self):
        self.db.tx_sync(adm.item_create, 99, "gem_ruby", "Рубин", "gem", "legendary", 5_000_000, "Редкий камень")
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.item_create, 99, "gem_ruby", "Дубль", "gem", "rare", 1)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.item_create, 99, "Bad Id", "x", "gem", "rare", 1)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.item_create, 50, "gem_opal", "Опал", "gem", "rare", 1)   # модератору нельзя
        self.db.tx_sync(adm.give_item, 99, self.u, "gem_ruby", 1)
        self.db.tx_sync(adm.item_edit, 99, "gem_ruby", "value", "6000000")
        self.assertEqual(self.db.read_sync(catalog.get, "gem_ruby")["value"], 6_000_000)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.item_edit, 99, "gem_ruby", "rarity", "супер")
        # отключённый предмет не выпадает в шахте
        self.db.tx_sync(adm.item_edit, 99, "res_diamond", "enabled", "0")
        class Always:                                                   # «кубик» всегда выбирает самый редкий
            def random(self): return 0.999
            def randint(self, a, b): return a
        name, _ = self.db.tx_sync(mining.mine, self.u, Always(), 10 ** 6)
        self.assertNotEqual(name, "Алмаз")
        holders = self.db.read_sync(catalog.holders, "gem_ruby")
        self.assertEqual(holders[0]["user_id"], self.u)

    def test_settings_bounds_history_and_effect(self):
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.request, 99, "setting", {"key": "mine_cooldown", "value": 1}, "x")
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.request, 99, "setting", {"key": "нет", "value": 1}, "x")
        token, preview = self.db.tx_sync(adm.request, 99, "setting", {"key": "mine_cooldown", "value": 60}, "балансировка")
        self.assertIn("20 → 60", preview)
        self.db.tx_sync(adm.confirm, 99, token)
        rng = random.Random(1)
        self.db.tx_sync(mining.mine, self.u, rng, 1000)
        with self.assertRaises(GameError):
            self.db.tx_sync(mining.mine, self.u, rng, 1000 + 59)
        self.db.tx_sync(mining.mine, self.u, rng, 1000 + 60)
        hist = self.db.read_sync(settings.history)
        self.assertEqual((hist[0]["old_value"], hist[0]["new_value"]), ("20", "60"))
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.request, 50, "setting", {"key": "daily_base", "value": 1}, "x")

    def test_stats_and_errors(self):
        st = self.db.tx_sync(adm.server_stats, 60)
        self.assertGreaterEqual(st["players"], 3)
        self.db.tx_sync(adm.record_error, "Boom", "что-то сломалось")
        self.assertEqual(self.db.tx_sync(adm.errors_recent, 99)[0]["message"], "что-то сломалось")

    def test_find_players(self):
        self.assertEqual(self.db.tx_sync(adm.find_players, 99, "1")[0]["user_id"], 1)
        self.assertTrue(self.db.tx_sync(adm.find_players, 99, "игрок"))
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.find_players, 1, "игрок")


class TestTransfers(Base):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.user(1, "A"), self.user(2, "B")
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET level=5, balance=100000 WHERE user_id=1"))

    def test_money_transfer_fee_and_ledger(self):
        r = self.db.tx_sync(transfers.send_money, self.a, self.b, 1000)
        self.assertEqual((r["amount"], r["fee"]), (1000, 10))
        self.assertEqual((self.row(self.a)["balance"], self.row(self.b)["balance"]), (100000 - 1010, 2000))
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])
        hist = self.db.read_sync(transfers.history, self.b)
        self.assertEqual((hist[0]["from_id"], hist[0]["amount"]), (1, 1000))

    def test_rules(self):
        with self.assertRaises(GameError):
            self.db.tx_sync(transfers.send_money, self.a, self.a, 10)           # самому себе
        with self.assertRaises(GameError):
            self.db.tx_sync(transfers.send_money, self.a, 999, 10)              # нет получателя
        with self.assertRaises(GameError):
            self.db.tx_sync(transfers.send_money, self.a, self.b, 0)
        with self.assertRaises(GameError):
            self.db.tx_sync(transfers.send_money, self.b, self.a, 10)           # уровень 1
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET level=2 WHERE user_id=2"))
        with self.assertRaises(GameError):
            self.db.tx_sync(transfers.send_money, self.b, self.a, 5000)         # нет денег
        self.db.tx_sync(adm.punish, 99, self.b, "ban", 3600, "тест")
        with self.assertRaises(GameError):
            self.db.tx_sync(transfers.send_money, self.a, self.b, 10)           # получатель заблокирован
        self.assertEqual(self.row(self.a)["balance"], 100000)

    def test_daily_limit(self):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=10000000 WHERE user_id=1"))
        limit = transfers.daily_limit(5)
        self.db.tx_sync(transfers.send_money, self.a, self.b, limit - 1000, None, 1000)
        with self.assertRaises(GameError):
            self.db.tx_sync(transfers.send_money, self.a, self.b, 2000, None, 1001)
        self.db.tx_sync(transfers.send_money, self.a, self.b, 2000, None, 1000 + 86401)   # через сутки лимит свободен

    def test_idempotency_key(self):
        self.assertIsNotNone(self.db.tx_sync(transfers.send_money, self.a, self.b, 500, "pay:1:77"))
        self.assertIsNone(self.db.tx_sync(transfers.send_money, self.a, self.b, 500, "pay:1:77"))
        self.assertEqual(self.row(self.b)["balance"], 1500)

    def test_item_transfer(self):
        self.db.tx_sync(inventory.add_item, self.a, "res_gold", 5)
        r = self.db.tx_sync(transfers.send_item, self.a, self.b, "Золото", 3, "send:1:1")
        self.assertEqual(r["amount"], 3)
        self.assertEqual((self.db.read_sync(inventory.amount_of, self.a, "res_gold"), self.db.read_sync(inventory.amount_of, self.b, "res_gold")), (2, 3))
        self.assertIsNone(self.db.tx_sync(transfers.send_item, self.a, self.b, "Золото", 3, "send:1:1"))   # повтор
        with self.assertRaises(GameError):
            self.db.tx_sync(transfers.send_item, self.a, self.b, "res_gold", 10)
        self.db.tx_sync(adm.item_edit, 99, "res_gold", "tradable", "0")
        with self.assertRaises(GameError):
            self.db.tx_sync(transfers.send_item, self.a, self.b, "res_gold", 1)
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_flags_for_large_and_repeated(self):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=50000000, level=60 WHERE user_id=1"))
        self.db.tx_sync(transfers.send_money, self.a, self.b, 1_000_000)
        self.assertEqual(self.db.tx_sync(adm.flags_open, 99)[0]["rule"], "large_transfer")
        for i in range(10):
            self.db.tx_sync(transfers.send_money, self.a, self.b, 10)
        rules = {f["rule"] for f in self.db.tx_sync(adm.flags_open, 99)}
        self.assertIn("repeat_transfers", rules)

    def test_race_transfers_never_overdraw(self):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=5000 WHERE user_id=1"))
        ok, barrier = [], threading.Barrier(12)

        def w(i):
            barrier.wait()
            try:
                self.db.tx_sync(transfers.send_money, self.a, self.b, 1000, f"k{i}")
                ok.append(1)
            except GameError:
                pass
        ts = [threading.Thread(target=w, args=(i,)) for i in range(12)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len(ok), 4)                                   # 4 × 1010 ≤ 5000 < 5 × 1010
        self.assertEqual(self.row(self.a)["balance"], 5000 - 4 * 1010)
        self.assertEqual(self.row(self.b)["balance"], 1000 + 4000)


class TestAuction(Base):
    T0 = 1_000_000

    def setUp(self):
        super().setUp()
        self.s, self.b1, self.b2 = self.user(1, "Продавец"), self.user(2, "Покупатель1"), self.user(3, "Покупатель2")
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=100000"))
        self.db.tx_sync(inventory.add_item, self.s, "res_gold", 10)

    def total_money(self):
        users = self.db.read_sync(lambda c: c.execute("SELECT COALESCE(SUM(balance+bank),0) FROM users").fetchone()[0])
        held = self.db.read_sync(lambda c: c.execute("SELECT COALESCE(SUM(amount),0) FROM bids WHERE status='active'").fetchone()[0])
        return users + held

    def lot(self, **kw):
        args = dict(token="res_gold", qty=4, start=1000, hours=24, t=self.T0)
        args.update(kw)
        return self.db.tx_sync(lambda c: auction.create(c, self.s, **args))

    def bal(self, u):
        return self.row(u)["balance"]

    def test_escrow_blocks_reuse(self):
        aid = self.lot()
        self.assertEqual(self.db.read_sync(inventory.amount_of, self.s, "res_gold"), 6)
        self.db.tx_sync(inventory.sell_ores, self.s)                        # продаётся только остаток
        with self.assertRaises(GameError):
            self.db.tx_sync(transfers.send_item, self.s, self.b1, "res_gold", 1)
        with self.assertRaises(GameError):
            self.lot(qty=1)                                                 # больше нечего выставлять
        self.assertEqual(self.db.read_sync(auction.get, aid)["qty"], 4)

    def test_validation(self):
        for kw in (dict(hours=5), dict(start=0), dict(qty=0), dict(token="нет"), dict(buyout=500), dict(reserve=500),
                   dict(buyout=2000, reserve=3000)):
            with self.assertRaises(GameError, msg=str(kw)):
                self.lot(**kw)
        self.db.tx_sync(adm.item_edit, 99, "res_gold", "tradable", "0")
        with self.assertRaises(GameError):
            self.lot()

    def test_max_active_lots(self):
        self.db.tx_sync(inventory.add_item, self.s, "res_gold", 20)
        for _ in range(5):
            self.lot(qty=1)
        with self.assertRaises(GameError):
            self.lot(qty=1)

    def test_bidding_refunds_and_conservation(self):
        total0 = self.total_money()
        aid = self.lot()
        notes = []
        self.db.tx_sync(auction.bid, self.b1, aid, 1000, self.T0 + 10, notes)
        self.assertEqual(self.bal(self.b1), 99000)
        with self.assertRaises(GameError):
            self.db.tx_sync(auction.bid, self.b2, aid, 1000 + 49, self.T0 + 11)      # ниже шага (50)
        with self.assertRaises(GameError):
            self.db.tx_sync(auction.bid, self.s, aid, 5000, self.T0 + 11)            # продавец
        self.db.tx_sync(auction.bid, self.b2, aid, 1500, self.T0 + 20, notes)
        self.assertEqual((self.bal(self.b1), self.bal(self.b2)), (100000, 98500))    # перебитому вернули
        self.db.tx_sync(auction.bid, self.b2, aid, 2000, self.T0 + 30)               # повышение своей ставки
        self.assertEqual(self.bal(self.b2), 98000)
        self.assertEqual(self.total_money(), total0)
        self.assertTrue(any(uid == self.b1 and "перебили" in text for uid, text in notes))
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_sale_pays_once_with_fee(self):
        aid = self.lot()
        self.db.tx_sync(auction.bid, self.b1, aid, 10000, self.T0 + 10)
        end = self.T0 + 24 * 3600
        self.assertEqual(self.db.tx_sync(auction.settle_due, end - 1), [])
        notes = self.db.tx_sync(auction.settle_due, end)
        self.assertEqual(len(notes), 4)                                           # 2 итоговых + 2 приглашения оценить сделку
        self.assertEqual(self.db.tx_sync(auction.settle_due, end + 5), [])            # повторно — ничего
        a = self.db.read_sync(auction.get, aid)
        self.assertEqual((a["status"], a["final_price"], a["fee"], a["winner_id"]), ("sold", 10000, 500, self.b1))
        self.assertEqual((self.bal(self.s), self.bal(self.b1)), (100000 + 9500, 90000))
        self.assertEqual(self.db.read_sync(inventory.amount_of, self.b1, "res_gold"), 4)
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_antisnipe_extends(self):
        aid = self.lot()
        end = self.T0 + 24 * 3600
        self.db.tx_sync(auction.bid, self.b1, aid, 1000, end - 60)
        self.assertEqual(self.db.read_sync(auction.get, aid)["ends_at"], end - 60 + 120)
        self.assertEqual(self.db.tx_sync(auction.settle_due, end + 1), [])            # ещё идёт
        self.assertTrue(self.db.tx_sync(auction.settle_due, end + 61))

    def test_late_bid_rejected_after_end(self):
        aid = self.lot()
        with self.assertRaises(GameError):
            self.db.tx_sync(auction.bid, self.b1, aid, 1000, self.T0 + 24 * 3600)

    def test_cancel_bid_rules(self):
        aid = self.lot()
        self.db.tx_sync(auction.bid, self.b1, aid, 1000, self.T0 + 10)
        with self.assertRaises(GameError):
            self.db.tx_sync(auction.cancel_bid, self.b2, aid, self.T0 + 20)          # чужую нельзя
        with self.assertRaises(GameError):
            self.db.tx_sync(auction.cancel_bid, self.b1, aid, self.T0 + 24 * 3600 - 300)   # за 5 минут до конца
        self.db.tx_sync(auction.cancel_bid, self.b1, aid, self.T0 + 20)
        self.assertEqual(self.bal(self.b1), 100000)
        a = self.db.read_sync(auction.get, aid)
        self.assertIsNone(a["current_bidder"])
        with self.assertRaises(GameError):
            self.db.tx_sync(auction.cancel_bid, self.b1, aid, self.T0 + 21)          # повторный возврат невозможен
        self.assertEqual(self.bal(self.b1), 100000)
        self.db.tx_sync(auction.bid, self.b2, aid, 1000, self.T0 + 30)               # торги продолжаются
        with self.assertRaises(GameError):                                           # перебитую ставку отменить нельзя
            self.db.tx_sync(auction.cancel_bid, self.b1, aid, self.T0 + 40)
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_withdraw_rules(self):
        aid = self.lot()
        with self.assertRaises(GameError):
            self.db.tx_sync(auction.withdraw, self.b1, aid, "x", self.T0 + 1)         # не продавец
        self.db.tx_sync(auction.withdraw, self.s, aid, "передумал", self.T0 + 1)      # без ставок — можно
        self.assertEqual(self.db.read_sync(inventory.amount_of, self.s, "res_gold"), 10)
        aid2 = self.lot()
        self.db.tx_sync(auction.bid, self.b1, aid2, 1000, self.T0 + 10)
        with self.assertRaises(GameError):                                            # ставка без резерва обязывает
            self.db.tx_sync(auction.withdraw, self.s, aid2, "мало", self.T0 + 20)
        aid3 = self.lot(qty=2, reserve=5000)
        self.db.tx_sync(auction.bid, self.b2, aid3, 2000, self.T0 + 30)
        notes = []
        self.db.tx_sync(auction.withdraw, self.s, aid3, "мало", self.T0 + 40, notes)  # резерв не достигнут — можно
        self.assertEqual(self.bal(self.b2), 100000)
        self.assertTrue(any(u == self.b2 for u, _ in notes))
        with self.assertRaises(GameError):
            self.db.tx_sync(auction.withdraw, self.s, aid3, "ещё раз", self.T0 + 41)
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_reserve_not_met_returns_everything(self):
        aid = self.lot(reserve=50000)
        self.db.tx_sync(auction.bid, self.b1, aid, 20000, self.T0 + 10)
        self.db.tx_sync(auction.settle_due, self.T0 + 24 * 3600)
        a = self.db.read_sync(auction.get, aid)
        self.assertEqual(a["status"], "unsold")
        self.assertEqual((self.bal(self.b1), self.bal(self.s)), (100000, 100000))
        self.assertEqual(self.db.read_sync(inventory.amount_of, self.s, "res_gold"), 10)
        self.assertEqual(auction.reserve_state(a), "not_met")

    def test_no_bids_returns_item(self):
        aid = self.lot()
        self.db.tx_sync(auction.settle_due, self.T0 + 24 * 3600)
        self.assertEqual(self.db.read_sync(auction.get, aid)["status"], "unsold")
        self.assertEqual(self.db.read_sync(inventory.amount_of, self.s, "res_gold"), 10)

    def test_buyout(self):
        aid = self.lot(buyout=8000)
        self.db.tx_sync(auction.bid, self.b1, aid, 2000, self.T0 + 10)
        notes = []
        self.db.tx_sync(auction.bid, self.b2, aid, 9000, self.T0 + 20, notes)         # ставка ≥ выкупа = выкуп по цене выкупа
        a = self.db.read_sync(auction.get, aid)
        self.assertEqual((a["status"], a["final_price"], a["winner_id"]), ("sold", 8000, self.b2))
        self.assertEqual((self.bal(self.b1), self.bal(self.b2), self.bal(self.s)), (100000, 92000, 100000 + 8000 - 400))
        with self.assertRaises(GameError):
            self.db.tx_sync(auction.buyout, self.b1, aid, self.T0 + 30)               # уже продан
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_race_double_buyout_and_bids(self):
        aid = self.lot(buyout=5000)
        results, barrier = [], threading.Barrier(10)

        def w(i):
            barrier.wait()
            try:
                self.db.tx_sync(auction.buyout, self.b1 if i % 2 else self.b2, aid, self.T0 + 5)
                results.append(1)
            except GameError:
                pass
        ts = [threading.Thread(target=w, args=(i,)) for i in range(10)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len(results), 1)
        self.assertEqual(self.db.read_sync(inventory.amount_of, self.b1, "res_gold") + self.db.read_sync(inventory.amount_of, self.b2, "res_gold"), 4)
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_race_many_bidders_one_leader(self):
        total0 = self.total_money()
        aid = self.lot()
        barrier, ok = threading.Barrier(12), []

        def w(i):
            barrier.wait()
            try:
                self.db.tx_sync(auction.bid, self.b1 if i % 2 else self.b2, aid, 1000 + i * 100, self.T0 + 5)
                ok.append(i)
            except GameError:
                pass
        ts = [threading.Thread(target=w, args=(i,)) for i in range(12)]
        [t.start() for t in ts]; [t.join() for t in ts]
        a = self.db.read_sync(auction.get, aid)
        active = self.db.read_sync(lambda c: c.execute("SELECT COUNT(*) FROM bids WHERE auction_id=? AND status='active'", (aid,)).fetchone()[0])
        self.assertEqual(active, 1)
        self.assertEqual(a["current_bid"], max(1000 + i * 100 for i in ok))
        self.assertEqual(self.total_money(), total0)
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_admin_cancel_refunds(self):
        aid = self.lot()
        self.db.tx_sync(auction.bid, self.b1, aid, 3000, self.T0 + 10)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.auction_cancel, 1, aid, "нарушение", None, self.T0 + 20)   # обычный игрок
        notes = []
        self.db.tx_sync(adm.auction_cancel, 99, aid, "подозрение на обход правил", notes, self.T0 + 20)
        self.assertEqual(self.db.read_sync(auction.get, aid)["status"], "cancelled")
        self.assertEqual((self.bal(self.b1), self.db.read_sync(inventory.amount_of, self.s, "res_gold")), (100000, 10))
        self.assertEqual(len(notes), 2)
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT action FROM admin_log ORDER BY id DESC").fetchone()[0]), "auction_cancel")

    def test_lists_and_history(self):
        a1 = self.lot(qty=1, start=500)
        a2 = self.lot(qty=1, start=900)
        rows, total = self.db.read_sync(auction.active_page, "all", "price", 0, 8, None, self.T0 + 1)
        self.assertEqual((total, [r["id"] for r in rows]), (2, [a2, a1]))
        self.assertEqual(self.db.read_sync(auction.categories, self.T0 + 1), ["ore"])
        self.assertEqual(self.db.read_sync(auction.active_page, "ore", "end", 0, 8, "золот", self.T0 + 1)[1], 2)
        self.assertEqual(self.db.read_sync(auction.active_page, "gem", "end", 0, 8, None, self.T0 + 1)[1], 0)
        self.db.tx_sync(auction.bid, self.b1, a1, 500, self.T0 + 2)
        self.assertEqual([r["id"] for r in self.db.read_sync(auction.my_bids, self.b1)], [a1])
        self.db.tx_sync(auction.settle_due, self.T0 + 24 * 3600)
        self.assertEqual(len(self.db.read_sync(auction.history, self.s)), 2)
        self.assertEqual(self.db.read_sync(auction.history, None)[0]["id"], a1)
        self.assertEqual(len(self.db.read_sync(auction.bids_of, a1)), 1)

    def test_suspicious_pair_flag(self):
        self.db.tx_sync(inventory.add_item, self.s, "res_gold", 10)
        for i in range(3):
            aid = self.lot(qty=1, start=100)
            self.db.tx_sync(auction.bid, self.b1, aid, 100, self.T0 + 10 + i)
            self.db.tx_sync(auction.settle_due, self.T0 + 24 * 3600 + i * 10)
            self.T0 += 100000
        self.assertIn("auction_pair", {f["rule"] for f in self.db.tx_sync(adm.flags_open, 99)})


class TestCars(Base):
    T0 = 5_000_000

    def setUp(self):
        super().setUp()
        self.a, self.b, self.c = self.user(1, "A"), self.user(2, "B"), self.user(3, "C")
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=2000000000, level=10"))

    def bal(self, u):
        return self.row(u)["balance"]

    def test_seed_is_idempotent_and_catalog_complete(self):
        n = self.db.read_sync(lambda c: c.execute("SELECT COUNT(*) FROM car_models").fetchone()[0])
        self.db.tx_sync(cars.seed)
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT COUNT(*) FROM car_models").fetchone()[0]), n)
        self.assertGreaterEqual(n, 20)
        rars = {r[0] for r in self.db.read_sync(lambda c: c.execute("SELECT DISTINCT rarity FROM car_models").fetchall())}
        self.assertTrue({"common", "uncommon", "rare", "epic", "legendary", "mythic", "secret"} <= rars)
        one = self.db.read_sync(cars.model, "guro_one")
        self.assertEqual((one["limit_total"], one["purchasable"]), (1, 0))

    def test_buy_from_salon(self):
        before = self.bal(self.a)
        car_id = self.db.tx_sync(cars.buy_new, self.a, "lada_granta")
        self.assertEqual(self.bal(self.a), before - 120_000)
        car = self.db.read_sync(cars.get, car_id)
        self.assertEqual((car["owner_id"], car["serial"], car["status"], car["source"]), (self.a, 1, "owned", "Автосалон"))
        self.assertEqual(self.db.tx_sync(cars.buy_new, self.a, "lada_granta") and self.db.read_sync(cars.get, 2)["serial"], 2)
        with self.assertRaises(GameError):
            self.db.tx_sync(cars.buy_new, self.a, "guro_one")             # в салоне не продаётся
        with self.assertRaises(GameError):
            self.db.tx_sync(cars.buy_new, self.a, "нет")
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=100 WHERE user_id=?", (self.b,)))
        with self.assertRaises(GameError):
            self.db.tx_sync(cars.buy_new, self.b, "kia_rio")
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT minted FROM car_models WHERE id='kia_rio'").fetchone()[0]), 0)

    def test_limited_series_never_exceeds_limit(self):
        ids = [self.db.tx_sync(cars.mint, "guro_phantom_x", self.a, "событие") for _ in range(5)]
        self.assertEqual(sorted(self.db.read_sync(lambda c: [r[0] for r in c.execute("SELECT serial FROM cars WHERE model_id='guro_phantom_x'")])), [1, 2, 3, 4, 5])
        with self.assertRaises(GameError):
            self.db.tx_sync(cars.mint, "guro_phantom_x", self.b, "событие")        # шестой невозможен
        self.db.tx_sync(cars.transfer, self.a, self.b, ids[0])                     # передача не создаёт копий
        with self.assertRaises(GameError):
            self.db.tx_sync(cars.mint, "guro_phantom_x", self.b, "повторный запуск события")
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.tx_sync(lambda c: c.execute("UPDATE car_models SET minted=0 WHERE id='guro_phantom_x'"))   # счётчик не уменьшить
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.tx_sync(lambda c: c.execute("DELETE FROM cars WHERE id=?", (ids[1],)))                    # экземпляры не удаляются
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_unique_car_single_copy_and_race_last_copy(self):
        results, barrier = [], threading.Barrier(10)

        def w(i):
            barrier.wait()
            try:
                results.append(self.db.tx_sync(cars.mint, "guro_one", [self.a, self.b, self.c][i % 3], "гонка"))
            except GameError:
                pass
        ts = [threading.Thread(target=w, args=(i,)) for i in range(10)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len(results), 1)
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT COUNT(*) FROM cars WHERE model_id='guro_one'").fetchone()[0]), 1)

    def test_transfer_rules_and_history(self):
        car = self.db.tx_sync(cars.buy_new, self.a, "bmw_m5")
        with self.assertRaises(GameError):
            self.db.tx_sync(cars.transfer, self.b, self.c, car)                    # не владелец
        with self.assertRaises(GameError):
            self.db.tx_sync(cars.transfer, self.a, self.a, car)
        with self.assertRaises(GameError):
            self.db.tx_sync(cars.transfer, self.a, 999, car)
        self.db.tx_sync(cars.transfer, self.a, self.b, car)
        self.db.tx_sync(cars.transfer, self.b, self.c, car)
        hist = self.db.read_sync(cars.history, car)
        self.assertEqual([h["kind"] for h in hist], ["transfer", "transfer", "mint"])
        self.assertEqual(self.db.read_sync(cars.get, car)["owner_id"], self.c)
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.tx_sync(lambda c: c.execute("UPDATE car_history SET price=1"))

    def test_market_listing_buy_fee_and_locks(self):
        car = self.db.tx_sync(cars.buy_new, self.a, "porsche_911")
        lid = self.db.tx_sync(cars.list_car, self.a, car, 10_000_000)
        with self.assertRaises(GameError):
            self.db.tx_sync(cars.list_car, self.a, car, 1)                         # уже на рынке
        with self.assertRaises(GameError):
            self.db.tx_sync(cars.transfer, self.a, self.b, car)                    # заблокирован
        with self.assertRaises(GameError):
            self.db.tx_sync(cars.buy_listing, self.a, lid)                         # свой
        sa, sb = self.bal(self.a), self.bal(self.b)
        self.db.tx_sync(cars.buy_listing, self.b, lid)
        self.assertEqual((self.bal(self.b), self.bal(self.a)), (sb - 10_000_000, sa + 9_700_000))
        self.assertEqual(self.db.read_sync(cars.get, car)["owner_id"], self.b)
        with self.assertRaises(GameError):
            self.db.tx_sync(cars.buy_listing, self.c, lid)                         # уже продан
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_cancel_listing_and_limits(self):
        car = self.db.tx_sync(cars.buy_new, self.a, "kia_rio")
        lid = self.db.tx_sync(cars.list_car, self.a, car, 5)
        with self.assertRaises(GameError):
            self.db.tx_sync(cars.cancel_listing, self.b, lid)
        self.db.tx_sync(cars.cancel_listing, self.a, lid)
        self.assertEqual(self.db.read_sync(cars.get, car)["status"], "owned")
        with self.assertRaises(GameError):
            self.db.tx_sync(cars.cancel_listing, self.a, lid)
        with self.assertRaises(GameError):
            self.db.tx_sync(cars.list_car, self.a, car, 0)

    def test_race_double_buy_listing(self):
        car = self.db.tx_sync(cars.buy_new, self.a, "porsche_911")
        lid = self.db.tx_sync(cars.list_car, self.a, car, 1_000_000)
        ok, barrier = [], threading.Barrier(10)

        def w(i):
            barrier.wait()
            try:
                self.db.tx_sync(cars.buy_listing, [self.b, self.c][i % 2], lid)
                ok.append(1)
            except GameError:
                pass
        ts = [threading.Thread(target=w, args=(i,)) for i in range(10)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len(ok), 1)
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_car_mega_auction_sale_and_return(self):
        car = self.db.tx_sync(cars.mint, "guro_royal_gt", self.a, "событие")
        aid = self.db.tx_sync(lambda c: auction.create_car(c, self.a, car, 10_000_000, 72, 400_000_000, 100_000_000, "редкость", self.T0))
        with self.assertRaises(GameError):
            self.db.tx_sync(cars.list_car, self.a, car, 5)                         # занят аукционом
        with self.assertRaises(GameError):
            self.db.tx_sync(cars.transfer, self.a, self.b, car)
        with self.assertRaises(GameError):
            self.db.tx_sync(lambda c: auction.create_car(c, self.a, car, 1, 24, None, None, "", self.T0))
        lot = self.db.read_sync(auction.get, aid)
        self.assertEqual((lot["kind"], lot["item_name"], lot["car_serial"], lot["car_limit"]), ("car", "GURO Royal GT", 1, 10))
        self.db.tx_sync(auction.bid, self.b, aid, 50_000_000, self.T0 + 10)
        self.db.tx_sync(auction.bid, self.c, aid, 120_000_000, self.T0 + 20)       # резерв достигнут
        self.db.tx_sync(auction.settle_due, self.T0 + 72 * 3600)
        car_row = self.db.read_sync(cars.get, car)
        self.assertEqual((car_row["owner_id"], car_row["status"]), (self.c, "owned"))
        self.assertEqual(self.db.read_sync(cars.history, car)[0]["kind"], "auction")
        a = self.db.read_sync(auction.get, aid)
        self.assertEqual((a["status"], a["fee"]), ("sold", 6_000_000))
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])
        # резерв не достигнут → автомобиль возвращается
        car2 = self.db.tx_sync(cars.mint, "guro_royal_gt", self.a, "событие")
        aid2 = self.db.tx_sync(lambda c: auction.create_car(c, self.a, car2, 1000, 24, None, 900_000, "", self.T0))
        self.db.tx_sync(auction.bid, self.b, aid2, 5000, self.T0 + 5)
        before = self.bal(self.b)
        self.db.tx_sync(auction.settle_due, self.T0 + 24 * 3600)
        self.assertEqual(self.db.read_sync(cars.get, car2)["owner_id"], self.a)
        self.assertEqual(self.bal(self.b), before + 5000)
        # снятие лота админом возвращает машину
        car3 = self.db.tx_sync(cars.mint, "guro_royal_gt", self.a, "событие")
        aid3 = self.db.tx_sync(lambda c: auction.create_car(c, self.a, car3, 1000, 24, None, None, "", self.T0))
        self.db.tx_sync(adm.auction_cancel, 99, aid3, "тест", None, self.T0 + 10)
        self.assertEqual(self.db.read_sync(cars.get, car3)["status"], "owned")
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_admin_give_take_and_models(self):
        car = self.db.tx_sync(adm.car_give, 99, self.a, "GURO One", "победитель MOTOR FEST")
        self.assertEqual((car["model_name"], car["serial"]), ("GURO One", 1))
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.car_give, 99, self.b, "guro_one")                 # серия закрыта
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.car_give, 50, self.b, "lada_granta")              # нет прав
        taken = self.db.tx_sync(adm.car_take, 99, car["id"], self.b, "нарушение")
        self.assertEqual(taken["owner_id"], self.b)
        self.assertEqual(self.db.read_sync(cars.history, car["id"])[0]["kind"], "admin")
        self.db.tx_sync(adm.car_model_create, 99, "guro_test", "GURO Test", "Эксклюзив", "mythic", 0, 1000, 300, 2)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.car_model_edit, 99, "guro_one", "limit_total", "0")  # ниже выпущенного
        self.db.tx_sync(adm.car_model_edit, 99, "guro_test", "limit_total", "3")
        self.db.tx_sync(adm.car_model_edit, 99, "guro_test", "enabled", "0")
        with self.assertRaises(GameError):
            self.db.tx_sync(cars.mint, "guro_test", self.a, "x")                  # отключена
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT COUNT(*) FROM admin_log WHERE action LIKE 'car_%'").fetchone()[0]), 5)

    def test_salon_filters_registry_and_collection(self):
        rows, total = self.db.read_sync(cars.salon_page, "all", "price", 0, 8, None)
        self.assertEqual(total, 20)                                               # без 4 лимитированных
        self.assertEqual(rows[0]["id"], "lada_granta")
        self.assertEqual(self.db.read_sync(cars.salon_page, "legendary", "price", 0, 8, None)[1], 4)
        self.assertEqual(self.db.read_sync(cars.salon_page, "all", "price", 0, 8, "porsche")[1], 2)
        self.assertEqual(self.db.read_sync(cars.salon_page, "all", "price", 0, 8, None, 2_000_000)[1], 9)
        self.db.tx_sync(cars.buy_new, self.a, "porsche_911")
        self.db.tx_sync(cars.mint, "guro_one", self.a, "событие")
        rows, total = self.db.read_sync(cars.my_cars, self.a)
        self.assertEqual((total, rows[0]["model_id"]), (2, "guro_one"))
        self.assertEqual(self.db.read_sync(cars.stats, self.a)["value"], 8_400_000 + 10_000_000_000)
        reg = self.db.read_sync(cars.registry)
        self.assertEqual([m["id"] for m, _ in reg][0], "guro_one")
        self.assertEqual(len(dict((m["id"], o) for m, o in reg)["guro_one"]), 1)


class TestEvents(Base):
    def setUp(self):
        super().setUp()
        self.u = [self.user(i, f"P{i}") for i in (1, 2, 3, 4)]
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1000000"))

    def make(self, metric="mined_total", hours=24, rewards=((1, 1, "money", None, 5000), (2, 3, "item", "res_gold", 2))):
        eid = self.db.tx_sync(adm.event_create, 99, "Гонка шахтёров", metric, hours, "тест")
        for r in rewards:
            self.db.tx_sync(adm.event_reward, 99, eid, *r)
        return eid

    def bump(self, uid, key, n):
        self.db.tx_sync(counters.bump, uid, key, n)

    def test_lifecycle_scores_only_real_actions_after_join(self):
        eid = self.make()
        with self.assertRaises(GameError):
            self.db.tx_sync(events.start, 99, 999)
        self.bump(1, "mined_total", 100)                                   # до вступления — не считается
        self.db.tx_sync(adm.event_start, 99, eid)
        with self.assertRaises(GameError):
            self.db.tx_sync(events.join, 1, 999)
        self.db.tx_sync(events.join, 1, eid)
        with self.assertRaises(GameError):
            self.db.tx_sync(events.join, 1, eid)                           # повторно
        self.db.tx_sync(events.join, 2, eid)
        self.bump(1, "mined_total", 30)
        self.bump(2, "mined_total", 50)
        table = self.db.read_sync(events.standings, eid)
        self.assertEqual([(r["user_id"], r["score"]) for r in table], [(2, 50), (1, 30)])
        self.assertEqual(self.db.read_sync(events.place_of, eid, 1)[:2], (2, 30))
        self.assertIsNone(self.db.read_sync(events.place_of, eid, 3))

    def test_finish_awards_once_and_publishes_news_and_hall(self):
        eid = self.make()
        self.db.tx_sync(adm.event_start, 99, eid)
        for uid, pts in ((1, 10), (2, 50), (3, 30), (4, 0)):
            self.db.tx_sync(events.join, uid, eid)
            if pts:
                self.bump(uid, "mined_total", pts)
        notes = []
        winners = self.db.tx_sync(adm.event_end, 99, eid, False, notes)
        self.assertEqual([w[1] for w in winners], [2, 3, 1])                # 4-й с нулём не награждается
        self.assertEqual(self.row(2)["balance"], 1_005_000)
        self.assertEqual((self.db.read_sync(inventory.amount_of, 3, "res_gold"), self.db.read_sync(inventory.amount_of, 1, "res_gold")), (2, 2))
        self.assertEqual(self.db.read_sync(inventory.amount_of, 4, "res_gold"), 0)
        self.assertEqual(len(notes), 3)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.event_end, 99, eid)                         # повторное завершение
        self.assertEqual(self.row(2)["balance"], 1_005_000)
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT COUNT(*) FROM event_awards").fetchone()[0]), 3)
        titles = [n["title"] for n in self.db.read_sync(news.latest, "event")[0]]
        self.assertTrue(any("Стартовало" in t for t in titles) and any("Завершилось" in t for t in titles))
        self.assertEqual(self.db.read_sync(hall.records, "event_winner")[0]["user_id"], 2)
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.tx_sync(lambda c: c.execute("DELETE FROM event_awards"))
        # итоговые очки зафиксированы: поздние действия ничего не меняют
        self.bump(1, "mined_total", 9999)
        self.assertEqual(self.db.read_sync(events.standings, eid)[0]["score"], 50)
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_ties_and_blocked_players(self):
        eid = self.make(rewards=((1, 1, "money", None, 1000),))
        self.db.tx_sync(adm.event_start, 99, eid)
        self.db.tx_sync(events.join, 3, eid)
        self.db.tx_sync(events.join, 1, eid)
        self.bump(1, "mined_total", 10)
        self.bump(3, "mined_total", 10)
        self.db.tx_sync(adm.punish, 99, 3, "ban", 3600, "тест")           # заблокированный не получает приз
        winners = self.db.tx_sync(adm.event_end, 99, eid)
        self.assertEqual([w[1] for w in winners], [1])
        self.assertEqual(self.row(1)["balance"], 1_001_000)

    def test_car_reward_respects_series_limit(self):
        eid = self.make(rewards=((1, 3, "car", "guro_one", 1),))
        self.db.tx_sync(adm.event_start, 99, eid)
        for uid, pts in ((1, 30), (2, 20), (3, 10)):
            self.db.tx_sync(events.join, uid, eid)
            self.bump(uid, "mined_total", pts)
        self.db.tx_sync(adm.event_end, 99, eid)
        owners = self.db.read_sync(lambda c: [r[0] for r in c.execute("SELECT owner_id FROM cars WHERE model_id='guro_one'")])
        self.assertEqual(owners, [1])                                       # единственный экземпляр у победителя
        fails = self.db.read_sync(lambda c: c.execute("SELECT COUNT(*) FROM event_awards WHERE status='failed'").fetchone()[0])
        self.assertEqual(fails, 2)
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT minted FROM car_models WHERE id='guro_one'").fetchone()[0]), 1)
        self.assertTrue(any("Выпущен экземпляр" in n["title"] for n in self.db.read_sync(news.latest, "car")[0]))
        self.db.tx_sync(hall.refresh)
        self.assertTrue(any(r["category"] == "unique_car" for r in self.db.read_sync(hall.records)))

    def test_validation_and_permissions(self):
        for args in (("x", "нет_метрики", 5), ("", "mined_total", 5), ("x", "mined_total", 0), ("x", "mined_total", 10 ** 6)):
            with self.assertRaises(GameError):
                self.db.tx_sync(adm.event_create, 99, *args)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.event_create, 50, "x", "mined_total", 5)    # модератору нельзя
        eid = self.db.tx_sync(adm.event_create, 99, "x", "mined_total", 5)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.event_start, 99, eid)                       # нет наград
        for bad in ((0, 1, "money", None, 5), (2, 1, "money", None, 5), (1, 1, "money", None, 0), (1, 1, "item", "нет", 1), (1, 1, "car", "нет", 1), (1, 1, "xxx", None, 1)):
            with self.assertRaises(GameError, msg=str(bad)):
                self.db.tx_sync(adm.event_reward, 99, eid, *bad)

    def test_cancel_and_settle_due(self):
        eid = self.make(hours=1)
        self.db.tx_sync(adm.event_start, 99, eid)
        self.db.tx_sync(events.join, 1, eid)
        self.bump(1, "mined_total", 5)
        t = self.db.read_sync(lambda c: events.get(c, eid)["ends_at"])
        self.assertEqual(self.db.tx_sync(events.settle_due, t - 1), [])
        notes = self.db.tx_sync(events.settle_due, t)
        self.assertEqual(len(notes), 1)
        self.assertEqual(self.db.tx_sync(events.settle_due, t + 5), [])
        eid2 = self.make()
        self.db.tx_sync(adm.event_start, 99, eid2)
        self.db.tx_sync(events.join, 1, eid2)
        self.bump(1, "mined_total", 5)
        before = self.row(1)["balance"]
        self.assertEqual(self.db.tx_sync(adm.event_end, 99, eid2, True), [])
        self.assertEqual(self.row(1)["balance"], before)
        with self.assertRaises(GameError):
            self.db.tx_sync(events.join, 2, eid2)                           # отменённое событие
        self.assertEqual(self.db.read_sync(lambda c: events.get(c, eid2)["status"]), "cancelled")

    def test_race_double_finish_pays_once(self):
        eid = self.make(rewards=((1, 1, "money", None, 7000),))
        self.db.tx_sync(adm.event_start, 99, eid)
        self.db.tx_sync(events.join, 1, eid)
        self.bump(1, "mined_total", 5)
        ok, barrier = [], threading.Barrier(8)

        def w():
            barrier.wait()
            try:
                self.db.tx_sync(events.finish, eid)
                ok.append(1)
            except GameError:
                pass
        ts = [threading.Thread(target=w) for _ in range(8)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len(ok), 1)
        self.assertEqual(self.row(1)["balance"], 1_007_000)

    def test_news_dedupe_hide_digest_and_subscription(self):
        a = self.db.tx_sync(news.publish, "admin", "Т", "Б", None, None, "k1")
        self.assertIsNotNone(a)
        self.assertIsNone(self.db.tx_sync(news.publish, "admin", "Т", "Б", None, None, "k1"))
        nid = self.db.tx_sync(adm.news_publish, 99, "Объявление", "Текст")
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.news_publish, 50, "x", "y")
        self.db.tx_sync(adm.news_hide, 99, nid)
        self.assertNotIn(nid, [n["id"] for n in self.db.read_sync(news.latest)[0]])
        self.assertEqual(self.db.read_sync(news.get, nid)["visible"], 0)    # запись остаётся
        d = self.db.read_sync(news.digest)
        self.assertGreaterEqual(d["active"], 0)
        self.db.tx_sync(news.set_subscription, 1, True)
        self.assertEqual(self.db.read_sync(news.subscribers), [1])

    def test_auction_record_news_and_hall(self):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=9000000"))
        self.db.tx_sync(inventory.add_item, 1, "res_gold", 5)
        aid = self.db.tx_sync(lambda c: auction.create(c, 1, "res_gold", 1, 2_000_000, 24, None, None, "", 1000))
        self.db.tx_sync(auction.bid, 2, aid, 2_000_000, 1010)
        self.db.tx_sync(auction.settle_due, 1000 + 24 * 3600)
        self.assertTrue(any("рекорд" in n["title"].lower() for n in self.db.read_sync(news.latest, "record")[0]))
        self.assertEqual(self.db.read_sync(hall.records, "record_sale")[0]["user_id"], 2)
        self.db.tx_sync(inventory.add_item, 1, "res_gold", 5)
        aid2 = self.db.tx_sync(lambda c: auction.create(c, 1, "res_gold", 1, 1_000_000, 24, None, None, "", 5000))
        self.db.tx_sync(auction.bid, 2, aid2, 1_000_000, 5010)
        self.db.tx_sync(auction.settle_due, 5000 + 24 * 3600)
        self.assertEqual(len(self.db.read_sync(hall.records, "record_sale")), 1)   # не рекорд — не пишем

    def test_hall_first_millionaire_once_and_append_only(self):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=500 WHERE user_id IN (1,2,3,4)"))
        self.assertEqual(self.db.tx_sync(hall.refresh), 0)
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1500000 WHERE user_id=3"))
        self.assertEqual(self.db.tx_sync(hall.refresh), 1)
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=9000000 WHERE user_id=2"))
        self.assertEqual(self.db.tx_sync(hall.refresh), 0)                  # первый — только один раз
        rec = self.db.read_sync(hall.records, "first_millionaire")
        self.assertEqual((len(rec), rec[0]["user_id"]), (1, 3))
        for sql in ("UPDATE hall_of_fame SET user_id=2", "DELETE FROM hall_of_fame"):
            with self.assertRaises(sqlite3.DatabaseError):
                self.db.tx_sync(lambda c, q=sql: c.execute(q))
        self.assertEqual(self.db.read_sync(hall.leaders)["Самый богатый"]["user_id"], 2)


class TestBackupRestoreBoot(Base):
    def setUp(self):
        super().setUp()
        for i in (1, 2, 3):
            self.user(i, f"П{i}")
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=777 WHERE user_id=1"))
        self.db.tx_sync(inventory.add_item, 1, "res_gold", 4)
        self.db.tx_sync(cars.seed)
        self.db.tx_sync(cars.mint, "guro_one", 1, "тест")
        self.bdir = os.path.join(self.tmp.name, "bk")

    def players(self):
        return self.db.read_sync(lambda c: c.execute("SELECT COUNT(*) FROM users").fetchone()[0])

    def test_verified_backup_and_gzip_roundtrip(self):
        path, summary = bk.backup_verified(self.path, self.bdir, "t")
        self.assertEqual((summary["players"], summary["cars"], summary["schema"]), (3, 1, LATEST))
        gz, sha = bk.gzip_copy(path)
        back = bk.gunzip_to(gz, os.path.join(self.tmp.name, "r.db"))
        self.assertEqual(bk.read_summary(back)["players"], 3)
        import hashlib
        with open(back, "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), sha)
        self.assertEqual(len(bk.list_backups(self.bdir)), 1)

    def test_read_summary_rejects_bad_files(self):
        d = self.tmp.name
        cases = {}
        cases["missing.db"] = None
        with open(os.path.join(d, "text.db"), "w") as f:
            f.write("hello" * 1000)
        cases["text.db"] = True
        path, _ = bk.backup_verified(self.path, self.bdir, "t")
        with open(path, "rb") as f:
            data = f.read()
        with open(os.path.join(d, "trunc.db"), "wb") as f:
            f.write(data[: len(data) // 2])
        cases["trunc.db"] = True
        c = sqlite3.connect(os.path.join(d, "other.db")); c.execute("CREATE TABLE x(a)"); c.executemany("INSERT INTO x VALUES(?)", [(i,) for i in range(2000)]); c.commit(); c.close()
        cases["other.db"] = True
        bad = bytearray(data); bad[len(bad) // 2: len(bad) // 2 + 4096] = os.urandom(4096)
        with open(os.path.join(d, "corrupt.db"), "wb") as f:
            f.write(bytes(bad))
        cases["corrupt.db"] = True
        for name in cases:
            with self.assertRaises(ValueError, msg=name):
                bk.read_summary(os.path.join(d, name))

    def test_restore_replaces_state_and_keeps_safety_copy(self):
        path, _ = bk.backup_verified(self.path, self.bdir, "t")
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=5 WHERE user_id=1"))
        self.user(4, "Новый")
        self.assertEqual(self.players(), 4)
        info, safety = self.db.restore_from(path, self.bdir)
        self.assertEqual(self.players(), 3)
        self.assertEqual(self.row(1)["balance"], 777)
        self.assertEqual(self.db.read_sync(inventory.amount_of, 1, "res_gold"), 4)
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT COUNT(*) FROM cars").fetchone()[0]), 1)
        self.assertEqual(bk.read_summary(safety)["players"], 4)           # прежнее состояние сохранено
        self.db.tx_sync(adm.money_edit, 99, 1, 1)                          # база после восстановления рабочая
        self.assertEqual(self.row(1)["balance"], 778)
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_restore_old_schema_gets_migrated_without_loss(self):
        old = os.path.join(self.tmp.name, "legacy.db")
        c = sqlite3.connect(old)
        c.executescript(OLD_SCHEMA)
        c.execute("INSERT INTO users(user_id,username,first_name,balance,bank,xp,level,city,last_mine,last_daily,vip,created_at) VALUES(70,'x','Старый',9999,100,10,2,'Казань',0,NULL,0,'2026-01-01T00:00:00')")
        c.execute("INSERT INTO inventory VALUES(70,'Золото',3)")
        c.execute("INSERT INTO businesses(user_id,name,level,last_claim) VALUES(70,'Завод',1,0)")
        c.commit(); c.close()
        info, safety = self.db.restore_from(old, self.bdir)
        self.assertEqual(info["schema"], 0)                                 # база старой версии (до миграций)
        self.assertEqual(self.db.read_sync(lambda c: c.execute("PRAGMA user_version").fetchone()[0]), LATEST)
        self.assertEqual(self.players(), 1)
        self.assertEqual(self.row(70)["balance"], 9999)
        self.assertEqual(self.db.read_sync(inventory.amount_of, 70, "res_gold"), 3)    # «Золото» → res_gold
        self.assertEqual(len(self.db.read_sync(businesses.owned, 70)), 1)

    def test_restore_rejects_newer_schema_and_failure_rolls_back(self):
        path, _ = bk.backup_verified(self.path, self.bdir, "t")
        newer = os.path.join(self.tmp.name, "newer.db")
        import shutil as sh
        sh.copyfile(path, newer)
        c = sqlite3.connect(newer); c.execute(f"PRAGMA user_version={LATEST + 5}"); c.close()
        with self.assertRaises(ValueError):
            self.db.restore_from(newer, self.bdir)
        self.assertEqual(self.players(), 3)
        # сбой миграции после замены файла → возврат прежней базы
        self.user(4, "Остаётся")
        original = mg.migrate

        def boom(*a, **k):
            raise RuntimeError("миграция упала")
        mg.migrate = boom
        try:
            with self.assertRaises(RuntimeError):
                self.db.restore_from(path, self.bdir)
        finally:
            mg.migrate = original
        self.assertEqual(self.players(), 4)                                # прежняя база на месте
        self.db.tx_sync(adm.money_edit, 99, 4, 5)                          # и работает

    def test_restore_while_other_threads_work(self):
        path, _ = bk.backup_verified(self.path, self.bdir, "t")
        errors, stop = [], threading.Event()

        def worker():
            while not stop.is_set():
                try:
                    self.db.tx_sync(lambda c: c.execute("UPDATE users SET xp=xp+1 WHERE user_id=2"))
                except Exception as e:
                    errors.append(e)
                    return
        ts = [threading.Thread(target=worker) for _ in range(4)]
        [t.start() for t in ts]
        self.db.restore_from(path, self.bdir)
        stop.set(); [t.join() for t in ts]
        self.assertEqual(errors, [])
        self.assertEqual(self.players(), 3)

    def test_boot_fresh_then_existing_and_legacy(self):
        d = tempfile.mkdtemp()
        st = Settings("t", frozenset({99}), os.path.join(d, "g.db"), os.path.join(d, "bk"), 3, 24, 0)
        db, info = boot_mod.prepare(st)
        self.assertTrue(info.fresh_database)
        self.assertEqual((info.players, info.schema), (0, LATEST))
        db.tx_sync(players.ensure_user, 5, "u", "Игрок")
        db.tx_sync(lambda c: c.execute("UPDATE users SET balance=4242 WHERE user_id=5"))
        db.close()
        db, info = boot_mod.prepare(st)                                      # перезапуск
        self.assertFalse(info.fresh_database)
        self.assertEqual(info.players, 1)
        self.assertEqual(db.read_sync(lambda c: c.execute("SELECT balance FROM users WHERE user_id=5").fetchone()[0]), 4242)
        db.close()
        legacy = os.path.join(d, "legacy.db")
        c = sqlite3.connect(legacy); c.executescript(OLD_SCHEMA)
        c.execute("INSERT INTO users(user_id,username,first_name,balance,bank,xp,level,city,last_mine,last_daily,vip,created_at) VALUES(8,'x','Л',123,0,0,1,'Москва',0,NULL,0,'2026-01-01T00:00:00')")
        c.commit(); c.close()
        st2 = Settings("t", frozenset({99}), legacy, os.path.join(d, "bk2"), 3, 24, 0)
        db2, info2 = boot_mod.prepare(st2)
        self.assertFalse(info2.fresh_database)
        self.assertEqual((info2.players, info2.schema), (1, LATEST))
        self.assertEqual(db2.read_sync(lambda c: c.execute("SELECT balance FROM users WHERE user_id=8").fetchone()[0]), 123)
        self.assertTrue(os.listdir(os.path.join(d, "bk2")))                  # копия перед миграцией
        db2.close()

    def test_settings_from_environment_has_no_hosting_specifics(self):
        old = {k: os.environ.get(k) for k in ("BOT_TOKEN", "ADMIN_IDS", "PORT", "HEALTH_PORT", "DB_PATH", "BACKUP_SEND_HOURS")}
        try:
            for k in old:
                os.environ.pop(k, None)
            s = load_settings()
            self.assertEqual((s.port, s.backup_send_hours, s.db_path), (0, 24, "guro_business.db"))
            self.assertFalse(hasattr(s, "on_render"))
            os.environ.update({"ADMIN_IDS": "1, 2;3", "PORT": "8080", "BACKUP_SEND_HOURS": "6"})
            s = load_settings()
            self.assertEqual((s.admin_ids, s.port, s.backup_send_hours), (frozenset({1, 2, 3}), 8080, 6))
        finally:
            for k, v in old.items():
                os.environ.pop(k, None)
                if v is not None:
                    os.environ[k] = v

    def test_cli_restore_script(self):
        here = os.path.dirname(os.path.abspath(__file__))
        script = next(p for p in (os.path.join(here, "..", "scripts", "restore_db.py"), os.path.join(here, "restore_db.py")) if os.path.exists(p))
        path, _ = bk.backup_verified(self.path, self.bdir, "t")
        gz, _ = bk.gzip_copy(path)
        target = os.path.join(self.tmp.name, "server.db")
        r = subprocess.run([sys.executable, script, gz, "--db", target], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(bk.read_summary(target)["players"], 3)
        bad = os.path.join(self.tmp.name, "bad.db")
        with open(bad, "w") as f:
            f.write("x" * 3000)
        r = subprocess.run([sys.executable, script, bad, "--db", target], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(bk.read_summary(target)["players"], 3)             # неверный файл ничего не меняет


class TestAssets(Base):
    T0 = 8_000_000

    def setUp(self):
        super().setUp()
        self.a, self.b, self.c = self.user(1, "A"), self.user(2, "B"), self.user(3, "C")
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=5000000000, level=10"))

    def bal(self, u):
        return self.row(u)["balance"]

    def mint(self, type_id, owner=1, t=None):
        return self.db.tx_sync(lambda c: assets.mint(c, type_id, owner, "тест", 0, t or self.T0))

    def test_economy_is_sane(self):
        vals = {r["id"]: r["value"] for r in self.db.read_sync(lambda c: c.execute("SELECT id,value FROM items").fetchall())}
        vals["G"] = 1                                                       # розничная выручка АЗС в G
        for rid, (facs, ins, outs, minutes, name) in RECIPES.items():
            vin = sum(vals[i] * q for i, q in ins.items())
            vout = sum(vals[i] * q for i, q in outs.items())
            cost = max(r[5] for r in ASSET_TYPES if r[0] in facs)
            self.assertGreater(vout - vin, cost, f"{rid}: запуск убыточен")
            self.assertGreater(vout, vin * 1.1, f"{rid}: наценка меньше 10%")
        for tid, name, cat, rarity, price, upkeep, item, milli, income, cap, limit, desc in ASSET_TYPES:
            if cat == "extractor":
                profit = milli * vals[item] // 1000 - upkeep
            elif cat in ("income", "estate"):
                profit = income - upkeep
            else:
                continue
            self.assertGreater(profit, 0, tid)
            if price:
                self.assertTrue(100 < price / profit < 20000, f"{tid}: окупаемость {price / profit:.0f} ч")

    def test_seed_and_products(self):
        self.db.tx_sync(assets.seed)
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT COUNT(*) FROM asset_types").fetchone()[0]), len(ASSET_TYPES))
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT category FROM items WHERE id='bar_gold'").fetchone()[0]), "product")

    def test_buy_first_sale_and_limits(self):
        before = self.bal(self.a)
        aid = self.db.tx_sync(assets.buy_new, self.a, "coal_mine")
        self.assertEqual(self.bal(self.a), before - 300_000)
        self.assertEqual(self.db.read_sync(assets.get, aid)["serial"], 1)
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.buy_new, self.a, "energy_holding")      # не продаётся
        for _ in range(12):
            self.mint("gold_field")
        with self.assertRaises(GameError):
            self.mint("gold_field")                                      # тринадцатый невозможен
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.buy_new, self.b, "gold_field")
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.tx_sync(lambda c: c.execute("UPDATE asset_types SET minted=3 WHERE id='gold_field'"))
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.tx_sync(lambda c: c.execute("DELETE FROM assets WHERE id=?", (aid,)))
        self.assertTrue(any("больше нет" in n["title"] for n in self.db.read_sync(news.latest, "record")[0]))
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_race_last_copy_unique_asset(self):
        ok, barrier = [], threading.Barrier(10)

        def w(i):
            barrier.wait()
            try:
                ok.append(self.db.tx_sync(assets.mint, "energy_holding", [1, 2, 3][i % 3], "гонка"))
            except GameError:
                pass
        ts = [threading.Thread(target=w, args=(i,)) for i in range(10)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len(ok), 1)

    def test_extractor_accrual_cap_upkeep_and_levels(self):
        aid = self.mint("coal_mine")
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.collect, self.a, aid, self.T0 + 5)     # пока нечего
        before = self.bal(self.a)
        p = self.db.tx_sync(assets.collect, self.a, aid, self.T0 + 5 * 3600)
        self.assertEqual((p["units"], p["upkeep"]), (500, 500))
        self.assertEqual(self.db.read_sync(inventory.amount_of, self.a, "res_coal"), 500)
        self.assertEqual(self.bal(self.a), before - 500)
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.collect, self.a, aid, self.T0 + 5 * 3600)   # повторно — пусто
        p = self.db.tx_sync(assets.collect, self.a, aid, self.T0 + 5 * 3600 + 30 * 3600)   # ёмкость 24 ч
        self.assertEqual(p["units"], 2400)
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.collect, self.b, aid, self.T0 + 99 * 3600)  # чужой
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=10 WHERE user_id=?", (self.a,)))
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.collect, self.a, aid, self.T0 + 200 * 3600)  # не хватает на содержание
        self.assertEqual(self.db.read_sync(inventory.amount_of, self.a, "res_coal"), 2900)
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=5000000000 WHERE user_id=?", (self.a,)))
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.upgrade, self.a, aid, self.T0 + 200 * 3600)  # сначала собрать
        self.db.tx_sync(assets.collect, self.a, aid, self.T0 + 200 * 3600)
        self.assertEqual(self.db.tx_sync(assets.upgrade, self.a, aid, self.T0 + 200 * 3600), 2)
        self.assertEqual(self.db.tx_sync(assets.collect, self.a, aid, self.T0 + 201 * 3600)["units"], 125)   # +25%

    def test_income_asset(self):
        aid = self.mint("port")
        before = self.bal(self.a)
        p = self.db.tx_sync(assets.collect, self.a, aid, self.T0 + 2 * 3600)
        self.assertEqual((p["money"], p["upkeep"]), (120_000, 10_000))
        self.assertEqual(self.bal(self.a), before + 110_000)
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_factory_production_chain(self):
        f = self.mint("foundry")
        wk = self.mint("workshop")
        self.db.tx_sync(inventory.add_item, self.a, "res_iron", 100)
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.start_job, self.a, f, "parts", 3, self.T0)       # не хватает угля: ничего не списалось
        self.assertEqual(self.db.read_sync(inventory.amount_of, self.a, "res_iron"), 100)
        self.db.tx_sync(inventory.add_item, self.a, "res_coal", 100)
        money0 = self.bal(self.a)
        jid = self.db.tx_sync(assets.start_job, self.a, f, "parts", 2, self.T0)
        self.assertEqual((self.db.read_sync(inventory.amount_of, self.a, "res_iron"), self.db.read_sync(inventory.amount_of, self.a, "res_coal")), (0, 60))
        self.assertEqual(self.bal(self.a), money0 - 200)
        job = self.db.read_sync(lambda c: c.execute("SELECT * FROM production_jobs WHERE id=?", (jid,)).fetchone())
        self.assertEqual(job["finish_at"] - job["started_at"], 20 * 60)
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.start_job, self.a, f, "parts", 1, self.T0)       # линия одна
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.start_job, self.a, wk, "parts", 1, self.T0)      # мастерская не льёт детали
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.start_job, self.a, wk, "нет", 1, self.T0)
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.collect_jobs, self.a, f, self.T0 + 60)           # ещё не готово
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.upgrade, self.a, f, self.T0 + 60)                # идёт производство
        out = self.db.tx_sync(assets.collect_jobs, self.a, f, self.T0 + 20 * 60)
        self.assertEqual(out, [("parts_metal", 40)])
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.collect_jobs, self.a, f, self.T0 + 99999)        # повторно не выдаётся
        self.assertEqual(self.db.read_sync(inventory.amount_of, self.a, "parts_metal"), 40)
        total, sold = self.db.tx_sync(inventory.sell_goods, self.a)
        self.assertEqual(total, 40 * 75)
        with self.assertRaises(GameError):
            self.db.tx_sync(inventory.sell_goods, self.a)
        # улучшение: больше линий и быстрее
        self.db.tx_sync(assets.upgrade, self.a, f, self.T0 + 99999)
        self.db.tx_sync(inventory.add_item, self.a, "res_coal", 100)
        self.db.tx_sync(inventory.add_item, self.a, "res_iron", 100)
        j1 = self.db.tx_sync(assets.start_job, self.a, f, "parts", 1, self.T0 + 100000)
        j2 = self.db.tx_sync(assets.start_job, self.a, f, "fuel", 1, self.T0 + 100000)
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT finish_at-started_at FROM production_jobs WHERE id=?", (j1,)).fetchone()[0]), 600 * 100 // 110)
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.start_job, self.a, f, "fuel", 1, self.T0 + 100000)   # 2 линии заняты
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_gold_chain_to_jewelry(self):
        sm, jw = self.mint("smelter"), self.mint("jeweler")
        self.db.tx_sync(inventory.add_item, self.a, "res_gold", 30)
        self.db.tx_sync(inventory.add_item, self.a, "res_diamond", 10)
        self.db.tx_sync(assets.start_job, self.a, sm, "gold_bar", 1, self.T0)
        self.db.tx_sync(assets.collect_jobs, self.a, sm, self.T0 + 1200)
        self.assertEqual(self.db.read_sync(inventory.amount_of, self.a, "bar_gold"), 10)
        self.db.tx_sync(assets.start_job, self.a, jw, "jewelry", 1, self.T0 + 2000)
        self.db.tx_sync(assets.collect_jobs, self.a, jw, self.T0 + 2000 + 1800)
        self.assertEqual(self.db.read_sync(inventory.amount_of, self.a, "jewelry_diamond"), 10)
        self.assertEqual(self.db.tx_sync(inventory.sell_goods, self.a)[0], 10 * 700)

    def test_market_listing_fee_locks_and_cancel(self):
        aid = self.mint("iron_quarry", t=1000)
        lid = self.db.tx_sync(assets.list_asset, self.a, aid, 1_000_000, 1000)
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.collect, self.a, aid, 1000 + 3600)              # занят
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.transfer, self.a, self.b, aid, 1000)
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.buy_listing, self.a, lid)
        sa, sb = self.bal(self.a), self.bal(self.b)
        a2, row = self.db.tx_sync(assets.buy_listing, self.b, lid)
        self.assertEqual((self.bal(self.b), self.bal(self.a)), (sb - 1_000_000, sa + 970_000))
        self.assertEqual((a2["owner_id"], a2["status"]), (self.b, "owned"))
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.buy_listing, self.c, lid)
        aid2 = self.mint("coal_mine", t=1000)
        lid2 = self.db.tx_sync(assets.list_asset, self.a, aid2, 5, 1000)
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.cancel_listing, self.b, lid2)
        self.db.tx_sync(assets.cancel_listing, self.a, lid2)
        self.assertEqual(self.db.read_sync(assets.get, aid2)["status"], "owned")
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_cannot_sell_with_pending_or_jobs(self):
        aid = self.mint("coal_mine", t=self.T0)
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.list_asset, self.a, aid, 100, self.T0 + 7200)       # накоплено — сначала собрать
        f = self.mint("workshop")
        self.db.tx_sync(inventory.add_item, self.a, "res_coal", 100)
        self.db.tx_sync(assets.start_job, self.a, f, "fuel", 1, self.T0)
        for fn in (lambda c: assets.list_asset(c, self.a, f, 10, self.T0), lambda c: assets.transfer(c, self.a, self.b, f, self.T0), lambda c: auction.create_asset(c, self.a, f, 10, 24, None, None, '', self.T0)):
            with self.assertRaises(GameError):
                self.db.tx_sync(fn)

    def test_race_double_buy_listing(self):
        aid = self.mint("iron_quarry", t=1000)
        lid = self.db.tx_sync(assets.list_asset, self.a, aid, 100_000, 1000)
        ok, barrier = [], threading.Barrier(10)

        def w(i):
            barrier.wait()
            try:
                self.db.tx_sync(assets.buy_listing, [self.b, self.c][i % 2], lid)
                ok.append(1)
            except GameError:
                pass
        ts = [threading.Thread(target=w, args=(i,)) for i in range(10)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len(ok), 1)
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_mega_auction_for_assets(self):
        aid = self.mint("port", t=self.T0)
        lot = self.db.tx_sync(lambda c: auction.create_asset(c, self.a, aid, 100_000_000, 72, 900_000_000, 300_000_000, "порт", self.T0))
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.list_asset, self.a, aid, 5, self.T0)
        with self.assertRaises(GameError):
            self.db.tx_sync(lambda c: auction.create_asset(c, self.a, aid, 1, 24, None, None, "", self.T0))
        row = self.db.read_sync(auction.get, lot)
        self.assertEqual((row["kind"], row["item_name"], row["asset_serial"], row["asset_limit"], row["category"]), ("asset", "Международный порт", 1, 4, "asset"))
        self.assertEqual(self.db.read_sync(auction.categories, self.T0 + 2), ["asset"])
        self.db.tx_sync(auction.bid, self.b, lot, 100_000_000, self.T0 + 10)
        self.db.tx_sync(auction.bid, self.c, lot, 350_000_000, self.T0 + 20)
        self.db.tx_sync(auction.settle_due, self.T0 + 72 * 3600)
        a = self.db.read_sync(assets.get, aid)
        self.assertEqual((a["owner_id"], a["status"], a["serial"]), (self.c, "owned", 1))
        self.assertEqual(self.db.read_sync(assets.history, aid)[0]["kind"], "auction")
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT minted FROM asset_types WHERE id='port'").fetchone()[0]), 1)   # копий не создано
        # резерв не достигнут — возврат; снятие админом — возврат
        aid2 = self.mint("port", t=self.T0)
        lot2 = self.db.tx_sync(lambda c: auction.create_asset(c, self.a, aid2, 1000, 24, None, 900_000, "", self.T0))
        self.db.tx_sync(auction.bid, self.b, lot2, 5000, self.T0 + 5)
        self.db.tx_sync(auction.settle_due, self.T0 + 24 * 3600)
        self.assertEqual(self.db.read_sync(assets.get, aid2)["owner_id"], self.a)
        aid3 = self.mint("airport", t=self.T0)
        lot3 = self.db.tx_sync(lambda c: auction.create_asset(c, self.a, aid3, 1000, 24, None, None, "", self.T0))
        self.db.tx_sync(adm.auction_cancel, 99, lot3, "тест", None, self.T0 + 5)
        self.assertEqual(self.db.read_sync(assets.get, aid3)["status"], "owned")
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_admin_tools(self):
        a = self.db.tx_sync(adm.asset_give, 99, self.b, "Международный порт", "приз")
        self.assertEqual((a["type_name"], a["owner_id"], a["serial"]), ("Международный порт", self.b, 1))
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.asset_give, 50, self.b, "port")                   # без прав
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.asset_give, 99, self.b, "нет")
        t = self.db.tx_sync(adm.asset_take, 99, a["id"], self.c, "нарушение")
        self.assertEqual(t["owner_id"], self.c)
        self.db.tx_sync(adm.asset_type_create, 99, "gem_palace", "Дворец GURO", "legendary", 1000, 10, 500, 2)
        self.db.tx_sync(adm.asset_type_edit, 99, "gem_palace", "limit_total", "3")
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.asset_type_edit, 99, "port", "limit_total", "0")  # ниже выпущенного
        self.db.tx_sync(adm.asset_type_edit, 99, "gem_palace", "enabled", "0")
        with self.assertRaises(GameError):
            self.mint("gem_palace")
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.asset_type_edit, 99, "port", "цвет", "1")
        f = self.mint("workshop")
        self.db.tx_sync(inventory.add_item, self.a, "res_coal", 100)
        self.db.tx_sync(assets.start_job, self.a, f, "fuel", 1, self.T0)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.asset_take, 99, f)                                 # идёт производство
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_portfolio_and_registry(self):
        self.mint("port")
        self.mint("coal_mine")
        self.assertEqual(self.db.read_sync(assets.portfolio_value, self.a), 500_300_000)
        reg = dict((t["id"], o) for t, o in self.db.read_sync(assets.registry))
        self.assertEqual(len(reg["port"]), 1)
        self.assertNotIn("coal_mine", reg)
        rows, total = self.db.read_sync(assets.shop_page, "all", 0, 20)
        self.assertEqual(total, sum(1 for r in ASSET_TYPES if r[4] > 0))           # без непродаваемых (холдинг, остров GURO)


class TestEnergy(Base):
    T0 = 9_000_000

    def setUp(self):
        super().setUp()
        self.a, self.b, self.c = self.user(1, "A"), self.user(2, "B"), self.user(3, "C")
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=9000000000, level=10"))

    def bal(self, u):
        return self.row(u)["balance"]

    def mint(self, tid, owner=1):
        return self.db.tx_sync(lambda c: assets.mint(c, tid, owner, "тест", 0, self.T0))

    def test_catalog_and_limits(self):
        for item in ("crude_oil", "gasoline", "diesel", "jet_fuel", "fuel_oil", "electricity"):
            self.assertIsNotNone(self.db.read_sync(catalog.get, item), item)
        limits = {r["id"]: r["limit_total"] for r in self.db.read_sync(lambda c: c.execute("SELECT id,limit_total FROM asset_types").fetchall())}
        self.assertEqual([limits[k] for k in ("oil_rig_small", "oil_rig_industrial", "oil_platform", "oil_offshore", "oil_complex")], [50, 25, 10, 5, 2])
        for _ in range(2):
            self.mint("oil_complex")
        with self.assertRaises(GameError):
            self.mint("oil_complex")
        names = {r["id"] for r in self.db.read_sync(assets.shop_page, "energy", 0, 50)[0]}
        self.assertIn("oil_rig_small", names)
        self.assertNotIn("coal_mine", names)
        self.assertNotIn("energy_holding", names)

    def test_full_chain_oil_to_retail_money(self):
        rig, ref, gas = self.mint("oil_rig_industrial"), self.mint("refinery_small"), self.mint("gas_small")
        p = self.db.tx_sync(assets.collect, self.a, rig, self.T0 + 10 * 3600)
        self.assertEqual(p["units"], 800)                                                  # 80/ч × 10 ч
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.start_job, self.a, ref, "jet_fuel", 1, self.T0 + 40000)   # малый НПЗ не умеет
        self.db.tx_sync(assets.start_job, self.a, ref, "gasoline", 1, self.T0 + 40000)
        self.assertEqual(self.db.read_sync(inventory.amount_of, self.a, "crude_oil"), 700)
        self.db.tx_sync(assets.collect_jobs, self.a, ref, self.T0 + 40000 + 900)
        self.assertEqual(self.db.read_sync(inventory.amount_of, self.a, "gasoline"), 50)
        self.db.tx_sync(inventory.add_item, self.a, "gasoline", 50)
        before = self.bal(self.a)
        self.db.tx_sync(assets.start_job, self.a, gas, "retail_gasoline", 1, self.T0 + 50000)
        self.assertEqual(self.bal(self.a), before - 50)                                    # стоимость запуска
        out = self.db.tx_sync(assets.collect_jobs, self.a, gas, self.T0 + 50000 + 600)
        self.assertEqual(out, [("G", 10_100)])
        self.assertEqual(self.bal(self.a), before - 50 + 10_100)
        self.assertEqual(self.db.read_sync(inventory.amount_of, self.a, "gasoline"), 0)
        reason = self.db.read_sync(lambda c: c.execute("SELECT reason FROM ledger ORDER BY id DESC LIMIT 1").fetchone()[0])
        self.assertTrue(reason.startswith("production_revenue"))
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.start_job, self.a, gas, "retail_jet", 1, self.T0 + 99999)  # обычная АЗС без авиатоплива
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_big_refinery_all_fuels_and_power_electricity(self):
        big, pw = self.mint("refinery_big"), self.mint("power_thermal")
        self.db.tx_sync(inventory.add_item, self.a, "crude_oil", 400)
        self.db.tx_sync(assets.upgrade, self.a, big, self.T0)
        self.db.tx_sync(assets.upgrade, self.a, big, self.T0)
        self.assertEqual(self.db.read_sync(assets.get, big)["level"], 3)                  # 3 линии
        for rec in ("gasoline", "diesel", "jet_fuel"):
            self.db.tx_sync(assets.start_job, self.a, big, rec, 1, self.T0)
        with self.assertRaises(GameError):
            self.db.tx_sync(assets.start_job, self.a, big, "fuel_oil", 1, self.T0)        # линии заняты (нефти хватило бы)
        self.db.tx_sync(assets.collect_jobs, self.a, big, self.T0 + 3600)
        self.assertEqual([self.db.read_sync(inventory.amount_of, self.a, i) for i in ("gasoline", "diesel", "jet_fuel")], [50, 50, 40])
        p = self.db.tx_sync(assets.collect, self.a, pw, self.T0 + 5 * 3600)
        self.assertEqual(p["units"], 1100)                                                 # 220/ч × 5 ч
        self.assertEqual(self.db.read_sync(inventory.amount_of, self.a, "electricity"), 1100)

    def test_market_escrow_partial_buy_fee_and_cancel(self):
        self.db.tx_sync(inventory.add_item, self.a, "gasoline", 1000)
        oid = self.db.tx_sync(market.create_offer, self.a, "Бензин", 500, 95, 1000)
        self.assertEqual(self.db.read_sync(inventory.amount_of, self.a, "gasoline"), 500)    # в эскроу
        with self.assertRaises(GameError):
            self.db.tx_sync(market.create_offer, self.a, "gasoline", 900, 95)                # нет столько
        with self.assertRaises(GameError):
            self.db.tx_sync(market.buy, self.a, oid, 1)                                      # у себя
        with self.assertRaises(GameError):
            self.db.tx_sync(market.buy, self.b, oid, 501)
        with self.assertRaises(GameError):
            self.db.tx_sync(market.buy, self.b, oid, 0)
        sa, sb = self.bal(self.a), self.bal(self.b)
        o, cost, fee = self.db.tx_sync(market.buy, self.b, oid, 100, 1010)
        self.assertEqual((cost, fee), (9500, 190))
        self.assertEqual((self.bal(self.b), self.bal(self.a)), (sb - 9500, sa + 9310))
        self.assertEqual((o["qty_left"], o["status"]), (400, "active"))
        self.assertEqual(self.db.read_sync(inventory.amount_of, self.b, "gasoline"), 100)
        self.db.tx_sync(market.buy, self.c, oid, 400, 1020)
        self.assertEqual(self.db.read_sync(market.get, oid)["status"], "sold")
        with self.assertRaises(GameError):
            self.db.tx_sync(market.buy, self.b, oid, 1)
        # снятие возвращает остаток
        o2 = self.db.tx_sync(market.create_offer, self.a, "gasoline", 300, 100, 2000)
        self.db.tx_sync(market.buy, self.b, o2, 50, 2001)
        with self.assertRaises(GameError):
            self.db.tx_sync(market.cancel, self.b, o2)
        self.db.tx_sync(market.cancel, self.a, o2)
        self.assertEqual(self.db.read_sync(inventory.amount_of, self.a, "gasoline"), 200 + 250)       # 1000 − 500 − 300 + вернувшиеся 250
        with self.assertRaises(GameError):
            self.db.tx_sync(market.cancel, self.a, o2)
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.tx_sync(lambda c: c.execute("DELETE FROM market_trades"))
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_market_stats_sort_and_limits(self):
        self.db.tx_sync(inventory.add_item, self.a, "diesel", 1000)
        o1 = self.db.tx_sync(market.create_offer, self.a, "diesel", 100, 90, 100)
        o2 = self.db.tx_sync(market.create_offer, self.a, "diesel", 100, 80, 101)
        rows, total = self.db.read_sync(market.offers_page, "diesel", "price", 0, 6)
        self.assertEqual(([r["id"] for r in rows], total), ([o2, o1], 2))
        self.db.tx_sync(market.buy, self.b, o2, 10, 1000)
        st = self.db.read_sync(market.price_stats, "diesel", 1000)
        self.assertEqual((st["ask"], st["last"], st["volume"], st["avg"]), (80, 80, 10, 80))
        self.assertEqual(self.db.read_sync(market.trades, "diesel")[0]["qty"], 10)
        self.db.tx_sync(adm.item_edit, 99, "jet_fuel", "tradable", "0")
        self.db.tx_sync(inventory.add_item, self.a, "jet_fuel", 5)
        with self.assertRaises(GameError):
            self.db.tx_sync(market.create_offer, self.a, "jet_fuel", 5, 100)
        for i in range(8):
            self.db.tx_sync(market.create_offer, self.a, "diesel", 1, 100 + i)
        with self.assertRaises(GameError):
            self.db.tx_sync(market.create_offer, self.a, "diesel", 1, 100)               # лимит предложений

    def test_race_many_buyers_never_oversell(self):
        self.db.tx_sync(inventory.add_item, self.a, "gasoline", 5)
        oid = self.db.tx_sync(market.create_offer, self.a, "gasoline", 5, 100, 10)
        ok, barrier = [], threading.Barrier(12)

        def w(i):
            barrier.wait()
            try:
                self.db.tx_sync(market.buy, [self.b, self.c][i % 2], oid, 1, 11)
                ok.append(1)
            except GameError:
                pass
        ts = [threading.Thread(target=w, args=(i,)) for i in range(12)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len(ok), 5)
        total = self.db.read_sync(inventory.amount_of, self.b, "gasoline") + self.db.read_sync(inventory.amount_of, self.c, "gasoline")
        self.assertEqual(total, 5)
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_shares_count_only_real_production_not_trades(self):
        rig_a, rig_b = self.mint("oil_rig_small", 1), self.mint("oil_rig_small", 2)
        self.db.tx_sync(assets.collect, self.a, rig_a, self.T0 + 10 * 3600)                # 300
        self.db.tx_sync(assets.collect, self.b, rig_b, self.T0 + 20 * 3600)                # 600
        t = self.T0 + 21 * 3600
        total, top = self.db.read_sync(market.shares, "crude_oil", 7, t)
        self.assertEqual(total, 900)
        self.assertEqual([(u, q, pct) for u, n, q, pct in top], [(2, 600, 66.6), (1, 300, 33.3)])
        # сделки между игроками долю не меняют
        oid = self.db.tx_sync(market.create_offer, self.b, "crude_oil", 600, 40, t)
        self.db.tx_sync(market.buy, self.a, oid, 600, t)
        self.assertEqual(self.db.read_sync(market.shares, "crude_oil", 7, t)[1][0][2], 600)
        self.assertEqual(self.db.read_sync(market.shares, "crude_oil", 7, t + 8 * 86400), (0, []))   # окно 7 дней
        ov = self.db.read_sync(market.energy_overview, 1)
        self.assertEqual(ov["count"], 1)

    def test_admin_market_cancel(self):
        self.db.tx_sync(inventory.add_item, self.a, "gasoline", 50)
        oid = self.db.tx_sync(market.create_offer, self.a, "gasoline", 50, 100, 10)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.market_cancel, 50, oid, "x")                                # у модератора нет права
        notes = []
        self.db.tx_sync(adm.market_cancel, 99, oid, "подозрительная цена", notes)
        self.assertEqual(self.db.read_sync(inventory.amount_of, self.a, "gasoline"), 50)
        self.assertEqual(len(notes), 1)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.market_cancel, 99, oid, "ещё раз")
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT action FROM admin_log ORDER BY id DESC LIMIT 1").fetchone()[0]), "market_cancel")


class TestReputation(Base):
    T0 = 20_000_000

    def setUp(self):
        super().setUp()
        for i in range(1, 9):
            self.user(i, f"П{i}")
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1000000000, level=10"))

    def sc(self, u):
        return self.db.read_sync(reputation.score, u)

    def deal(self, seller, buyer, amount=5000, t=None, ref=None):
        t = t or self.T0
        return self.db.tx_sync(lambda c: reputation.record_deal(c, "market", ref or f"r{seller}{buyer}{t}{amount}", seller, buyer, amount, t))

    def set_score(self, u, value):
        cur = self.sc(u)
        if value != cur:
            self.db.tx_sync(adm.rep_adjust, 99, u, value - cur, "тест")

    def test_levels_titles_default(self):
        self.assertEqual(self.sc(1), 70)
        for score, name in ((100, "БЕЗУПРЕЧНЫЙ"), (90, "БЕЗУПРЕЧНЫЙ"), (89, "НАДЁЖНЫЙ"), (75, "НАДЁЖНЫЙ"), (74, "ХОРОШИЙ"), (60, "ХОРОШИЙ"), (59, "НЕЙТРАЛЬНЫЙ"),
                            (40, "НЕЙТРАЛЬНЫЙ"), (39, "ПОДОЗРИТЕЛЬНЫЙ"), (25, "ПОДОЗРИТЕЛЬНЫЙ"), (24, "НИЗКОЕ ДОВЕРИЕ"), (10, "НИЗКОЕ ДОВЕРИЕ"), (9, "КРИТИЧЕСКИЙ"), (1, "КРИТИЧЕСКИЙ")):
            self.assertEqual(reputation.level_name(score), name, score)
        self.assertEqual(self.db.read_sync(reputation.title, 1), "Новичок доверия")            # звание зависит и от выполненных заданий
        self.db.tx_sync(lambda c: c.execute("INSERT INTO rep_quests(user_id,quest,started_at,completed_count) VALUES(1,'honest_deals',0,2)"))
        self.assertEqual(self.db.read_sync(reputation.title, 1), "Проверенный торговец")
        self.set_score(2, 30)
        self.assertEqual(self.db.read_sync(reputation.title, 2), "Исправляющийся игрок")

    def test_deals_count_only_real_unique_pairs(self):
        self.assertIsNone(self.deal(1, 2, 999))                              # мелкая сделка
        self.assertIsNone(self.db.tx_sync(lambda c: reputation.record_deal(c, "market", "x", 1, 1, 5000, self.T0)))   # сам с собой
        d1 = self.deal(1, 2)
        self.assertEqual((self.sc(1), self.sc(2)), (71, 71))
        d2 = self.deal(2, 1, 6000, self.T0 + 3600)                           # та же пара в течение недели
        self.assertIsNotNone(d2)
        self.assertEqual((self.sc(1), self.sc(2)), (71, 71))
        self.deal(1, 2, 7000, self.T0 + 8 * 86400)                           # через неделю снова считается
        self.assertEqual(self.sc(1), 72)

    def test_daily_gain_cap(self):
        for partner in range(2, 9):
            self.deal(1, partner, 5000, self.T0 + partner)
        self.assertEqual(self.sc(1), 75)                                      # +5 в сутки максимум, дальше не растёт
        self.assertEqual(self.sc(8), 71)

    def test_review_rules_weights_and_caps(self):
        d = self.deal(1, 2)
        with self.assertRaises(GameError):
            self.db.tx_sync(reputation.review, 3, d, 5, "", self.T0)          # не участник
        with self.assertRaises(GameError):
            self.db.tx_sync(reputation.review, 1, d, 7, "", self.T0)
        r = self.db.tx_sync(reputation.review, 2, d, 5, "отлично", self.T0 + 60)
        self.assertEqual((r["target"], r["delta"]), (1, 2))
        self.assertEqual(self.sc(1), 73)
        with self.assertRaises(GameError):
            self.db.tx_sync(reputation.review, 2, d, 1, "передумал", self.T0 + 70)      # менять нельзя
        with self.assertRaises(GameError):
            self.db.tx_sync(reputation.review, 1, d, 5, "", self.T0 + 15 * 86400)       # окно 14 дней
        self.db.tx_sync(reputation.review, 1, d, 4, "", self.T0 + 80)
        self.assertEqual(self.sc(2), 72)
        # тот же игрок повторно оценивает того же партнёра: баллы меняются не чаще раза в 30 дней
        d2 = self.deal(1, 2, 5000, self.T0 + 9 * 86400)
        self.assertEqual(self.db.tx_sync(reputation.review, 2, d2, 5, "", self.T0 + 9 * 86400 + 5)["delta"], 0)
        # оценки игрока с низким доверием весят вдвое меньше
        self.set_score(5, 20)
        d3 = self.deal(3, 5)
        self.assertEqual(self.db.tx_sync(reputation.review, 5, d3, 5, "", self.T0 + 5)["delta"], 1)

    def test_mass_negative_reviews_cannot_destroy_reputation(self):
        before = self.sc(1)
        for reviewer in range(2, 8):
            d = self.deal(1, reviewer, 5000, self.T0 + reviewer * 10)
            self.db.tx_sync(reputation.review, reviewer, d, 1, "плохо", self.T0 + reviewer * 10 + 1)
        log_sum = self.db.read_sync(lambda c: c.execute("SELECT COALESCE(SUM(delta),0) FROM rep_log WHERE user_id=1 AND reason='review'").fetchone()[0])
        self.assertGreaterEqual(log_sum, -3)
        self.assertGreaterEqual(self.sc(1), before - 3 + 5 - 1)

    def test_mutual_review_ring_flagged(self):
        for i in range(3):
            d = self.deal(1, 2, 5000, self.T0 + i * 8 * 86400)
            self.db.tx_sync(reputation.review, 2, d, 5, "", self.T0 + i * 8 * 86400 + 1)
            self.db.tx_sync(reputation.review, 1, d, 5, "", self.T0 + i * 8 * 86400 + 2)
        self.assertIn("review_ring", {f["rule"] for f in self.db.tx_sync(adm.flags_open, 99)})

    def test_restrictions_by_score_enforced_everywhere(self):
        self.db.tx_sync(inventory.add_item, 1, "gasoline", 100)
        car = self.db.tx_sync(cars.buy_new, 1, "lada_granta")
        asset = self.db.tx_sync(lambda c: assets.mint(c, "coal_mine", 1, "т", 0, int(__import__("time").time())))
        lid = self.db.tx_sync(cars.list_car, 2, self.db.tx_sync(cars.buy_new, 2, "kia_rio"), 1000)       # чужое объявление для проверки покупки
        # 50: переводы до 100 000
        self.set_score(1, 50)
        with self.assertRaises(GameError):
            self.db.tx_sync(transfers.send_money, 1, 2, 150_000)
        self.db.tx_sync(transfers.send_money, 1, 2, 50_000)
        # 35: нельзя выставлять, можно покупать и ставить; переводы до 20 000
        self.set_score(1, 35)
        with self.assertRaises(GameError):
            self.db.tx_sync(transfers.send_money, 1, 2, 30_000)
        self.db.tx_sync(transfers.send_money, 1, 2, 10_000)
        for fn in (lambda c: auction.create(c, 1, "gasoline", 1, 100, 24, None, None, "", 1000), lambda c: market.create_offer(c, 1, "gasoline", 1, 100),
                   lambda c: cars.list_car(c, 1, car, 5000), lambda c: assets.list_asset(c, 1, asset, 5000, int(__import__("time").time()))):
            with self.assertRaises(GameError):
                self.db.tx_sync(fn)
        self.db.tx_sync(cars.buy_listing, 1, lid)                             # покупать можно
        # 15: заблокировано всё социальное
        self.set_score(1, 15)
        self.db.tx_sync(inventory.add_item, 2, "gasoline", 10)
        oid = self.db.tx_sync(market.create_offer, 2, "gasoline", 10, 100)
        for fn in (lambda c: transfers.send_money(c, 1, 2, 1), lambda c: transfers.send_item(c, 1, 2, "gasoline", 1), lambda c: market.buy(c, 1, oid, 1)):
            with self.assertRaises(GameError):
                self.db.tx_sync(fn)
        self.db.tx_sync(inventory.add_item, 2, "res_gold", 1)
        lot = self.db.tx_sync(lambda c: auction.create(c, 2, "res_gold", 1, 100, 24, 500, None, "", int(__import__("time").time())))
        with self.assertRaises(GameError):
            self.db.tx_sync(auction.bid, 1, lot, 100)
        with self.assertRaises(GameError):
            self.db.tx_sync(auction.buyout, 1, lot)
        # то, что остаётся доступным: сбор дохода, продажа NPC, сам профиль
        self.assertGreater(self.db.read_sync(lambda c: players.get_user(c, 1)["balance"]), 0)
        self.db.tx_sync(inventory.add_item, 1, "res_coal", 3)
        self.db.tx_sync(inventory.sell_ores, 1)
        # восстановление возвращает доступ
        self.set_score(1, 70)
        self.db.tx_sync(transfers.send_money, 1, 2, 30_000)
        # серьёзно: 5 — всё заблокировано
        self.set_score(1, 5)
        with self.assertRaises(GameError):
            self.db.tx_sync(transfers.send_money, 1, 2, 1)

    def test_admin_adjust_rules_and_review_removal(self):
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.rep_adjust, 99, 1, -5, "—")                 # причина обязательна
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.rep_adjust, 1, 2, -5, "x")                  # не персонал
        self.assertEqual(self.db.tx_sync(adm.rep_adjust, 99, 1, -10, "подтверждённое нарушение"), (70, 60))
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT action FROM admin_log ORDER BY id DESC LIMIT 1").fetchone()[0]), "rep_adjust")
        d = self.deal(1, 2)
        rid = self.db.tx_sync(reputation.review, 2, d, 1, "ложь", self.T0 + 5)["id"]
        s_before = self.sc(1)
        self.db.tx_sync(adm.rep_review_remove, 99, rid, "оценка не по делу")
        self.assertEqual(self.sc(1), s_before + 2)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.rep_review_remove, 99, rid, "ещё раз")
        self.assertNotIn(rid, [r["id"] for r in self.db.read_sync(reputation.reviews_of, 1)])
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT COUNT(*) FROM reviews WHERE id=?", (rid,)).fetchone()[0]), 1)   # запись сохранена
        for sql in ("DELETE FROM rep_log", "UPDATE rep_log SET delta=1", "DELETE FROM reviews", "DELETE FROM deals", "UPDATE deals SET amount=1"):
            with self.assertRaises(sqlite3.DatabaseError, msg=sql):
                self.db.tx_sync(lambda c, q=sql: c.execute(q))
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.tx_sync(lambda c: c.execute("UPDATE reputation SET score=500 WHERE 1=0 OR user_id=1"))

    def test_moderator_limits(self):
        self.user(60, "Мод")
        self.db.tx_sync(perms.set_role, 99, 60, "moderator")
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.rep_adjust, 60, 1, +5, "бонус")             # повышать нельзя
        self.db.tx_sync(adm.rep_adjust, 60, 1, -5, "мат в чате")
        self.assertEqual(self.sc(1), 65)
        a = self.db.tx_sync(reputation.appeal, 2, "меня оклеветали, прошу пересмотреть")
        with self.assertRaises(GameError):
            self.db.tx_sync(reputation.appeal, 2, "ещё одна апелляция подряд")
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.appeal_resolve, 60, a, True, 5, "ок")        # апелляции — не модератору
        self.db.tx_sync(adm.appeal_resolve, 99, a, True, 5, "проверено")
        self.assertEqual(self.sc(2), 75)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.appeal_resolve, 99, a, False, 0, "повтор")
        appeals, reports = self.db.tx_sync(adm.rep_queue, 99)
        self.assertEqual(appeals, [])

    def test_report_review(self):
        d = self.deal(1, 2)
        rid = self.db.tx_sync(reputation.review, 2, d, 2, "", self.T0 + 1)["id"]
        with self.assertRaises(GameError):
            self.db.tx_sync(reputation.report_review, 3, rid, "жалоба")     # не получатель
        with self.assertRaises(GameError):
            self.db.tx_sync(reputation.report_review, 1, rid, "  ")
        self.db.tx_sync(reputation.report_review, 1, rid, "оценка не по делу")
        with self.assertRaises(GameError):
            self.db.tx_sync(reputation.report_review, 1, rid, "ещё раз")
        self.assertEqual(len(self.db.tx_sync(adm.rep_queue, 99)[1]), 1)
        self.assertEqual(self.sc(1), 70 + 1 - 1)                             # жалоба сама репутацию не меняет и оценку не удаляет

    def test_path_quests_and_cooldown(self):
        items = {q["quest"]: q for q in self.db.tx_sync(reputation.path_progress, 1, self.T0)}
        self.assertFalse(items["honest_deals"]["ready"])
        with self.assertRaises(GameError):
            self.db.tx_sync(reputation.path_claim, 1, "honest_deals", self.T0)
        self.set_score(1, 40)
        for i, partner in enumerate((2, 3, 4, 5, 6)):
            self.deal(1, partner, 5000, self.T0 + 60 + i)
        q = {x["quest"]: x for x in self.db.tx_sync(reputation.path_progress, 1, self.T0 + 100)}["honest_deals"]
        self.assertTrue(q["ready"])
        before = self.sc(1)
        self.assertEqual(self.db.tx_sync(reputation.path_claim, 1, "honest_deals", self.T0 + 100), 3)
        self.assertEqual(self.sc(1), before + 3)
        with self.assertRaises(GameError):
            self.db.tx_sync(reputation.path_claim, 1, "honest_deals", self.T0 + 101)    # повторно сразу нельзя
        # только 2 разных партнёра — задание не засчитывается
        for i in range(5):
            self.deal(7, 8 if i % 2 else 3, 5000, self.T0 + 10 * 86400 + i * 8 * 86400)
        self.assertFalse({x["quest"]: x for x in self.db.tx_sync(reputation.path_progress, 7, self.T0 + 60 * 86400)}["honest_deals"]["ready"])
        # steady_play: 7 ежедневных бонусов после старта
        self.db.tx_sync(reputation.path_progress, 2, self.T0)
        for _ in range(7):
            self.db.tx_sync(counters.bump, 2, "daily_claimed")
        self.assertEqual(self.db.tx_sync(reputation.path_claim, 2, "steady_play", self.T0 + 5), 2)
        self.assertEqual(self.db.read_sync(reputation.quests_done, 2), 1)

    def test_clean_trader_blocked_by_bad_review(self):
        self.db.tx_sync(reputation.path_progress, 1, self.T0)
        last = None
        for i in range(10):
            last = self.deal(1, 2 + i % 6, 5000, self.T0 + 60 + i * 8 * 86400)
        self.assertTrue({x["quest"]: x for x in self.db.tx_sync(reputation.path_progress, 1, self.T0 + 90 * 86400)}["clean_trader"]["ready"])
        d = self.db.read_sync(lambda c: c.execute("SELECT * FROM deals ORDER BY id DESC LIMIT 1").fetchone())
        buyer = d["buyer_id"]
        self.db.tx_sync(reputation.review, buyer, d["id"], 1, "", d["created_at"] + 5)
        self.assertFalse({x["quest"]: x for x in self.db.tx_sync(reputation.path_progress, 1, self.T0 + 90 * 86400)}["clean_trader"]["ready"])

    def test_real_systems_create_deals(self):
        self.db.tx_sync(inventory.add_item, 1, "gasoline", 100)
        oid = self.db.tx_sync(market.create_offer, 1, "gasoline", 100, 100, 1000)
        self.db.tx_sync(market.buy, 2, oid, 100, 1000)                         # 10 000 G
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT kind FROM deals").fetchone()[0]), "market")
        self.assertEqual((self.sc(1), self.sc(2)), (71, 71))
        car = self.db.tx_sync(cars.buy_new, 3, "bmw_3")
        lid = self.db.tx_sync(cars.list_car, 3, car, 2_000_000)
        self.db.tx_sync(cars.buy_listing, 4, lid)
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT COUNT(*) FROM deals WHERE kind='car'").fetchone()[0]), 1)
        self.assertEqual(len(self.db.read_sync(reputation.pending_reviews, 4)), 1)
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])


class FixedRng:
    def __init__(self, value):
        self.value = value

    def random(self):
        return self.value


class TestTravelAndContracts(Base):
    T0 = 30_000_000

    def setUp(self):
        super().setUp()
        self.a, self.b = self.user(1, "A"), self.user(2, "B")
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1000000000, level=10"))

    def bal(self, u):
        return self.row(u)["balance"]

    def city(self, u):
        return self.row(u)["city"]

    def car(self, model="lada_granta", owner=1):
        return self.db.tx_sync(cars.buy_new, owner, model)

    def test_distances_are_symmetric_and_plausible(self):
        names = list(CITIES)
        for x in names:
            for y in names:
                if x != y:
                    self.assertEqual(travel.distance(x, y), travel.distance(y, x))
                    self.assertGreater(travel.distance(x, y), 100)
        self.assertTrue(600 < travel.distance("Москва", "Санкт-Петербург") < 900)
        self.assertGreater(travel.distance("Москва", "Владивосток"), 7000)
        self.assertEqual(len(names), 7)
        self.assertTrue(all("region" in v for v in CITIES.values()))

    def test_start_cost_time_lock_and_arrival(self):
        car = self.car("lada_granta")
        km = travel.distance("Москва", "Казань")
        before = self.bal(self.a)
        tid = self.db.tx_sync(travel.start, self.a, car, "Казань", self.T0, FixedRng(0.5))
        tr = self.db.read_sync(lambda c: c.execute("SELECT * FROM trips WHERE id=?", (tid,)).fetchone())
        self.assertEqual((tr["distance"], tr["cost"], tr["event"]), (km, km * 5, "none"))
        self.assertEqual(tr["arrives_at"] - tr["started_at"], int(km / 170 * 3600))
        self.assertEqual(self.bal(self.a), before - km * 5)
        self.assertEqual(self.db.read_sync(cars.get, car)["status"], "travel")
        # занятый автомобиль и сам игрок в пути
        spare = self.car("kia_rio")
        for fn in (lambda c: cars.list_car(c, self.a, car, 5000), lambda c: cars.transfer(c, self.a, self.b, car),
                   lambda c: auction.create_car(c, self.a, car, 1000, 24, None, None, "", self.T0), lambda c: cities.move(c, self.a, "Сочи"),
                   lambda c: travel.start(c, self.a, spare, "Сочи", self.T0, FixedRng(0.5)), lambda c: travel.start(c, self.a, car, "Сочи", self.T0)):
            with self.assertRaises(GameError):
                self.db.tx_sync(fn)
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])
        self.assertEqual(self.db.tx_sync(travel.settle_due, tr["arrives_at"] - 1), [])
        xp0 = self.row(self.a)["xp"]
        notes = self.db.tx_sync(travel.settle_due, tr["arrives_at"])
        self.assertEqual(len(notes), 1)
        self.assertEqual(self.db.tx_sync(travel.settle_due, tr["arrives_at"] + 99), [])           # один раз
        self.assertEqual((self.city(self.a), self.db.read_sync(cars.get, car)["status"], self.row(self.a)["xp"]), ("Казань", "owned", xp0 + 15))
        st = self.db.read_sync(counters.all_stats, self.a)
        self.assertEqual((st["trips_done"], st["km_driven"]), (1, km))
        self.db.tx_sync(cars.transfer, self.a, self.b, car)                                       # снова свободен
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_faster_class_costs_more_and_rules(self):
        slow, fast = self.car("lada_granta"), self.car("bugatti_chiron")
        s = travel.quote(self.db.read_sync(cars.get, slow), "Москва", "Санкт-Петербург")
        f = travel.quote(self.db.read_sync(cars.get, fast), "Москва", "Санкт-Петербург")
        self.assertLess(f["seconds"], s["seconds"])
        self.assertGreater(f["cost"], s["cost"])
        for args in (("Атлантида",), ("Москва",)):
            with self.assertRaises(GameError):
                self.db.tx_sync(travel.start, self.a, slow, args[0], self.T0)
        other = self.car("kia_rio", 2)
        with self.assertRaises(GameError):
            self.db.tx_sync(travel.start, self.a, other, "Казань", self.T0)                         # чужая машина
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=100 WHERE user_id=1"))
        with self.assertRaises(GameError):
            self.db.tx_sync(travel.start, self.a, slow, "Владивосток", self.T0)                     # не хватает на топливо
        self.assertEqual((self.db.read_sync(cars.get, slow)["status"], self.bal(self.a)), ("owned", 100))
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1000000000 WHERE user_id=1"))
        lid = self.db.tx_sync(cars.list_car, self.a, slow, 5000)
        with self.assertRaises(GameError):
            self.db.tx_sync(travel.start, self.a, slow, "Казань", self.T0)                          # на рынке

    def test_trip_events(self):
        car = self.car("kia_rio")
        base = travel.quote(self.db.read_sync(cars.get, car), "Москва", "Казань")
        t1 = self.db.tx_sync(travel.start, self.a, car, "Казань", self.T0, FixedRng(0.01))          # попутчик
        tr = self.db.read_sync(lambda c: c.execute("SELECT * FROM trips WHERE id=?", (t1,)).fetchone())
        self.assertEqual((tr["event"], tr["cost"]), ("bonus", base["cost"]))
        self.db.tx_sync(travel.settle_due, tr["arrives_at"])
        net = self.db.read_sync(lambda c: c.execute("SELECT SUM(delta) FROM ledger WHERE reason LIKE 'trip%'").fetchone()[0])
        self.assertEqual(net, -base["cost"] + base["cost"] // 2)
        t2 = self.db.tx_sync(travel.start, self.a, car, "Москва", self.T0 + 99999, FixedRng(0.05))  # платная трасса
        tr2 = self.db.read_sync(lambda c: c.execute("SELECT * FROM trips WHERE id=?", (t2,)).fetchone())
        self.assertEqual((tr2["event"], tr2["cost"]), ("toll", base["cost"] + base["cost"] // 5))
        self.db.tx_sync(travel.settle_due, tr2["arrives_at"])
        t3 = self.db.tx_sync(travel.start, self.a, car, "Казань", self.T0 + 300000, FixedRng(0.12))  # затор
        tr3 = self.db.read_sync(lambda c: c.execute("SELECT * FROM trips WHERE id=?", (t3,)).fetchone())
        self.assertEqual((tr3["event"], tr3["arrives_at"] - tr3["started_at"]), ("delay", base["seconds"] * 125 // 100))

    def test_race_one_trip_per_player(self):
        c1, c2 = self.car("kia_rio"), self.car("lada_vesta")
        ok, barrier = [], threading.Barrier(8)

        def w(i):
            barrier.wait()
            try:
                self.db.tx_sync(travel.start, self.a, [c1, c2][i % 2], "Казань", self.T0, FixedRng(0.5))
                ok.append(1)
            except GameError:
                pass
        ts = [threading.Thread(target=w, args=(i,)) for i in range(8)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len(ok), 1)
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_regional_prices(self):
        self.db.tx_sync(inventory.add_item, 1, "res_coal", 100)
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET city='Новосибирск' WHERE user_id=1"))
        self.assertEqual(self.db.tx_sync(inventory.sell_ores, 1)[0], 100 * 8 * 115 // 100)
        self.db.tx_sync(inventory.add_item, 1, "gasoline", 10)
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET city='Сочи' WHERE user_id=1"))
        self.assertEqual(self.db.tx_sync(inventory.sell_goods, 1)[0], 10 * 90 * 115 // 100)
        self.db.tx_sync(inventory.add_item, 1, "res_coal", 100)
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET city='Москва' WHERE user_id=1"))
        self.assertEqual(self.db.tx_sync(inventory.sell_ores, 1)[0], 800)                            # базовая цена
        for city, pr in CITY_PRICES.items():
            for pct in pr.values():
                self.assertTrue(90 <= pct <= 115, city)

    def test_contracts_rules_and_balance(self):
        vals = {r["id"]: r["value"] for r in self.db.read_sync(lambda c: c.execute("SELECT id,value FROM items").fetchall())}
        for code, city, title, item, qty, reward, rarity in CONTRACT_SEEDS:
            ratio = reward / (vals[item] * qty)
            self.assertTrue(1.1 <= ratio <= 1.5, f"{code}: {ratio:.2f}")
        cid = self.db.read_sync(lambda c: c.execute("SELECT id FROM city_contracts WHERE code='nsk_coal'").fetchone()[0])
        self.db.tx_sync(inventory.add_item, 1, "res_coal", 800)
        with self.assertRaises(GameError):
            self.db.tx_sync(contracts.deliver, 1, cid, self.T0)                                      # не в том городе
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET city='Новосибирск' WHERE user_id=1"))
        before, xp = self.bal(1), self.row(1)["xp"]
        res = self.db.tx_sync(contracts.deliver, 1, cid, self.T0)
        self.assertEqual((res["reward"], self.bal(1), self.db.read_sync(inventory.amount_of, 1, "res_coal"), self.row(1)["xp"]), (4000, before + 4000, 400, xp + 25))
        with self.assertRaises(GameError):
            self.db.tx_sync(contracts.deliver, 1, cid, self.T0 + 3600)                               # раз в сутки
        self.db.tx_sync(contracts.deliver, 1, cid, self.T0 + 86400)
        self.assertEqual(self.db.read_sync(inventory.amount_of, 1, "res_coal"), 0)
        with self.assertRaises(GameError):
            self.db.tx_sync(contracts.deliver, 1, cid, self.T0 + 3 * 86400)                          # нет товара: ничего не списалось
        self.assertEqual(self.bal(1), before + 8000)
        listing = self.db.read_sync(contracts.for_city, 1, "Новосибирск", self.T0 + 86400 + 60)
        self.assertGreater(listing[0]["wait"], 0)
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.tx_sync(lambda c: c.execute("DELETE FROM contract_runs"))
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_race_contract_delivered_once(self):
        cid = self.db.read_sync(lambda c: c.execute("SELECT id FROM city_contracts WHERE code='msk_fuel'").fetchone()[0])
        self.db.tx_sync(inventory.add_item, 1, "fuel_industrial", 2000)
        ok, barrier = [], threading.Barrier(8)

        def w():
            barrier.wait()
            try:
                self.db.tx_sync(contracts.deliver, 1, cid, self.T0)
                ok.append(1)
            except GameError:
                pass
        ts = [threading.Thread(target=w) for _ in range(8)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len(ok), 1)
        self.assertEqual(self.db.read_sync(inventory.amount_of, 1, "fuel_industrial"), 1800)

    def test_admin_contract_and_force_trip(self):
        cid = self.db.tx_sync(adm.contract_create, 99, "t1", "Казань", "Тест", "res_iron", 10, 300, "rare")
        for bad in (("t1", "Казань", "x", "res_iron", 1, 1, "rare"), ("t2", "Нигде", "x", "res_iron", 1, 1, "rare"), ("t3", "Казань", "x", "нет", 1, 1, "rare"),
                    ("t4", "Казань", "x", "res_iron", 0, 1, "rare"), ("t5", "Казань", "x", "res_iron", 1, 1, "мифик")):
            with self.assertRaises(GameError):
                self.db.tx_sync(adm.contract_create, 99, *bad)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.contract_create, 50, "t6", "Казань", "x", "res_iron", 1, 1, "rare")
        self.db.tx_sync(adm.contract_toggle, 99, cid, False)
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET city='Казань' WHERE user_id=1"))
        self.db.tx_sync(inventory.add_item, 1, "res_iron", 10)
        with self.assertRaises(GameError):
            self.db.tx_sync(contracts.deliver, 1, cid, self.T0)                                       # отключён
        car = self.car("kia_rio")
        tid = self.db.tx_sync(travel.start, 1, car, "Москва", int(time.time()), FixedRng(0.5))
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.trip_force, 50, tid, "x")
        notes = []
        self.db.tx_sync(adm.trip_force, 99, tid, "застряла", notes)
        self.assertEqual((self.city(1), self.db.read_sync(cars.get, car)["status"], len(notes)), ("Москва", "owned", 1))
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.trip_force, 99, tid, "ещё раз")
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])


class TestCorps(Base):
    def setUp(self):
        super().setUp()
        for i in range(1, 9):
            self.user(i, f"П{i}")
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1000000000, level=10"))
        self.t = int(time.time())
        self.old = self.t - 3 * 86400                                          # вступили давно: сегодняшние действия считаются

    def bal(self, u):
        return self.row(u)["balance"]

    def new(self, uid=1, name="Альфа Групп", logo="🦅"):
        return self.db.tx_sync(corps.create, uid, name, "тест", logo, self.old)

    def join(self, cid, uid, leader=1):
        iid = self.db.tx_sync(corps.invite, leader, uid, self.old)
        self.db.tx_sync(corps.respond_invite, uid, iid, True, self.old)

    def treasury(self, cid):
        return self.db.read_sync(corps.get, cid)["treasury"]

    def test_create_rules(self):
        cid = self.new()
        c = self.db.read_sync(corps.get, cid)
        self.assertEqual((c["name"], c["president_id"], c["logo"], c["level"], c["treasury"]), ("Альфа Групп", 1, "🦅", 1, 0))
        self.assertEqual(self.bal(1), 1000000000 - 1_000_000)
        for uid, name, logo in ((2, "ab", "🏛"), (2, "альфа ГРУПП", "🏛"), (2, "x" * 30, "🏛"), (2, "Хорошее имя", "👾"), (1, "Другая", "🏛")):
            with self.assertRaises(GameError, msg=name):
                self.db.tx_sync(corps.create, uid, name, "", logo)
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET level=2 WHERE user_id=2"))
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.create, 2, "Бета Групп")
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET level=10, balance=5 WHERE user_id=2"))
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.create, 2, "Бета Групп")
        self.assertEqual(self.bal(2), 5)
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=1000000000 WHERE user_id=2"))
        self.db.tx_sync(adm.rep_adjust, 99, 2, -40, "тест")
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.create, 2, "Бета Групп")
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_invites_requests_leave_kick_roles(self):
        cid = self.new()
        iid = self.db.tx_sync(corps.invite, 1, 2, self.old)
        for args in ((1, 2), (3, 4)):
            with self.assertRaises(GameError):
                self.db.tx_sync(corps.invite, *args, self.old)
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.respond_invite, 3, iid, True, self.old)
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.respond_invite, 2, iid, True, self.old + 4 * 86400)
        iid = self.db.tx_sync(corps.invite, 1, 2, self.old + 5 * 86400)
        self.db.tx_sync(corps.respond_invite, 2, iid, True, self.old + 5 * 86400)
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.respond_invite, 2, iid, True, self.old + 5 * 86400)
        rid = self.db.tx_sync(corps.request_join, 3, cid, "возьмите", self.old)
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.request_join, 3, cid, "", self.old)
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.respond_request, 2, rid, True)
        self.db.tx_sync(corps.set_role, 1, 2, "manager")
        self.assertEqual(self.db.tx_sync(corps.respond_request, 2, rid, True, self.old), 3)
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.set_role, 2, 3, "director")
        self.db.tx_sync(corps.set_role, 1, 3, "director")
        for target in (1, 3):
            with self.assertRaises(GameError):
                self.db.tx_sync(corps.kick, 3, target)
        self.db.tx_sync(corps.kick, 3, 2)
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.invite, 1, 2, self.t)                                 # кулдаун
        self.db.tx_sync(corps.invite, 1, 2, self.t + 2 * 86400)
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.leave, 1)
        self.db.tx_sync(corps.leave, 3, self.t)
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.request_join, 3, cid, "", self.t + 60)
        rid = self.db.tx_sync(corps.request_join, 3, cid, "", self.t + 90000)
        self.db.tx_sync(corps.respond_request, 1, rid, True, self.t + 90000)
        self.db.tx_sync(corps.transfer_presidency, 1, 3)
        self.assertEqual((self.db.read_sync(corps.membership, 3)["role"], self.db.read_sync(corps.membership, 1)["role"], self.db.read_sync(corps.get, cid)["president_id"]),
                         ("president", "vice", 3))

    def test_member_cap_and_one_corp_per_user(self):
        cid = self.new()
        for uid in range(2, 9):
            self.join(cid, uid)
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.create, 2, "Бета Групп")
        for uid in (9, 10, 11):
            self.user(uid, f"П{uid}")
        self.join(cid, 9)
        self.join(cid, 10)
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.invite, 1, 11, self.old)                              # предел 10 на 1 уровне

    def test_treasury_upgrade_businesses_and_log(self):
        cid = self.new()
        self.join(cid, 2)
        self.db.tx_sync(corps.deposit, 2, 5_000_000, self.old)
        self.db.tx_sync(corps.deposit, 1, 100_000, self.old)
        self.assertEqual(self.treasury(cid), 5_100_000)
        for fn in (lambda c: corps.deposit(c, 2, 0), lambda c: corps.upgrade(c, 2), lambda c: corps.buy_business(c, 2, "Ларёк")):
            with self.assertRaises(GameError):
                self.db.tx_sync(fn)
        self.assertEqual(self.db.tx_sync(corps.upgrade, 1, self.old), 2)
        self.assertEqual(self.treasury(cid), 4_100_000)
        for name in ("Ларёк", "Магазин", "Ларёк", "Ларёк"):
            self.db.tx_sync(corps.buy_business, 1, name, self.old)
        for name in ("Ларёк", "Нет"):
            with self.assertRaises(GameError):
                self.db.tx_sync(corps.buy_business, 1, name, self.old)
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.collect_businesses, 1, self.old + 10)
        t_after = self.old + 5 * 3600
        self.assertEqual(self.db.tx_sync(corps.collect_businesses, 1, t_after), 5 * (180 + 850 + 180 + 180))
        biz = self.db.read_sync(corps.businesses_of, cid, t_after)
        before = self.treasury(cid)
        self.assertEqual(self.db.tx_sync(corps.sell_business, 1, biz[0]["id"]), 1050)
        self.assertEqual(self.treasury(cid), before + 1050)
        for sql in ("UPDATE corporations SET treasury=-1", "DELETE FROM corp_log", "UPDATE corp_log SET amount=1"):
            with self.assertRaises(sqlite3.DatabaseError):
                self.db.tx_sync(lambda c, q=sql: c.execute(q))
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])
        self.db.tx_sync(lambda c: c.execute("UPDATE corporations SET treasury=treasury+7"))
        self.assertTrue(any("казна" in i for i in self.db.read_sync(antifraud.integrity_check)))

    def test_upgrade_needs_treasury_and_max_level(self):
        cid = self.new()
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.upgrade, 1)
        self.db.tx_sync(corps.deposit, 1, 500_000_000, self.old)
        for lvl in range(2, 11):
            self.assertEqual(self.db.tx_sync(corps.upgrade, 1), lvl)
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.upgrade, 1)

    def test_disband_distribution_and_name_reuse(self):
        cid = self.new()
        for uid in (2, 3):
            self.join(cid, uid)
        self.db.tx_sync(corps.deposit, 1, 100_001, self.old)
        self.db.tx_sync(corps.deposit, 2, 200_001, self.old)
        before = {u: self.bal(u) for u in (1, 2, 3)}
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.disband, 2)
        self.assertEqual(self.db.tx_sync(corps.disband, 1), 300_002)
        gains = [self.bal(u) - before[u] for u in (1, 2, 3)]
        self.assertEqual(gains, [100_001, 200_001, 0])
        self.assertIsNone(self.db.read_sync(corps.membership, 2))
        self.assertEqual(self.db.read_sync(corps.get, cid)["status"], "disbanded")
        self.new(1, "Альфа Групп")                                                      # название свободно
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_disband_blocked_by_businesses_and_admin_force(self):
        cid = self.new()
        self.db.tx_sync(corps.deposit, 1, 100_000, self.old)
        self.db.tx_sync(corps.buy_business, 1, "Ларёк", self.old)
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.disband, 1)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.corp_disband_admin, 99, cid, "—")
        self.db.tx_sync(corps.sell_business, 1, self.db.read_sync(corps.businesses_of, cid)[0]["id"])
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.corp_disband_admin, 5, cid, "нарушение")
        self.assertGreater(self.db.tx_sync(adm.corp_disband_admin, 99, cid, "нарушение правил"), 0)
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT action FROM admin_log ORDER BY id DESC LIMIT 1").fetchone()[0]), "corp_disband")
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.corp_disband_admin, 99, cid, "ещё раз")

    def test_weekly_quests_count_only_after_join_day(self):
        cid = self.new()
        self.join(cid, 2)
        self.join(cid, 3)
        self.db.tx_sync(corps.set_role, 1, 3, "director")
        q = {x["quest"]: x for x in self.db.read_sync(corps.quests_status, cid, self.t)}
        self.assertEqual((q["mine"]["target"], q["mine"]["progress"]), (450, 0))
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.claim_quest, 1, "mine", self.t)
        for uid in (1, 2, 3):
            self.db.tx_sync(counters.bump, uid, "mined_total", 150)
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.claim_quest, 2, "mine", self.t)                       # участник
        before = self.treasury(cid)
        self.assertEqual(self.db.tx_sync(corps.claim_quest, 3, "mine", self.t), 360_000)
        self.assertEqual(self.treasury(cid), before + 360_000)
        with self.assertRaises(GameError):
            self.db.tx_sync(corps.claim_quest, 1, "mine", self.t)                       # раз в неделю
        late = self.db.tx_sync(corps.create, 5, "Дельта Групп", "", "🏛", self.t)
        self.db.tx_sync(counters.bump, 5, "mined_total", 500)
        self.assertEqual({x["quest"]: x for x in self.db.read_sync(corps.quests_status, late, self.t)}["mine"]["progress"], 0)

    def test_weekly_championship_settles_once(self):
        a = self.new(1, "Альфа Групп")
        for u in (2, 3):
            self.join(a, u)
        b = self.db.tx_sync(corps.create, 4, "Бета Групп", "", "🔥", self.old)
        for u in (5, 6):
            self.join(b, u, leader=4)
        small = self.db.tx_sync(corps.create, 7, "Малая Групп", "", "💎", self.old)
        self.db.tx_sync(lambda c: c.execute("UPDATE corp_members SET joined_at=?", (self.t - 30 * 86400,)))
        prev = corps.week_day(self.t) - 7
        self.db.tx_sync(lambda c: c.execute("INSERT INTO stat_daily(user_id,day,key,value) VALUES(2,?,'income_collected',5000),(5,?,'ore_sold_value',9000),(7,?,'income_collected',99999)",
                                            (prev + 1, prev + 2, prev + 1)))
        notes = self.db.tx_sync(corps.settle_weekly, self.t)
        board = self.db.read_sync(corps.weekly_board, 5)[1]
        self.assertEqual([(r["name"], r["place"], r["score"], r["reward"]) for r in board], [("Бета Групп", 1, 9000, 2_000_000), ("Альфа Групп", 2, 5000, 1_000_000)])
        self.assertEqual((self.treasury(b), self.treasury(a), self.treasury(small), len(notes)), (2_000_000, 1_000_000, 0, 6))
        self.assertEqual(self.db.tx_sync(corps.settle_weekly, self.t), [])
        self.assertEqual(self.treasury(b), 2_000_000)
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.tx_sync(lambda c: c.execute("UPDATE corp_weekly SET reward=1"))

    def test_week_day_is_monday(self):
        import datetime
        for ts in (self.t, self.t - 86400 * 3, 1_700_000_000):
            d = datetime.datetime.fromtimestamp(corps.week_day(ts) * 86400, tz=datetime.timezone.utc)
            self.assertEqual(d.weekday(), 0)

    def test_corp_reputation_ceiling_and_ranking(self):
        def rep(c, uid, v):
            c.execute("INSERT OR REPLACE INTO reputation(user_id,score,updated_at) VALUES(?,?,0)", (uid, v))
        cid = self.new()
        self.db.tx_sync(rep, 1, 95)
        self.assertEqual(self.db.read_sync(corps.corp_reputation, cid, self.t), 60)     # новая (3 дня) и маленькая
        for u in (2, 3, 4, 5):
            self.join(cid, u)
        for u in (1, 2, 3, 4, 5):
            self.db.tx_sync(rep, u, 100)
        self.assertEqual(self.db.read_sync(corps.corp_reputation, cid, self.t), 80)     # 5 участников, но младше недели
        self.assertEqual(self.db.read_sync(corps.corp_reputation, cid, self.t + 7 * 86400), 100)
        self.db.tx_sync(corps.deposit, 1, 50_000, self.old)
        for kind in ("treasury", "members", "level", "contrib", "business"):
            self.assertEqual(self.db.read_sync(corps.ranking, kind, 10)[0]["id"], cid, kind)

    def test_race_same_name_and_double_accept(self):
        ok, barrier = [], threading.Barrier(6)

        def w(i):
            barrier.wait()
            try:
                self.db.tx_sync(corps.create, 1 + i, "Гонка Групп", "", "🏛", self.old)
                ok.append(1)
            except GameError:
                pass
        ts = [threading.Thread(target=w, args=(i,)) for i in range(6)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len(ok), 1)
        row = self.db.read_sync(lambda c: c.execute("SELECT id, president_id FROM corporations").fetchone())
        target = 8 if row["president_id"] != 8 else 7
        iid = self.db.tx_sync(corps.invite, row["president_id"], target, self.old)
        ok2, barrier2 = [], threading.Barrier(6)

        def v():
            barrier2.wait()
            try:
                self.db.tx_sync(corps.respond_invite, target, iid, True, self.old)
                ok2.append(1)
            except GameError:
                pass
        ts = [threading.Thread(target=v) for _ in range(6)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual((len(ok2), self.db.read_sync(corps.count, row["id"])), (1, 2))


class Seq:
    """«Кубик», выдающий заданные значения по очереди."""
    def __init__(self, *values):
        self.values = list(values)

    def random(self):
        return self.values.pop(0) if self.values else 0.999999

    def randint(self, a, b):
        return a


class TestPremium(Base):
    T0 = 40_000_000

    def setUp(self):
        super().setUp()
        self.db.tx_sync(credits.seed_items)
        self.db.tx_sync(cases.seed_items)
        self.a, self.b = self.user(1, "A"), self.user(2, "B")

    def money(self, u, v):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=? WHERE user_id=?", (v, u)))

    def give_credits(self, u, v):
        self.db.tx_sync(credits.adjust, u, v, "admin:test")

    def have(self, u, item):
        return self.db.read_sync(inventory.amount_of, u, item)

    def test_case_tables_are_complete_and_cannot_be_pumped(self):
        self.assertEqual(len(CASES), 10)
        vals = {r["id"]: r["value"] for r in self.db.read_sync(lambda c: c.execute("SELECT id,value FROM items").fetchall())}
        cars_ = {r["id"]: r for r in self.db.read_sync(lambda c: c.execute("SELECT * FROM car_models").fetchall())}
        for cid, (name, cur, price, limit, desc, table) in CASES.items():
            self.assertEqual(sum(r[0] for r in table), CASE_TOTAL, f"{cid}: шансы не 100%")
            self.assertAlmostEqual(sum(p for p, *_ in cases.chances(cid)), 100.0)
            self.assertGreater(limit, 0)
            ev_g = ev_cr = 0
            for w, kind, ref, amount in table:
                self.assertGreater(w, 0)
                p = w / CASE_TOTAL
                if kind == "money":
                    ev_g += p * amount
                elif kind == "credits":
                    ev_cr += p * amount
                elif kind == "item":
                    self.assertIn(ref, vals)
                    ev_g += p * vals[ref] * amount
                    if ref in CERTIFICATES:
                        ev_cr += p * CERTIFICATES[ref][2] * amount
                elif kind == "car":
                    self.assertIsNone(cars_[ref]["limit_total"], f"{cid}: лимитированная машина в кейсе")
                    ev_g += p * cars_[ref]["market_value"]
                elif kind == "vip":
                    self.assertIn(amount, VIP_LEVELS)
                    ev_cr += p * vip.value(amount) // 2 if cur == "CR" else 0
                else:
                    self.fail(kind)
            if cur == "G":
                self.assertLess(ev_g, price * 0.95, f"{cid}: кейс печатает деньги ({ev_g:.0f} из {price})")
            else:
                self.assertLess(ev_cr, price * 0.9, f"{cid}: кейс печатает кредиты ({ev_cr:.0f} из {price})")

    def test_certificates_exchange_and_not_npc_sellable(self):
        self.db.tx_sync(inventory.add_item, 1, "cert_common", 5)
        self.db.tx_sync(inventory.add_item, 1, "cert_gold", 1)
        with self.assertRaises(GameError):
            self.db.tx_sync(inventory.sell_goods, 1)
        self.assertEqual(self.db.tx_sync(credits.exchange, 1, "cert_common", 2), 20)
        self.assertEqual(self.db.tx_sync(credits.exchange, 1, "cert_gold", 1), 100)
        self.assertEqual((self.db.read_sync(credits.balance, 1), self.have(1, "cert_common")), (120, 3))
        for bad in (("cert_common", 4), ("cert_common", 0), ("res_coal", 1)):
            with self.assertRaises(GameError):
                self.db.tx_sync(credits.exchange, 1, *bad)
        with self.assertRaises(GameError):
            self.db.tx_sync(credits.adjust, 1, -121, "x")
        for sql in ("DELETE FROM credit_log", "UPDATE credit_log SET delta=1", "UPDATE users SET credits=-1"):
            with self.assertRaises(sqlite3.DatabaseError):
                self.db.tx_sync(lambda c, q=sql: c.execute(q))
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_rare_certificate_from_mine(self):
        finds = []
        self.db.tx_sync(lambda c: mining.mine(c, 1, Seq(0.0, 0.0), self.T0, None, finds))     # ресурс: уголь, находка: самый редкий
        self.assertEqual(finds, ["Секретный сертификат"])
        self.assertEqual(self.have(1, "cert_secret"), 1)
        finds = []
        self.db.tx_sync(lambda c: mining.mine(c, 1, Seq(0.0, 0.5), self.T0 + 100, None, finds))
        self.assertEqual(finds, [])
        self.assertEqual(sum(v[3] for v in CERTIFICATES.values()), 1061)                        # ~1 % на заход

    def test_vip_buy_upgrade_and_rules(self):
        with self.assertRaises(GameError):
            self.db.tx_sync(vip.buy, 1, 1)                                    # нет кредитов
        self.give_credits(1, 1000)
        self.assertEqual(self.db.tx_sync(vip.buy, 1, 1), 300)
        with self.assertRaises(GameError):
            self.db.tx_sync(vip.buy, 1, 1)                                    # повторно нельзя
        self.assertEqual(self.db.tx_sync(vip.buy, 1, 2), 400)                  # доплата разницы
        self.assertEqual((self.row(1)["vip"], self.db.read_sync(credits.balance, 1)), (2, 300))
        for lv in (1, 6, 9):
            with self.assertRaises(GameError):
                self.db.tx_sync(vip.buy, 1, lv)
        self.assertEqual(self.db.tx_sync(vip.grant, 1, 1, "case"), 150)        # дубль → компенсация
        self.assertEqual((self.row(1)["vip"], self.db.read_sync(credits.balance, 1)), (2, 450))
        self.assertEqual(self.db.tx_sync(vip.grant, 1, 6, "case"), 0)
        self.assertEqual(self.row(1)["vip"], 6)
        self.assertEqual([h["new_level"] for h in self.db.read_sync(vip.history, 1)], [6, 2, 1])
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.tx_sync(lambda c: c.execute("DELETE FROM vip_history"))

    def test_vip_transfer(self):
        with self.assertRaises(GameError):
            self.db.tx_sync(vip.transfer, 1, 2, self.T0)                       # нечего передавать
        self.db.tx_sync(vip.grant, 1, 3, "case", self.T0)
        for target in (1, 999):
            with self.assertRaises(GameError):
                self.db.tx_sync(vip.transfer, 1, target, self.T0 + 90000)
        with self.assertRaises(GameError):
            self.db.tx_sync(vip.transfer, 1, 2, self.T0 + 3600)                # меньше суток
        self.assertEqual(self.db.tx_sync(vip.transfer, 1, 2, self.T0 + 90000), 3)
        self.assertEqual((self.row(1)["vip"], self.row(2)["vip"]), (0, 3))
        with self.assertRaises(GameError):
            self.db.tx_sync(vip.transfer, 1, 2, self.T0 + 200000)
        self.db.tx_sync(vip.grant, 1, 2, "case", self.T0)
        with self.assertRaises(GameError):
            self.db.tx_sync(vip.transfer, 1, 2, self.T0 + 90000)               # у получателя выше
        self.assertEqual([h["kind"] for h in self.db.read_sync(vip.history, 2)], ["gift_in"])

    def test_vip_perks_apply_and_business_limit(self):
        self.money(1, 10_000_000)
        for _ in range(10):
            self.db.tx_sync(businesses.buy, 1, "Ларёк")
        with self.assertRaises(GameError):
            self.db.tx_sync(businesses.buy, 1, "Ларёк")                        # базовый лимит 10
        self.db.tx_sync(vip.grant, 1, 1, "case")
        for _ in range(5):
            self.db.tx_sync(businesses.buy, 1, "Ларёк")
        with self.assertRaises(GameError):
            self.db.tx_sync(businesses.buy, 1, "Ларёк")                        # бронза: 15
        t0 = self.db.read_sync(lambda c: c.execute("SELECT MAX(last_claim) FROM businesses").fetchone()[0])
        self.assertEqual(self.db.tx_sync(businesses.collect, 1, t0 + 3600), 15 * 180 * 105 // 100)
        level = self.row(1)["level"]
        self.assertEqual(self.db.tx_sync(rewards.claim_daily, 1, "2027-01-01"), (500 + level * 50) * 110 // 100)

    def test_vip_mine_and_production_bonus(self):
        self.db.tx_sync(vip.grant, 1, 6, "case")
        name, qty = self.db.tx_sync(mining.mine, 1, Seq(0.0, 0.1), self.T0)        # randint даёт 1; +35% → шанс +1
        self.assertEqual(qty, 2)
        self.money(1, 10_000_000)
        f = self.db.tx_sync(lambda c: assets.mint(c, "workshop", 1, "т", 0, self.T0))
        self.db.tx_sync(inventory.add_item, 1, "res_coal", 100)
        jid = self.db.tx_sync(assets.start_job, 1, f, "fuel", 1, self.T0)
        dur = self.db.read_sync(lambda c: c.execute("SELECT finish_at-started_at FROM production_jobs WHERE id=?", (jid,)).fetchone()[0])
        self.assertEqual(dur, 600 * 100 // 125)

    def test_buy_and_open_case_once(self):
        self.money(1, 1_000_000)
        with self.assertRaises(GameError):
            self.db.tx_sync(cases.open_case, 1, "bronze", "n0", self.T0)           # кейса нет
        self.db.tx_sync(cases.buy, 1, "bronze")
        self.db.tx_sync(cases.buy, 1, "bronze")
        self.assertEqual((self.row(1)["balance"], self.have(1, "case_bronze")), (900_000, 2))
        res = self.db.tx_sync(cases.open_case, 1, "bronze", "n1", self.T0, 0)      # первый ряд таблицы
        self.assertEqual((res["kind"], res["amount"], res["chance"]), ("money", 10_000, 35.0))
        with self.assertRaises(GameError):
            self.db.tx_sync(cases.open_case, 1, "bronze", "n1", self.T0, 0)        # повтор той же кнопки
        self.assertEqual((self.row(1)["balance"], self.have(1, "case_bronze")), (910_000, 1))
        res = self.db.tx_sync(cases.open_case, 1, "bronze", "n2", self.T0, CASE_TOTAL - 1)   # последний ряд: VIP
        self.assertEqual((res["kind"], self.row(1)["vip"]), ("vip", 1))
        self.assertEqual(len(self.db.read_sync(cases.history, 1)), 2)
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.tx_sync(lambda c: c.execute("UPDATE case_openings SET roll=1"))
        for bad in ("нет",):
            with self.assertRaises(GameError):
                self.db.tx_sync(cases.buy, 1, bad)
        with self.assertRaises(GameError):
            self.db.tx_sync(cases.buy, 1, "secret")                                # нет кредитов
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_pick_boundaries_car_compensation_and_news(self):
        table = CASES["bronze"][5]
        self.assertEqual(cases._pick(table, 0), table[0])
        self.assertEqual(cases._pick(table, 34999), table[0])
        self.assertEqual(cases._pick(table, 35000), table[1])
        self.assertEqual(cases._pick(table, CASE_TOTAL - 1), table[-1])
        self.money(1, 100_000_000)
        self.db.tx_sync(cases.buy, 1, "gold")
        res = self.db.tx_sync(cases.open_case, 1, "gold", "g1", self.T0, 59000)     # машина
        self.assertEqual(res["kind"], "car")
        self.assertEqual(self.db.read_sync(cars.get, res["car_id"])["model_id"], "bmw_3")
        self.give_credits(1, 20_000)
        self.db.tx_sync(cases.buy, 1, "secret")
        res = self.db.tx_sync(cases.open_case, 1, "secret", "s1", self.T0, CASE_TOTAL - 1)  # секретный VIP
        self.assertEqual(self.row(1)["vip"], 6)
        self.assertTrue(any("Редчайшая" in n["title"] for n in self.db.read_sync(news.latest, "record")[0]))
        self.db.tx_sync(cases.buy, 1, "vip")
        before = self.db.read_sync(credits.balance, 1)
        res = self.db.tx_sync(cases.open_case, 1, "vip", "v1", self.T0, 0)           # бронза при секретном → компенсация
        self.assertEqual((res["compensation"], self.db.read_sync(credits.balance, 1), self.row(1)["vip"]), (150, before + 150, 6))
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_daily_limit_and_race(self):
        self.money(1, 10 ** 9)
        for _ in range(7):
            self.db.tx_sync(cases.buy, 1, "gold")
        for i in range(5):
            self.db.tx_sync(cases.open_case, 1, "gold", f"d{i}", self.T0, 0)
        with self.assertRaises(GameError):
            self.db.tx_sync(cases.open_case, 1, "gold", "d5", self.T0 + 60, 0)
        self.db.tx_sync(cases.open_case, 1, "gold", "d6", self.T0 + 90000, 0)
        ok, barrier = [], threading.Barrier(8)

        def w():
            barrier.wait()
            try:
                self.db.tx_sync(cases.open_case, 1, "gold", "same", self.T0 + 200000, 0)
                ok.append(1)
            except GameError:
                pass
        ts = [threading.Thread(target=w) for _ in range(8)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual((len(ok), self.have(1, "case_gold")), (1, 0))

    def test_admin_credits_vip_and_sources(self):
        self.assertEqual(self.db.tx_sync(adm.credit_edit, 99, 1, 500, "приз"), 500)
        self.assertEqual(self.db.tx_sync(adm.credit_edit, 99, 1, -10_000), -500)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.credit_edit, 2, 1, 5)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.credit_edit, 99, 1, 0)
        self.db.tx_sync(adm.set_vip, 99, 1, 4)
        self.assertEqual(self.row(1)["vip"], 4)
        rows, _ = self.db.tx_sync(adm.player_history, 99, 1, "money", "a", 0)
        self.assertTrue(any(r["subject"] == "credits" for r in rows))
        cid = self.db.read_sync(lambda c: c.execute("SELECT id FROM city_contracts WHERE code='msk_crown'").fetchone()[0])
        self.db.tx_sync(inventory.add_item, 1, "jewelry_diamond", 50)
        self.assertEqual(self.db.tx_sync(contracts.deliver, 1, cid)["credits"], 40)
        self.assertEqual(self.db.read_sync(credits.balance, 1), 40)
        eid = self.db.tx_sync(adm.event_create, 99, "Кредитная гонка", "mined_total", 24)
        self.db.tx_sync(adm.event_reward, 99, eid, 1, 1, "credits", None, 75)
        self.db.tx_sync(adm.event_start, 99, eid)
        self.db.tx_sync(events.join, 1, eid)
        self.db.tx_sync(counters.bump, 1, "mined_total", 5)
        self.db.tx_sync(adm.event_end, 99, eid)
        self.assertEqual(self.db.read_sync(credits.balance, 1), 115)
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])


class TestProgressAndSeasons(Base):
    def setUp(self):
        super().setUp()
        self.db.tx_sync(credits.seed_items)
        for i in (1, 2, 3, 4):
            self.user(i, f"П{i}")
        self.t = int(time.time())
        self.day = self.t // 86400

    def bump(self, uid, key, n):
        self.db.tx_sync(counters.bump, uid, key, n)

    def bal(self, u):
        return self.row(u)["balance"]

    def test_catalog_has_many_unique_achievements(self):
        items = achievements.catalog_list()
        self.assertGreaterEqual(len(items), 50)
        self.assertEqual(len({a[0] for a in items}), len(items))
        self.assertGreaterEqual(len({a[1] for a in items}), 10)

    def test_achievement_awarded_once_from_real_data(self):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=0, bank=0 WHERE user_id=1"))
        self.assertEqual(self.db.tx_sync(achievements.check, 1), [])
        self.bump(1, "mined_total", 150)
        got = self.db.tx_sync(achievements.check, 1)
        self.assertEqual([a[0] for a in got], ["mined_total:100"])
        self.assertEqual(self.bal(1), 2000)
        self.assertEqual(self.db.tx_sync(achievements.check, 1), [])          # второй раз не выдаётся
        self.bump(1, "mined_total", 1000)
        self.assertEqual([a[0] for a in self.db.tx_sync(achievements.check, 1)], ["mined_total:1000"])
        self.assertEqual((self.bal(1), self.db.read_sync(credits.balance, 1)), (12_000, 5))
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.tx_sync(lambda c: c.execute("DELETE FROM achievements_got"))
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_daily_and_weekly_tasks(self):
        with self.assertRaises(GameError):
            self.db.tx_sync(achievements.claim_task, 1, "d_mine", self.t)
        self.bump(1, "mine_actions", 5)
        item = {x["id"]: x for x in self.db.read_sync(achievements.tasks, 1, self.t)}["d_mine"]
        self.assertTrue(item["ready"])
        before = self.bal(1)
        self.db.tx_sync(achievements.claim_task, 1, "d_mine", self.t)
        self.assertEqual(self.bal(1), before + 3000)
        with self.assertRaises(GameError):
            self.db.tx_sync(achievements.claim_task, 1, "d_mine", self.t)      # раз в день
        with self.assertRaises(GameError):
            self.db.tx_sync(achievements.claim_task, 1, "d_mine", self.t + 86400)   # новый день: прогресс с нуля
        with self.assertRaises(GameError):
            self.db.tx_sync(achievements.claim_task, 1, "нет", self.t)
        self.bump(1, "deals_done", 5)
        self.assertEqual(self.db.tx_sync(achievements.claim_task, 1, "w_deals", self.t)["credits"], 5)

    def test_task_race(self):
        self.bump(1, "mine_actions", 5)
        ok, barrier = [], threading.Barrier(8)

        def w():
            barrier.wait()
            try:
                self.db.tx_sync(achievements.claim_task, 1, "d_mine", self.t)
                ok.append(1)
            except GameError:
                pass
        ts = [threading.Thread(target=w) for _ in range(8)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len(ok), 1)

    def test_season_rules_scores_and_rewards(self):
        for args in (("", 5), ("x", 0), ("x", 999)):
            with self.assertRaises(GameError):
                self.db.tx_sync(seasons.start, *args)
        sid = self.db.tx_sync(seasons.start, "Осень", 7, self.t)
        with self.assertRaises(GameError):
            self.db.tx_sync(seasons.start, "Второй", 7, self.t)
        self.bump(1, "deals_done", 3)          # 150
        self.bump(2, "mine_actions", 10)       # 20
        self.bump(3, "events_joined", 2)       # 200
        self.db.tx_sync(lambda c: c.execute("INSERT INTO stat_daily(user_id,day,key,value) VALUES(4,?,'deals_done',999)", (self.day - 30,)))  # до сезона
        self.assertEqual([(r["user_id"], r["score"]) for r in self.db.read_sync(seasons.standings, sid)], [(3, 200), (1, 150), (2, 20)])
        self.assertEqual(self.db.read_sync(seasons.my_score, sid, 1), (2, 150))
        before = {u: self.bal(u) for u in (1, 2, 3, 4)}
        self.assertEqual(self.db.tx_sync(seasons.settle_due, self.t + 3600), [])      # ещё идёт
        notes = self.db.tx_sync(seasons.settle_due, self.t + 8 * 86400)
        self.assertEqual(len(notes), 3)
        self.assertEqual([self.bal(u) - before[u] for u in (3, 1, 2, 4)], [5_000_000, 3_000_000, 2_000_000, 0])
        self.assertEqual(self.db.read_sync(credits.balance, 3), 500)
        self.assertEqual(self.db.read_sync(inventory.amount_of, 3, f"trophy_s{sid}_1"), 1)
        self.assertEqual(self.db.read_sync(hall.records, "event_winner")[0]["user_id"], 3)
        with self.assertRaises(GameError):
            self.db.tx_sync(seasons.finish, sid)                                     # один раз
        self.assertEqual(self.db.tx_sync(seasons.settle_due, self.t + 9 * 86400), [])
        self.bump(2, "deals_done", 100)                                             # после завершения не меняет итоги
        self.assertEqual(self.db.read_sync(seasons.standings, sid)[0]["user_id"], 3)
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.tx_sync(lambda c: c.execute("UPDATE season_results SET score=1"))
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_admin_season_permissions(self):
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.season_start, 2, "x", 5)
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.season_finish, 99)
        self.db.tx_sync(adm.season_start, 99, "Зима", 5)
        self.assertEqual(self.db.tx_sync(adm.season_finish, 99), 0)
        self.assertEqual(self.db.read_sync(lambda c: c.execute("SELECT action FROM admin_log ORDER BY id DESC LIMIT 1").fetchone()[0]), "season_end")


class TestEstateAndGrid(Base):
    T0 = 50_000_000

    def setUp(self):
        super().setUp()
        for i in (1, 2, 3):
            self.user(i, f"П{i}")
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=5000000000, level=10"))

    def bal(self, u):
        return self.row(u)["balance"]

    def mint(self, tid, owner=1):
        return self.db.tx_sync(lambda c: assets.mint(c, tid, owner, "тест", 0, self.T0))

    def energy(self, u, n):
        self.db.tx_sync(inventory.add_item, u, "electricity", n)

    def test_catalog(self):
        types = {r["id"]: r for r in self.db.read_sync(lambda c: c.execute("SELECT * FROM asset_types").fetchall())}
        for tid, city in ESTATE_CITY.items():
            self.assertEqual(types[tid]["category"], "estate", tid)
        for city, (gid, tariff) in GRIDS.items():
            self.assertEqual((types[gid]["category"], types[gid]["limit_total"]), ("grid", 1))
            self.assertGreater(tariff, 15)                                          # выше цены NPC
        self.assertEqual((types["island_lagoon"]["limit_total"], types["island_guro"]["purchasable"]), (5, 0))

    def test_rent_upgrade_and_limits(self):
        aid = self.mint("flat_msk")
        before = self.bal(1)
        p = self.db.tx_sync(assets.collect, 1, aid, self.T0 + 10 * 3600)
        self.assertEqual((p["money"], p["upkeep"]), (30_000, 5_000))
        self.assertEqual(self.bal(1), before + 25_000)
        self.assertEqual(self.db.tx_sync(assets.collect, 1, aid, self.T0 + 100 * 3600)["money"], 72_000)   # не больше 24 ч
        self.db.tx_sync(assets.upgrade, 1, aid, self.T0 + 100 * 3600)
        self.assertEqual(self.db.tx_sync(assets.collect, 1, aid, self.T0 + 101 * 3600)["money"], 3_750)
        for _ in range(5):
            self.mint("island_lagoon")
        with self.assertRaises(GameError):
            self.mint("island_lagoon")
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_free_move_with_own_property(self):
        before = self.bal(1)
        self.db.tx_sync(cities.move, 1, "Казань")
        self.assertEqual(self.bal(1), before - 2500)
        self.db.tx_sync(cities.move, 1, "Москва")
        self.mint("flat_kzn")
        before = self.bal(1)
        self.db.tx_sync(cities.move, 1, "Казань")
        self.assertEqual((self.bal(1), self.row(1)["city"]), (before, "Казань"))
        self.db.tx_sync(cities.move, 2, "Казань")                                    # у другого платно

    def test_grid_sale_fee_capacity_and_rules(self):
        self.energy(2, 500_000)
        with self.assertRaises(GameError):
            self.db.tx_sync(grid.sell, 2, 100, self.T0)                             # сети нет
        gid = self.mint("grid_msk", 1)
        with self.assertRaises(GameError):
            self.mint("grid_msk", 2)                                                # одна на город
        b1, b2 = self.bal(1), self.bal(2)
        r = self.db.tx_sync(grid.sell, 2, 1000, self.T0)
        self.assertEqual((r["revenue"], r["fee"], r["net"]), (22_000, 2_200, 19_800))
        self.assertEqual((self.bal(1) - b1, self.bal(2) - b2), (2_200, 19_800))
        for bad in (0, -5, 500_000, 199_001):
            with self.assertRaises(GameError, msg=str(bad)):
                self.db.tx_sync(grid.sell, 2, bad, self.T0)
        self.db.tx_sync(grid.sell, 2, 199_000, self.T0 + 10)
        with self.assertRaises(GameError):
            self.db.tx_sync(grid.sell, 2, 1, self.T0 + 20)                          # мощность исчерпана
        self.db.tx_sync(grid.sell, 2, 1, self.T0 + 90000)                           # следующие сутки
        self.energy(1, 100)
        self.assertEqual(self.db.tx_sync(grid.sell, 1, 100, self.T0 + 90000)["fee"], 0)   # своя сеть без комиссии
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET city='Казань' WHERE user_id=2"))
        with self.assertRaises(GameError):
            self.db.tx_sync(grid.sell, 2, 1, self.T0 + 90000)                       # в Казани сети нет
        for sql in ("DELETE FROM grid_sales", "UPDATE grid_sales SET fee=0"):
            with self.assertRaises(sqlite3.DatabaseError):
                self.db.tx_sync(lambda c, q=sql: c.execute(q))
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_fee_control_ownership_change_and_listing(self):
        gid = self.mint("grid_msk", 1)
        for args in ((2, gid, 5), (1, gid, 21), (1, gid, -1), (1, 999, 5)):
            with self.assertRaises(GameError):
                self.db.tx_sync(grid.set_fee, *args)
        self.db.tx_sync(grid.set_fee, 1, gid, 20)
        self.energy(3, 2000)
        self.assertEqual(self.db.tx_sync(grid.sell, 3, 1000, self.T0)["fee"], 4_400)
        lid = self.db.tx_sync(assets.list_asset, 1, gid, 1_000_000, self.T0)
        with self.assertRaises(GameError):
            self.db.tx_sync(grid.sell, 3, 1, self.T0)                               # выставлена на продажу
        self.db.tx_sync(assets.buy_listing, 2, lid)
        self.assertEqual(self.db.tx_sync(grid.sell, 3, 1000, self.T0)["fee"], 2_200)    # у нового владельца — комиссия по умолчанию
        self.assertEqual(self.db.read_sync(lambda c: grid.info(c, 3, self.T0))["grid"]["owner_id"], 2)

    def test_race_capacity_never_exceeded(self):
        self.mint("grid_msk", 1)
        self.energy(2, 400_000)
        ok, barrier = [], threading.Barrier(8)

        def w():
            barrier.wait()
            try:
                self.db.tx_sync(grid.sell, 2, 60_000, self.T0)
                ok.append(1)
            except GameError:
                pass
        ts = [threading.Thread(target=w) for _ in range(8)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len(ok), 3)                                                # 3 × 60 000 ≤ 200 000
        self.assertEqual(self.db.read_sync(inventory.amount_of, 2, "electricity"), 220_000)


class TestCorpEventsAndMuseum(Base):
    def setUp(self):
        super().setUp()
        self.db.tx_sync(credits.seed_items)
        for i in range(1, 7):
            self.user(i, f"П{i}")
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=100000000, level=10"))
        old = int(time.time()) - 86400
        self.corps = []
        for president, member, name in ((1, 2, "Альфа Групп"), (3, 4, "Бета Групп"), (5, None, "Одиночка Групп")):
            cid = self.db.tx_sync(corps.create, president, name, "", "🏛", old)
            if member:
                iid = self.db.tx_sync(corps.invite, president, member, old)
                self.db.tx_sync(corps.respond_invite, member, iid, True, old)
            self.corps.append(cid)

    def make(self):
        eid = self.db.tx_sync(adm.event_create, 99, "Битва", "mined_total", 24, "", True)
        self.db.tx_sync(adm.event_reward, 99, eid, 1, 1, "money", None, 500_000)
        self.db.tx_sync(adm.event_reward, 99, eid, 2, 2, "money", None, 100_000)
        self.db.tx_sync(adm.event_start, 99, eid)
        return eid

    def bump(self, uid, n):
        self.db.tx_sync(counters.bump, uid, "mined_total", n)

    def treasury(self, cid):
        return self.db.read_sync(corps.get, cid)["treasury"]

    def test_rewards_money_only_and_membership_required(self):
        eid = self.make()
        with self.assertRaises(GameError):
            self.db.tx_sync(adm.event_reward, 99, eid, 3, 3, "item", "res_gold", 1)
        with self.assertRaises(GameError):
            self.db.tx_sync(events.join, 6, eid)                                    # без корпорации

    def test_corp_standings_and_single_payout(self):
        eid = self.make()
        a, b, solo = self.corps
        for uid in (1, 2, 3, 4, 5):
            self.db.tx_sync(events.join, uid, eid)
        for uid, n in ((1, 10), (2, 20), (3, 50), (4, 5), (5, 1000)):
            self.bump(uid, n)
        table = self.db.read_sync(events.standings, eid)
        self.assertEqual([(r["first_name"], r["score"]) for r in table], [("Бета Групп", 55), ("Альфа Групп", 30)])   # одиночка не в зачёте
        self.assertEqual(self.db.read_sync(events.place_of, eid, 2)[:2], (2, 30))
        notes = []
        self.db.tx_sync(adm.event_end, 99, eid, False, notes)
        self.assertEqual((self.treasury(b), self.treasury(a), self.treasury(solo)), (500_000, 100_000, 0))
        self.assertEqual(len(notes), 4)
        with self.assertRaises(GameError):
            self.db.tx_sync(events.finish, eid)
        self.db.tx_sync(corps.leave, 4)                                             # после финиша итоги не меняются
        self.assertEqual(self.db.read_sync(events.standings, eid)[0]["score"], 55)
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_leaving_corp_removes_contribution(self):
        eid = self.make()
        for uid in (1, 2, 3, 4):
            self.db.tx_sync(events.join, uid, eid)
        self.bump(4, 1000)
        self.db.tx_sync(corps.leave, 4)
        self.assertEqual([r["first_name"] for r in self.db.read_sync(events.standings, eid)], ["Альфа Групп"])

    def test_museum_sets_once(self):
        for model in museum.SETS["starter_cars"][2][:-1]:
            self.db.tx_sync(cars.buy_new, 1, model)
        with self.assertRaises(GameError):
            self.db.tx_sync(museum.claim_set, 1, "starter_cars")                    # не хватает одной
        self.db.tx_sync(cars.buy_new, 1, "vw_polo")
        before = self.row(1)["balance"]
        self.db.tx_sync(museum.claim_set, 1, "starter_cars")
        self.assertEqual((self.row(1)["balance"], self.db.read_sync(credits.balance, 1)), (before + 15_000, 5))
        with self.assertRaises(GameError):
            self.db.tx_sync(museum.claim_set, 1, "starter_cars")
        with self.assertRaises(GameError):
            self.db.tx_sync(museum.claim_set, 1, "нет")
        self.assertEqual(self.db.read_sync(achievements.earned, 1), {})             # коллекции не искажают счётчик достижений
        self.assertEqual(self.db.read_sync(museum.showcase, 1)["sets"], 1)
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_sets_reference_existing_things_and_are_modest(self):
        price = {r["id"]: r["price"] for r in self.db.read_sync(lambda c: c.execute("SELECT id,price FROM car_models").fetchall())}
        price.update({r["id"]: r["price"] for r in self.db.read_sync(lambda c: c.execute("SELECT id,price FROM asset_types").fetchall())})
        items = {r["id"] for r in self.db.read_sync(lambda c: c.execute("SELECT id FROM items").fetchall())}
        for sid, (name, kind, ids, money, cr) in museum.SETS.items():
            for x in ids:
                self.assertIn(x, items if kind == "item" else price, sid)
            if kind != "item":
                self.assertLess(money, sum(price[x] for x in ids) * 0.05, sid)


class TestBranches(Base):
    def setUp(self):
        super().setUp()
        self.user(1, "A")
        self.user(2, "B")
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET balance=10000000, level=10"))

    def city(self, name, uid=1):
        self.db.tx_sync(lambda c: c.execute("UPDATE users SET city=? WHERE user_id=?", (name, uid)))

    def rows(self):
        return self.db.read_sync(businesses.owned, 1)

    def test_bonus_is_moderate_and_covers_all_cities(self):
        self.assertEqual(set(BRANCH_BONUS), set(CITIES))
        self.assertEqual((min(BRANCH_BONUS.values()), max(BRANCH_BONUS.values()), BRANCH_BONUS["Москва"]), (0, 15, 0))

    def test_new_branch_gets_city_and_bonus_is_paid(self):
        self.city("Новосибирск")
        self.db.tx_sync(businesses.buy, 1, "Ларёк")
        row = self.rows()[0]
        self.assertEqual(row["city"], "Новосибирск")
        t = row["last_claim"] + 2 * 3600
        expect = BUSINESSES["Ларёк"]["income"] * 115 // 100 * 2
        s = self.db.read_sync(businesses.summary, 1, t)
        self.assertEqual((s[0]["pending"], s[0]["per_hour"]), (expect, expect // 2))
        self.city("Москва")                                                     # переезд владельца филиал не меняет
        self.assertEqual(self.db.tx_sync(businesses.collect, 1, t), expect)

    def test_legacy_business_keeps_old_income(self):
        self.city("Новосибирск")
        self.db.tx_sync(lambda c: c.execute("INSERT INTO businesses(user_id,name,level,last_claim) VALUES(1,'Ларёк',1,1000)"))
        self.assertEqual(self.db.tx_sync(businesses.collect, 1, 1000 + 3600), BUSINESSES["Ларёк"]["income"])

    def test_move_rules(self):
        self.db.tx_sync(businesses.buy, 1, "Ларёк")
        bid, t0 = self.rows()[0]["id"], self.rows()[0]["last_claim"]
        with self.assertRaises(GameError):
            self.db.tx_sync(businesses.move_branch, 1, bid, t0)                  # уже здесь
        self.city("Сочи")
        with self.assertRaises(GameError):
            self.db.tx_sync(businesses.move_branch, 1, bid, t0 + 3600)           # сначала собрать
        with self.assertRaises(GameError):
            self.db.tx_sync(businesses.move_branch, 2, bid, t0)                  # чужое
        before = self.row(1)["balance"]
        cost = self.db.tx_sync(businesses.move_branch, 1, bid, t0 + 60)
        self.assertEqual((cost, self.row(1)["balance"], self.rows()[0]["city"]), (BUSINESSES["Ларёк"]["price"] // 10, before - cost, "Сочи"))
        self.assertEqual(self.db.read_sync(businesses.movable, 1), [])
        self.assertEqual(self.db.read_sync(antifraud.integrity_check), [])

    def test_admin_snapshot_keeps_branch_city(self):
        self.city("Казань")
        self.db.tx_sync(businesses.buy, 1, "Ларёк")
        sid = self.db.tx_sync(adm.snapshot, 99, 1, "тест")
        self.db.tx_sync(lambda c: c.execute("UPDATE businesses SET city=NULL"))
        self.db.tx_sync(adm._restore, 99, "owner", 1, sid, "тест")
        self.assertEqual(self.rows()[0]["city"], "Казань")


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
