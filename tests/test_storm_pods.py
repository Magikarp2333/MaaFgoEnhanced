"""No device or account. Simulate shop receipts and the resource ledger."""
from collections import Counter
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]

from modules.farm.storm_pods import Offer, StormRun, usable_pods
from modules.rewards.refill import RefillUnconfirmed


class Screen:
    def __init__(self, stock, remaining, balance=1000):
        self.held = stock
        self.offer = Offer(remaining, balance)
        self.affordable = 9
        self.events = []
        self.leave_shop = Mock()

    def home(self, completed):
        self.events.append(("terminal", completed))
        return self.held

    def open_shop(self):
        assert self.held == 0
        self.events.append(("shop", self.held))
        return self.offer

    def prepare(self, offer, n):
        assert self.offer == offer
        self.events.append(("order", n))

    def confirm(self, offer, n):
        assert self.events[-1] == ("order", n)
        self.events.append(("pay", n))
        self.offer = offer.after(n)
        self.held = n
        return self.offer

    def stock(self):
        return self.held

    def enter(self, stock):
        assert self.held == stock
        self.events.append(("battle", stock))
        self.held = 0


class StormBudgetTests(unittest.TestCase):
    def simulate(self, stock, remaining, limit=40, balance=1000):
        screen = Screen(stock, remaining, balance)
        status = {}
        run = StormRun(limit, screen, status.update)
        done = 0
        while n := run.next_batch(done):
            done += n
        self.assertEqual(status["completed"], done)
        self.assertEqual(status["manaPrismsSpent"], balance-screen.offer.balance)
        self.assertEqual(status["stormPodsRemaining"], 0)
        self.assertEqual(status["stormShopRemaining"], screen.offer.remaining)
        self.assertEqual(status["stormPending"], 0)
        self.assertEqual(status["stormPodsBought"], done-stock)
        return screen, status

    def test_inventory_first_then_exact_partial_last_order(self):
        for stock, remaining, expected in (
                (2, 30, [2, 9, 9, 9, 3]), (9, 40, [9, 9, 9, 9, 9, 4]),
                (0, 40, [9, 9, 9, 9, 4]), (3, 0, [3]), (0, 0, []), (0, 1, [1])):
            with self.subTest(stock=stock, remaining=remaining):
                screen, status = self.simulate(stock, remaining)
                self.assertEqual([n for action, n in screen.events if action == "battle"], expected)
                self.assertEqual([n for action, n in screen.events if action == "pay"], expected[int(stock > 0):])
                self.assertEqual(status["stopReason"], "storm_depleted")
                self.assertEqual(status["manaPrismsSpent"], remaining * 10)

    def test_smaller_grant_and_insufficient_prisms_are_not_sold_out(self):
        for cap, balance, expected, reason in (
                (30, 999, 30, "storm_limit"), (1, 100, 1, "storm_limit"),
                (40, 137, 13, "storm_prisms_low"), (40, 4, 0, "storm_prisms_low")):
            screen, status = self.simulate(2, 40, cap, balance)
            self.assertEqual(status["stopReason"], reason)
            self.assertEqual(status["stormPodsBought"], expected)
            self.assertEqual(screen.offer.remaining, 40-expected)

    def test_remainder_of_apple_budget_not_original_grant(self):
        policy = SimpleNamespace(apples=dict(gold=1, silver=1, copper=1, blue=2), spent=Counter())
        self.assertEqual(usable_pods((5, 150), policy), 8)
        policy.spent.update(gold=1, silver=1, blue=2)
        self.assertEqual(usable_pods((29, 150), policy), 0)
        self.assertEqual(usable_pods((30, 150), policy), 1)
        screen = Screen(0, 30)
        screen.affordable = 1
        status = {}
        run = StormRun(30, screen, status.update)
        self.assertEqual(run.next_batch(0), 1)
        screen.affordable = 0
        self.assertEqual(run.next_batch(1), 0)
        self.assertEqual(status["stopReason"], "storm_ap_low")
        self.assertEqual(screen.offer.remaining, 29)

    def test_reject_unreadable_count_wrong_price_and_unexpected_stock(self):
        for stock in (True, -1, None, 10, "0"):
            screen = Screen(stock, 30)
            with self.assertRaises(ValueError):
                StormRun(30, screen, Mock()).next_batch(0)
            self.assertEqual(screen.events, [("terminal", 0)])
        for bad in (0, True, 10.0, 11):
            with self.assertRaises(ValueError):
                Offer(20, 300, bad)
        screen = Screen(2, 30)
        run = StormRun(30, screen, Mock())
        self.assertEqual(run.next_batch(0), 2)
        screen.held = 1
        with self.assertRaises(ValueError):
            run.next_batch(2)
        self.assertNotIn(("shop", 0), screen.events)

    def test_lost_confirmation_wrong_debit_inventory_or_remaining_are_never_retried(self):
        for problem in ("lost", "debit", "quantity", "inventory", "unknown"):
            screen = Screen(0, 40)
            status = {}
            run = StormRun(40, screen, status.update)

            def confirm(offer, n):
                self.assertEqual(status["stormPending"], 9)
                if problem == "lost":
                    raise RuntimeError("response missing")
                if problem == "debit":
                    return Offer(31, 911)
                if problem == "quantity":
                    return Offer(32, 910)
                screen.held = None if problem == "unknown" else 8
                return offer.after(n)

            screen.confirm = Mock(side_effect=confirm)
            with self.assertRaises((ValueError, RuntimeError)):
                run.next_batch(0)
            with self.assertRaises(ValueError):
                run.next_batch(0)
            screen.confirm.assert_called_once()
            self.assertEqual(status["stopReason"], "storm_exchange_unconfirmed")
            self.assertEqual(status["stormPending"], 9)
            self.assertEqual(status["manaPrismsSpent"], 0)

    def test_refill_stop_after_purchase_keeps_receipt_and_never_buys_again(self):
        screen = Screen(0, 40)
        screen.enter = Mock(side_effect=RefillUnconfirmed("unavailable"))
        status = {}
        run = StormRun(40, screen, status.update)
        with self.assertRaises(RefillUnconfirmed):
            run.next_batch(0)
        with self.assertRaises(ValueError):
            run.next_batch(0)
        self.assertEqual(status["stopReason"], "refill_stopped")
        self.assertEqual((status["stormPodsBought"], status["manaPrismsSpent"]), (9, 90))
        self.assertEqual((status["stormPending"], status["stormPodsRemaining"]), (0, 9))
