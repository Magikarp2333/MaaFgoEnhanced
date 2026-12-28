"""Offline decisions for quest entry, event scrolling and story-specific routes."""
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock

from agent.modules.events.entry import EntryScroll
from agent.modules.navigation import ordeal
from agent.modules.story import interlude, seraph, StoryStopped


class NavigationRulesTests(unittest.TestCase):
    def test_native_imports_without_framework_or_editor(self):
        script = """
import sys
sys.path.insert(0, sys.argv[1])
from modules.events.entry import EntryScroll
from modules.navigation import ordeal
from modules.story import interlude, seraph
assert EntryScroll.start(2).visible
assert not {'maa', 'numpy', 'cv2', 'battle_editor', 'mfaalog'} & sys.modules.keys()
"""
        subprocess.run([sys.executable, "-I", "-S", "-B", "-c", script,
                        str(Path(__file__).resolve().parents[1] / "agent")], check=True, timeout=20)

    def test_event_scroll_uses_measured_motion_and_refuses_ambiguous_offsets(self):
        for invalid in (True, 0, -1, 1.0, "2"):
            with self.subTest(index=invalid), self.assertRaises(ValueError):
                EntryScroll.start(invalid)
        scroll = EntryScroll.start(4)
        self.assertEqual((scroll.target_y, scroll.anchor_y), (889, 549))
        self.assertTrue(scroll.advance(137))
        self.assertFalse(scroll.visible)
        self.assertEqual(scroll.anchor_y, 412)
        for uncertain in (None, 0, 19):
            self.assertFalse(scroll.advance(uncertain))
            self.assertEqual(scroll.target_y, 752)
        self.assertTrue(scroll.advance(177))
        self.assertTrue(scroll.visible)
        self.assertEqual(scroll.target_y, 575)

    def test_catalog_fallback_requires_prebattle_and_stopped_bbc(self):
        check = Mock(return_value=True)
        first = ordeal.MapBattleAttempt(started=True)
        self.assertIn("开战后", first.fallback_blocker("关", check))
        self.assertTrue(first.can_finish_bbc(check))
        second = ordeal.MapBattleAttempt(bbc_idle=False)
        self.assertIn("BBC", second.fallback_blocker("关", check))
        self.assertFalse(second.can_finish_bbc(check))
        check.assert_not_called()
        waiting = ordeal.MapBattleAttempt()
        self.assertIsNone(waiting.fallback_blocker("关", check))
        self.assertFalse(waiting.can_finish_bbc(check))
        self.assertIn("战前", waiting.fallback_blocker("关", lambda: False))

    def test_catalog_sources_use_the_same_item_and_quest(self):
        lines = [(38, 60, "チャ"), (27, 50, "力ボ"), (10, 52, "悪夢の")]
        label = ordeal.source_label(lines)
        self.assertEqual(ordeal.normalized(label), ordeal.normalized("悪夢のカボチャ"))
        config = {"quest": "关", "item": "item1", "item_name": "素材"}
        stages = ordeal.catalog_stages(config, ordeal.catalog_overrides(config))
        self.assertEqual([entry for entry, _, _ in stages], [
            "OrdealCall-图鉴-打开道具列表", "OrdealCall-图鉴-找道具", "OrdealCall-图鉴-找获取途径"])
        self.assertEqual(stages[1][1]["OrdealCall-图鉴-点关卡"]["template"], "ordealcall/关.png")
        self.assertEqual(ordeal.quest_entry(config), "OrdealCall-图鉴-进关卡")
        self.assertEqual(ordeal.quest_entry(dict(config, source_opens_map=True)), "OrdealCall-图鉴-星光之砂进关卡")


class MainInterludeRulesTests(unittest.TestCase):
    def test_voyage_needs_two_matching_higher_reads_and_respects_shadow_gate(self):
        watch = interlude.PointIncrease(111000)
        self.assertEqual(interlude.voyage_points("点数 111，000"), 111000)
        self.assertIsNone(interlude.voyage_points("?"))
        for current in (111000, 111000, 111200, None, 111200, 112000):
            self.assertFalse(watch.confirmed(current))
        self.assertTrue(watch.confirmed(112000))
        self.assertEqual(interlude.voyage_goal(None, 112000, True)[0], 113000)
        self.assertEqual(interlude.voyage_goal(None, 113300, True)[0], 113301)
        with self.assertRaises(StoryStopped):
            interlude.voyage_goal(None, None, True)
        with self.assertRaises(StoryStopped):
            interlude.voyage_goal(1200, 1200, False)

    def test_ooku_avoids_occlusions_and_rejected_branches_but_keeps_fallback(self):
        positions = [(200, 500), (540, 490), (650, 300), (800, 315), (770, 360)]
        ranked, hidden = interlude.ooku_candidates(positions, [(812, 324)], [(651, 300)])
        self.assertEqual((ranked, hidden), ([4], (540, 490)))
        self.assertEqual(interlude.ooku_candidates(positions[2:3], [], [(651, 300)])[0], [0])
        self.assertEqual(interlude.ooku_search_path((250, 430))[:3], list("左下上"))
        self.assertEqual(interlude.ooku_search_path((1050, 125))[:3], list("右上下"))

    def test_ooku_flower_detour_is_bounded(self):
        for text in ("0", "26", "?", "5/25"):
            with self.assertRaises(StoryStopped):
                interlude.flower_count(text)
        self.assertEqual(interlude.flower_route(4, None)[1][0], "第二层")
        self.assertEqual(interlude.flower_route(5, 1)[1][2], ("颜色奇怪的墙壁",))
        with self.assertRaises(StoryStopped):
            interlude.flower_route(4, len(interlude.FLOWER_PATHS) - 1)

    def test_seraph_key_explicit_opt_in_and_no_duplicate_purchase(self):
        title = "拥有钥匙甲＆钥匙乙后开放"
        self.assertEqual(seraph.required_keys(title, True, {"钥匙甲"}), ("钥匙乙",))
        self.assertEqual(seraph.map_nodes(True), ("深海电脑乐土-BB开放点",))
        for condition, enabled, held in ((title, False, set()), (title, True, {"钥匙甲", "钥匙乙"}),
                                         ("需要钥匙甲", True, set())):
            with self.assertRaises(StoryStopped):
                seraph.required_keys(condition, enabled, held)

    def test_seraph_mismatched_price_currency_and_receipt_all_stop(self):
        self.assertEqual(seraph.read_number("100，000", "QP"), 100000)
        self.assertEqual(seraph.KeyExchange("A", 600, 600).top_up, 0)
        plan = seraph.KeyExchange("A", 600, 399)
        self.assertEqual(plan.top_up, 300)
        seraph.require_currency(300, 300, 300000)
        plan.check_balance(399)
        plan.check_receipt(699)
        plan.check_price(600)
        plan.check_dialog("A", 600)
        for check, args in ((seraph.read_number, ("1,00", "QP")), (seraph.require_price, ("A", 150)),
                            (seraph.require_currency, (300, 300, 30000)), (plan.check_balance, (398,)),
                            (plan.check_receipt, (600,)), (plan.check_price, (500,)),
                            (plan.check_dialog, ("B", 600)), (plan.check_dialog, ("A", 500))):
            with self.subTest(check=check, args=args), self.assertRaises(StoryStopped):
                check(*args)
