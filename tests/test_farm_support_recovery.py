"""A rejected support is not sufficient evidence of an unpaid attempt."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent"))
from modules.farm.support_recovery import confirmed_rejection, verify_resources


class SupportRecoveryTests(unittest.TestCase):
    def test_receipt_requires_a_single_unstarted_attempt(self):
        receipt = dict(stopReason="support_unavailable", battle=1, requested=1, completed=0,
                       settledTurns=0, state=None, battleResult=None)
        self.assertTrue(confirmed_rejection(receipt))
        for key in receipt:
            self.assertFalse(confirmed_rejection({k: v for k, v in receipt.items() if k != key}))
        for field, value in dict(spent={"gold": 1}, drops={"x": 1}, _frames={"other": {}},
                                 wave=1, observedAt=3, requested=2, completed=False, battle=True,
                                 evidenceAt=0, planIndex=0, battleResult="victory").items():
            with self.subTest(field=field):
                self.assertFalse(confirmed_rejection({**receipt, field: value}))

    def test_only_plausible_regeneration_with_no_possible_entry_debit(self):
        stage = dict(ap=40, stormPods=1)
        home = dict(apCurrent=88, podsCurrent=5)
        verify_resources(stage, home, home, 40)
        verify_resources(stage, home, dict(home, apCurrent=90), 370)
        for elapsed, ap, pods in [(601, 88, 5), (30, 90, 5), (30, 87, 5), (30, 88, 4),
                                  (30, None, 5), (20, 88, None), (20, 88, True), (20, 88, 6)]:
            with self.subTest(elapsed=elapsed, ap=ap, pods=pods), self.assertRaises(RuntimeError):
                verify_resources(stage, home, dict(apCurrent=ap, podsCurrent=pods), elapsed)
        with self.assertRaises(RuntimeError):
            verify_resources(stage, {}, home, 20)
        # A single possible tick could hide payment for a 1 AP quest.
        with self.assertRaises(RuntimeError):
            verify_resources(dict(ap=1), home, home, 1)
        with self.assertRaises(RuntimeError):
            verify_resources(dict(ap=2), home, home, 301)
        verify_resources(dict(ap=2), dict(apCurrent=88), dict(apCurrent=88), 40)
