"""Offline decisions only. No game client, payment, or controller."""
from collections import Counter
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from agent.modules.rewards import exchange, giftbox, refill, tickets


class RewardTests(unittest.TestCase):
    def test_both_import_layouts_work_without_site_packages(self):
        code = """
from importlib import import_module
import sys
sys.path.insert(0, sys.argv[1])
original = sys.path.copy()
for name in ("exchange", "giftbox", "refill", "tickets"):
    import_module(sys.argv[2] + ".rewards." + name)
assert sys.path == original
assert not any(set(key.split(".")) & {"maa", "numpy", "cv2", "custom", "battle_editor"} for key in sys.modules)
"""
        root = Path(__file__).resolve().parents[1]
        for path, name in [(root, "agent.modules"), (root / "agent", "modules")]:
            with self.subTest(name=name):
                result = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", code, str(path), name],
                                        capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_unknown_capacity_does_not_prove_space(self):
        before = giftbox.parse_capacity("390／400件")
        self.assertIsNone(giftbox.parse_capacity("401/400"))
        self.assertEqual(giftbox.claim_progress(before, None, True), (True, False))
        self.assertEqual(giftbox.claim_progress(before, (380, 410), True), (True, False))
        self.assertEqual(giftbox.claim_progress(before, (390, 400), True), (False, False))
        self.assertEqual(giftbox.claim_progress(before, (389, 400), False), (True, True))
        state = dict(bag_full=True, sold=True, confirmed_space=False, received_any=False, gift_count=(400, 400))
        self.assertIs(giftbox.after_cleanup(**state), giftbox.CycleStep.RESUME_TIDY)
        self.assertIs(giftbox.after_cleanup(**{**state, "sold": False}), giftbox.CycleStep.BLOCKED)

    def test_threshold_and_batch_count_from_first_selection(self):
        config = giftbox.GiftSettings.from_attach({"keep4": True, "keep4_num": "3"})
        self.assertEqual(config.thresholds, (5, 3, 5))
        chosen = Mock(return_value=False)
        self.assertFalse(giftbox.should_pick(3, config.thresholds[1], chosen))
        chosen.assert_not_called()
        self.assertTrue(giftbox.should_pick(2, config.thresholds[1], chosen))
        batch = giftbox.GiftBatch()
        batch.record_pick(8)
        batch.record_pick(17)
        self.assertEqual((batch.picked, batch.first_page), (2, 8))
        self.assertIs(batch.observe(17, 310, [(1, 50, 2)], remaining=30, batch_limit=10), giftbox.ScanStep.SCROLL)
        self.assertIs(batch.observe(18, 320, [(1, 51, 2)], remaining=30, batch_limit=10), giftbox.ScanStep.SUBMIT)

    def test_stalled_scroll_is_not_proof_of_an_empty_list(self):
        for rows, edge, expected in [([], None, giftbox.ScanStep.STALLED),
                                     ([(0, 1, 5)], 402, giftbox.ScanStep.STALLED),
                                     ([(0, 1, 5)], None, giftbox.ScanStep.DONE)]:
            batch = giftbox.GiftBatch()
            for page in range(4):
                step = batch.observe(page, edge, rows, remaining=20, batch_limit=10)
                if step is not giftbox.ScanStep.SCROLL:
                    break
            self.assertIs(step, expected)
        self.assertFalse(giftbox.sale_confirmed(True, 1, lambda: 1))
        self.assertTrue(giftbox.sale_confirmed(True, 1, lambda: 2))

    def test_shop_disallows_duplicate_or_unreadable_payment(self):
        state = exchange.PageScan(after_scroll=300)
        self.assertFalse(state.valid_position(300))
        self.assertTrue(state.valid_position(310))
        self.assertFalse(state.stable(310, (1, 2)))
        self.assertTrue(state.stable(310, (1, 2)))
        previous = SimpleNamespace(count=5)
        item = SimpleNamespace(same_item=lambda other: other is previous)
        for count, expected in [(None, exchange.OfferStatus.UNREADABLE),
                                (5, exchange.OfferStatus.AWAIT_UPDATE), (4, item)]:
            remaining = Mock(return_value=count)
            self.assertIs(state.first_offer([1, 2], remaining, lambda y, n: item,
                                            purchased=previous, skipped=[]), expected)
            remaining.assert_called_once_with(1)

    def test_shop_confirmation_requires_unique_and_limited_offer(self):
        self.assertEqual(exchange.parse_remaining("２ 回"), 2)
        self.assertIsNone(exchange.parse_remaining("２"))
        self.assertIsNone(exchange.dialog_kind(True, True))
        self.assertIsNone(exchange.button_enabled(160, 230))
        self.assertFalse(exchange.verified_offer(exchange.QUANTITY, matches_name=lambda: True, unlimited=lambda: True))
        self.assertFalse(exchange.verified_offer(exchange.DIRECT, matches_name=lambda: False, unlimited=lambda: False))
        with self.assertRaises(exchange.ExchangeError):
            exchange.next_step(False, 500, 3, 3)

    def test_explicit_apple_order_never_falls_back_to_stones(self):
        self.assertNotIn("colorful", refill.refill_order("silver", None, maximize=False, protected=False))
        settings = {"slot1": "gold", "slot2": "none", "slot3": "gold", "slot4": "blue"}
        self.assertEqual(refill.priority_order(settings), ("gold", "blue"))
        with self.assertRaises(refill.RefillUnconfirmed):
            refill.priority_order({**settings, "slot2": "colorful"})
        budget = SimpleNamespace(apples={"gold": 1, "silver": 2}, spent=Counter(gold=1))
        self.assertEqual(refill.budget_order(settings, budget), ["silver"])
        with self.assertRaises(refill.RefillUnconfirmed):
            refill.refill_order("custom", ["silver"], maximize=True, protected=True)

    def test_reserves_need_two_agreeing_readings_above_floor(self):
        self.assertEqual(refill.parse_stock("１，０１０個所持", "silver", cn=False), 1010)
        with self.assertRaises(refill.ListUnconfirmed):
            refill.parse_stock("0个持有", "copper", cn=True)
        self.assertFalse(refill.stock_depleted("gold", (None, None), protected=False))
        reserves = {"gold": 10}
        self.assertTrue(refill.above_reserve("gold", [11, 11], reserves))
        self.assertFalse(refill.above_reserve("gold", [10, 10], reserves))
        for readings in ([12], [12, 11], [0, 0], [None, None]):
            with self.assertRaises(refill.RefillUnconfirmed):
                refill.above_reserve("gold", readings, reserves)
        with self.assertRaises(refill.RefillUnconfirmed):
            refill.above_reserve("colorful", [11, 11], {"colorful": 10})
        pattern = refill.single_confirmation("silver", cn=True)["expected"]
        self.assertRegex("白银果实的消耗数：1个", pattern)
        self.assertNotRegex("白银果实的消耗数：11个", pattern)

    def test_ticket_budget_requires_single_confirmed_completion(self):
        for value in (True, 0, "10000", "1.2", None):
            self.assertIsNone(tickets.summon_count(value))
        batch = tickets.TicketBatch(tickets.summon_count("1"))
        for success, hits in [(False, 1), (True, 0), (True, 2)]:
            self.assertFalse(batch.confirm(success, hits))
        self.assertEqual(batch.completed, 0)
        self.assertTrue(batch.confirm(True, 1))
        self.assertFalse(batch.confirm(True, 1))
        self.assertEqual(batch.completed, 1)
