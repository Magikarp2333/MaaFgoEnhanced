"""Decision checks without a client, screenshot engine or device."""
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock

from agent.modules.events import lottery
from agent.modules.events.lottery import LotteryStep


class LotteryRuleTests(unittest.TestCase):
    def test_legacy_custom_only_import_still_loads_without_the_editor(self):
        code = """
import sys
sys.path.insert(0, sys.argv[1])
import lottery_action
from modules.events import lottery
assert lottery_action.lottery is lottery
assert lottery_action.LotteryResult.BOX_FULL.name == "BOX_FULL"
assert not {"battle_editor", "cv2", "numpy", "maa"} & sys.modules.keys()
"""
        custom = Path(__file__).resolve().parents[1] / "agent/custom"
        proc = subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", "-c", code, str(custom)],
                              capture_output=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf8", errors="replace"))

    def test_parse_and_exhaustion_need_a_confirmed_pool(self):
        self.assertEqual(lottery.parse_tickets(" 1，234,567 "), 1234567)
        for raw in (None, "", "1.0", "1张", "-1", "?"):
            self.assertIsNone(lottery.parse_tickets(raw))
        hit = Mock(return_value=True)
        for value in (None, 2, 3):
            self.assertFalse(lottery.insufficient_tickets(value, hit))
        hit.assert_not_called()
        self.assertTrue(lottery.insufficient_tickets(1, hit))
        hit.assert_called_once_with(lottery.POOL_RESTORED)
        self.assertFalse(lottery.insufficient_tickets(0, lambda node: False))

    def test_terminal_evidence_and_result_take_precedence_over_another_draw(self):
        self.assertIs(lottery.next_step(set()), LotteryStep.STOP)
        self.assertIs(lottery.next_step({"不确定"}), LotteryStep.STOP)
        for node in lottery.DRAW_NODES:
            hits = {node}
            self.assertIs(lottery.next_step(hits), LotteryStep.VERIFY_DRAW)
            for signal in (lottery.RESET, lottery.DRAW_NOTICE):
                self.assertIs(lottery.next_step(hits | {signal}), LotteryStep.CONTINUE)
            hits.update([lottery.DRAW_NOTICE, lottery.RESULT])
            self.assertIs(lottery.next_step(hits), LotteryStep.WAIT_RETURN)
            for signal in (lottery.INSUFFICIENT_TICKETS, lottery.INSUFFICIENT_DIALOG_DONE):
                self.assertIs(lottery.next_step(hits | {signal}), LotteryStep.EXHAUSTED)
        self.assertIs(lottery.next_step(set(lottery.STEP_NODES)), LotteryStep.BOX_FULL)

    def test_draw_evidence_short_circuits_ticket_ocr(self):
        read = Mock(side_effect=AssertionError("unexpected OCR"))
        for signal in (lottery.BOX_FULL, lottery.CURRENT_RESULT, lottery.RESULT_VISIBLE, lottery.DRAW_NOTICE):
            self.assertTrue(lottery.draw_confirmed(None, {signal}.__contains__, read))
        read.assert_not_called()
        self.assertFalse(lottery.result_closed({lottery.RESULT_VISIBLE}.__contains__))
        for signal in (lottery.POOL_RESTORED, lottery.BOX_FULL, lottery.DRAW_NOTICE):
            self.assertTrue(lottery.result_closed({signal}.__contains__))

    def test_only_a_reduced_known_balance_on_the_pool_confirms_a_draw(self):
        pool = {lottery.POOL_RESTORED}.__contains__
        for before, after in [(None, 0), (12, None), (12, 12), (12, 13)]:
            self.assertFalse(lottery.draw_confirmed(before, pool, lambda: after))
        self.assertFalse(lottery.draw_confirmed(12, lambda node: False, lambda: 2))
        self.assertTrue(lottery.draw_confirmed(12, pool, lambda: 2))
