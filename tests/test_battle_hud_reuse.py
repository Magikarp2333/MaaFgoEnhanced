"""Bounded, numeric-only reuse for the read-only battle display."""
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from battle.core.enums import Scene
from battle.core.models import BattleState, Confidence
from battle.perception import battle_hud as hud, config, perception
from battle.runtime import runtime


class HudReuseTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((720, 1280, 3), np.uint8)
        self.ctx = NS(tasker=NS(stopping=False), run_recognition=Mock(return_value=NS(hit=False)))
        self.cache = {}

    def sample(self, scene=Scene.MAIN_BATTLE):
        return hud.read_hud(self.ctx, self.frame, BattleState(scene, Confidence(1), (), (), ()), cache=self.cache)

    def test_pixel_changes_scope_and_mutable_buffers(self):
        region = self.enterContext(patch.object(config, "card_region", return_value="CN"))
        wave = self.enterContext(patch.object(hud, "read_battle_wave", return_value=(1, 3)))
        counter = self.enterContext(patch.object(hud, "_counter", return_value=0))
        self.enterContext(patch.object(hud, "_turn", return_value=1))
        self.enterContext(patch.object(hud, "_enemies", return_value=([], None)))
        self.enterContext(patch.object(hud, "_skills", return_value=[]))
        occupied = self.enterContext(patch.object(perception, "occupied_frontline_slots", return_value=(1,)))
        hp = self.enterContext(patch.object(hud, "_number", return_value=1000))
        np_read = self.enterContext(patch.object(hud, "_np_reading", return_value=(0, None)))
        self.sample()
        self.frame[300, 500] = 100
        self.assertEqual(self.sample()["criticalStars"], 0)
        self.assertEqual((wave.call_count, counter.call_count, hp.call_count, np_read.call_count), (1, 2, 1, 1))
        self.assertEqual(occupied.call_count, 2)
        # Single pixel in an alternate crop, outside the primary rectangle.
        self.frame[647, 225, 1] = 1
        self.frame[617, 200, 0] = 1
        self.frame[8, 875, 2] = 1
        self.sample()
        self.assertEqual((wave.call_count, counter.call_count, hp.call_count, np_read.call_count), (2, 2, 2, 2))
        self.frame[665, 1011] = 1
        self.sample()
        self.assertEqual(counter.call_count, 3)
        self.sample(Scene.COMMAND_SELECTION)
        self.sample()
        self.assertEqual(wave.call_count, 3)
        region.return_value = "JP"
        self.sample()
        self.assertEqual(wave.call_count, 4)
        occupied.return_value = ()
        self.assertFalse(self.sample()["servants"])

    def test_failures_are_never_negative_cached_or_replaced_by_old_values(self):
        read = Mock(side_effect=[1, None, (None, "ocr_disagreement"), 2])
        def lookup():
            return hud._read_digits(self.cache, self.frame, (0, 0, 3, 3), read)
        self.assertEqual(lookup(), 1)
        self.frame[0, 0] = 1
        self.assertIsNone(lookup())
        self.assertIsNone(lookup()[0])
        self.frame[0, 0] = 0
        self.assertEqual(lookup(), 2)
        self.assertEqual(lookup(), 2)
        self.assertEqual(len(self.cache), 1)

    def test_run_clears_cache_even_on_interruption(self):
        runner = object.__new__(runtime.AutoBattleRuntime)
        runner.farm_strict = True
        def interrupted():
            self.assertEqual(runner._hud_ocr, {})
            runner._hud_ocr["marker"] = 1
            raise RuntimeError("user stopped")
        runner._run_battle = interrupted
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "user stopped"):
                runner.run()
            self.assertIsNone(runner._hud_ocr)

    def test_no_np_ocr_on_flat_strip(self):
        self.assertEqual(hud._np_reading(self.ctx, self.frame, (225, 654, 69, 28)), (None, "not_visible"))
        self.ctx.run_recognition.assert_not_called()

    def gauge(self, slot):
        x = 250 * (slot - 1)
        self.frame[36:51, x+227:x+235] = hud._single_gauge_template()
        self.frame[52:54, x+91:x+137] = np.array([(42, 49, 59), (53, 63, 74)])[:, None]

    def test_sparse_gauges_check_count_and_refresh_target(self):
        self.gauge(1)
        self.gauge(3)
        selected = [3]
        def see(name, image, *args):
            self.assertNotIn(name, [config.ENEMY_NODE.format(slot=i) for i in (1, 2, 3)])
            return NS(hit=name == config.ENEMY_TARGET_NODE.format(slot=selected[0]))
        self.ctx.run_recognition.side_effect = see
        with patch.object(hud, "_number", return_value=4000) as hp:
            rows, target = hud._enemies(self.ctx, self.frame, remaining=2, cache=self.cache)
            self.assertEqual(([r["slot"] for r in rows], target), ([1, 3], 3))
            selected[0] = 1
            self.assertEqual(hud._enemies(self.ctx, self.frame, remaining=2, cache=self.cache)[1], 1)
            self.assertEqual(hp.call_count, 2)
        for count in (0, 1, 3, 4, None):
            self.assertIsNone(hud._single_gauges(self.frame, count))
        self.frame[52:54, 591:637] = 0
        self.assertIsNone(hud._single_gauges(self.frame, 1))
        with patch.object(hud, "_single_gauge_template", return_value=None):
            self.assertIsNone(hud._single_gauges(self.frame, 2))

    def test_special_layout_and_targeting_keep_native_checks(self):
        self.gauge(1)
        def see(name, image, *args):
            if name == config.DOUBLE_ROW_ENEMY_GAUGE_NODES[0]:
                x, y = config.DOUBLE_ROW_ENEMY_GAUGE_POINTS[4]
                return NS(hit=True, filtered_results=[NS(box=[x,y,7,13], score=.95)])
            return NS(hit=False)
        self.ctx.run_recognition.side_effect = see
        rows = perception._detect_enemies(self.ctx, self.frame, single_gauges={1: .99})
        self.assertEqual([r.slot for r in rows], [5])
        self.ctx.run_recognition.side_effect = None
        perception._detect_enemies(self.ctx, self.frame, slots=(1,), single_gauges={1: .99})
        self.assertIn(config.ENEMY_NODE.format(slot=1), [c.args[0] for c in self.ctx.run_recognition.call_args_list])
