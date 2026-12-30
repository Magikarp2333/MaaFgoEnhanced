"""Offline checks for the rules shared by native actions."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np
from maa.agent.agent_server import AgentServer

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]

from modules.battle.settings import battle_params
from modules.box.inventory import rank_cells

with patch.object(AgentServer, "custom_action", lambda *args: lambda cls: cls):
    import bond_completion_action as bond
    import box_action as box
    import servant_up_action as levelup


class SharedActionRules(unittest.TestCase):
    def test_inventory_keeps_best_while_bond_selection_preserves_copies(self):
        centers = [(10, 20), (20, 20), (30, 20), (40, 20)]
        variants = [("1", "a"), ("1", "b"), ("2", "c")]
        # Two skins of one ID may be close. A tie with a different ID is ambiguous.
        scores = np.array([[.99, .98, .1], [.1, .95, .2], [.97, .1, .96], [.1, .2, .93]])
        first, second, other = (.99, centers[0], "a"), (.95, centers[1], "b"), (.93, centers[3], "c")
        self.assertEqual(rank_cells(scores, centers, variants, bond.SERVANT_LIST_FEATURE_THRESHOLD,
                                    bond.SERVANT_LIST_FEATURE_MARGIN), {"1": first, "2": other})
        action = bond.CompleteBondFormation()
        action.sx = action.sy = 1
        templates = [(name, feature) for (_, name), feature in zip(variants, np.eye(3))]
        action._servant_templates = Mock(side_effect=lambda sid, **kw: templates[:2] if sid == 1 else templates[2:])
        candidates = [{"id": 1}, {"id": 2}]
        with patch.object(bond, "_visible_servant_list_features", return_value=(list(scores), centers)), \
             patch.object(bond, "_normalized_servant_list_feature", side_effect=lambda feature: feature):
            self.assertEqual(action._fast_servant_hits(None, candidates, copies_of="1"),
                             {"1": [first, second], "2": other})
            self.assertEqual(action._fast_servant_hits(None, candidates), {"1": second, "2": other})

    def test_bond_scan_returns_only_confirmed_positions_from_the_second_frame(self):
        action = bond.CompleteBondFormation()
        action._shot = Mock(side_effect=["first", "second"])
        previous = {"1": (.99, (10, 10), "a"), "2": (.95, (20, 20), "b")}
        current = {"1": (.95, (16, 4), "c"), "2": (.99, (20, 27), "b"), "3": (.99, (10, 10), "d")}
        action._fast_servant_hits = Mock(side_effect=[previous, current])
        with patch.object(bond.time, "sleep"):
            self.assertEqual(action._stable_servant_hits([]), ({"1": current["1"]}, "second"))

    def test_box_and_enhancement_use_the_same_scaled_center(self):
        gift, up = box.ExecuteBoxTask(), levelup.ExecuteServantUp()
        template = np.random.default_rng(14).integers(0, 256, (13, 15, 3), dtype=np.uint8)
        frame = np.zeros((40, 60, 3), dtype=np.uint8)
        frame[30:36, 51:58] = cv2.resize(template, (7, 6))
        for action in (gift, up):
            action.sx = action.sy = .5
            action._tpl = Mock(return_value="test")
            action._shot = Mock(return_value=frame)
        roi = (90, 54, 60, 50)
        with patch.object(box, "_read_tpl", return_value=template), \
             patch.object(levelup, "_read_tpl", return_value=template):
            self.assertEqual(gift._match("test", roi, img=frame)[1:], (54, 33))
            self.assertEqual(up._match("test", roi)[1:], (54, 33))
            self.assertEqual(gift._match_many("test", roi, .99, img=frame)[0][:2], (54, 33))
            for invalid in ((120, 0, 20, 20), (90, 54, 10, 10)):
                self.assertIsNone(gift._match("test", invalid, img=frame))
                self.assertEqual(gift._match_many("test", invalid, img=frame), [])
                self.assertIsNone(up._match("test", invalid))
            gift._shot.assert_not_called()

    def test_legacy_strategy_overrides_replace_lists_without_sharing_state(self):
        original = {"preferred_slots": [1], "opening_hand": {"enabled": False, "required_colors": ["B"]}}
        overrides = {"preferred_slots": [3], "opening_hand": {"enabled": True}}
        nodes = {"battle": {"attach": {"native_battle_config_node": "settings"}},
                 "settings": {"attach": {"native_battle_config": {}, "native_strategy_overrides": overrides}}}
        result = battle_params(nodes.get, "battle", {"card_policy": {"native_strategy": original}})
        native = result["card_policy"]["native_strategy"]
        self.assertEqual(native, {"preferred_slots": [3], "opening_hand": {"enabled": True, "required_colors": ["B"]}})
        native["preferred_slots"].clear()
        native["opening_hand"]["required_colors"].clear()
        self.assertEqual(overrides["preferred_slots"], [3])
        self.assertEqual(original["opening_hand"]["required_colors"], ["B"])
