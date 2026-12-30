"""换人只读已核实的编队与本地证据，梦火保留独立详情复核。"""
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch
from tempfile import TemporaryDirectory
from pathlib import Path
import json

import numpy as np

import formation_test_support  # noqa: F401 - 加载离线 Agent 注册适配
import bond_rotation_inspect as inspect
import bond_rotation_action as rotation
from bond_rotation_inspect import BondRecord, close_flame_detail, inspect_bonds, open_flame_detail
from core.accounts import bind
from modules.box.observations import Observations
from modules.bond.state import BondRotation


class InspectionTests(unittest.TestCase):
    def setUp(self):
        self.controller = Mock()
        self.context = Mock(tasker=NS(stopping=False))
        self.context.get_node_data.return_value = {}
        self.context.run_task.return_value = NS(status=NS(succeeded=True))
        self.context.run_recognition.return_value = NS(hit=True, best_result=NS(box=[757, 474, 60, 22]))

    def flame_read(self, slots, texts):
        self.context.run_recognition_direct.side_effect = [
            NS(hit=bool(text), best_result=NS(text=text)) for text in texts
        ]
        result = {}
        for slot in slots:
            a, b = inspect.inspect_confirmed_pair(self.context, self.controller, slot)
            result[slot] = a, a == b
        return result

    def steps(self):
        return [call.args[0] for call in self.context.run_task.call_args_list]

    def test_confirm_both_numbers_from_verified_slots_in_one_page_check(self):
        data = {100100: BondRecord((10, 11)), 100200: BondRecord((9, 10)), 100300: BondRecord((11, 11))}
        own = {6: 100100, 1: 100200, 2: 100300}
        with patch.object(inspect, "local_bond_records", return_value=data) as read:
            result = inspect_bonds(self.context, [6, 1, 2, 6], own=own, region="CN")
        self.assertEqual(result, {6: (10, False), 1: (9, False), 2: (11, True)})
        read.assert_called_once_with(region="CN")
        self.assertEqual(self.steps(), ["羁绊换人-等待编队编辑"])
        self.assertFalse(self.controller.method_calls)
        self.context.run_recognition_direct.assert_not_called()

    def test_unknown_slot_or_missing_record_never_opens_details(self):
        with patch.object(inspect, "local_bond_records", return_value={}):
            for own in ({}, {1: 100100}):
                with self.assertRaisesRegex(ValueError, "未核实|没有可核实"):
                    inspect_bonds(self.context, [1], own=own, region="CN")
        self.assertEqual(self.steps(), ["羁绊换人-等待编队编辑"])

    def test_settlement_max_requires_matching_previous_identity_and_does_not_invent_level(self):
        active = BondRotation({}, previous_ids={6: 100100}, max_slots=(6,))
        with patch.object(inspect, "local_bond_records", return_value={100100: BondRecord((9, 10))}):
            for previous in ({}, {6: 100200}, {6: 100100}):
                active.previous_ids = previous
                def read():
                    return inspect_bonds(self.context, [6], own={6: 100100}, region="CN",
                                         rotation=active, confirm=True)
                if previous.get(6) == 100100:
                    self.assertEqual(read(), {6: (None, True)})
                else:
                    with self.assertRaisesRegex(ValueError, "结算 MAX"):
                        read()
        self.assertEqual(self.steps(), ["羁绊换人-等待队伍确认"] * 3)

    def test_flame_requires_two_consistent_digit_pairs(self):
        self.assertEqual(self.flame_read([6], ["10/10", "10/11", "10/11"]), {6: (10, False)})
        self.assertEqual(self.controller.post_screencap.call_count, 3)
        self.assertEqual(self.steps().count("羁绊换人-确认页打开详情"), 1)

    def test_misread_separator_preserves_the_actual_digits(self):
        result = self.flame_read([1, 2, 3, 4, 5, 6], [
            "10110", "10/10", "11111", "11111", "11112", "11/12",
            "９１１０", "9 1 10", "12113", "12/13", "15115", "15/15",
        ])
        self.assertEqual(result, {1: (10, True), 2: (11, True), 3: (11, False),
                                  4: (9, False), 5: (12, False), 6: (15, True)})
        self.assertEqual(self.context.run_recognition_direct.call_count, 12)

    def test_misread_separator_with_story_cap_or_single_digit_level(self):
        self.assertEqual(self.flame_read([1, 2], ["515", "5/5", "1110", "1/10"]),
                         {1: (5, True), 2: (1, False)})

    def test_impossible_level_pair_or_invalid_separator_does_not_trigger(self):
        for text in ("1111", "1112", "1 1 12", "9115", "1010", "12111", "10116", "11x11", "11/111"):
            with self.subTest(text=text):
                self.assertEqual(self.flame_read([1], [text, text, "11/12", "11/12"]), {1: (11, False)})

    def test_unknown_screen_is_not_closed(self):
        self.context.run_recognition.return_value = NS(hit=False)
        with self.assertRaisesRegex(RuntimeError, "3号位的从者详情"):
            self.flame_read([3], [])
        self.context.run_recognition_direct.assert_not_called()
        self.assertNotIn("羁绊补齐-关闭从者详情", self.steps())

    def test_invalid_slot_never_starts(self):
        for invalid in (0, 7, None, True):
            with self.assertRaises(ValueError):
                inspect_bonds(self.context, [1, invalid], own={1: 100100}, region="CN")
        self.context.run_task.assert_not_called()

    def test_unconfirmed_edit_page_blocks_processing(self):
        self.context.run_task.return_value = None
        with self.assertRaisesRegex(RuntimeError, "编队编辑页"):
            inspect_bonds(self.context, [1], own={1: 100100}, region="CN")
        self.assertEqual(self.steps(), ["羁绊换人-等待编队编辑"])

    def test_stop_requested_during_read_never_sends_back(self):
        def cancel(**kwargs):
            self.context.tasker.stopping = True
            return {100100: BondRecord((9, 10))}
        with patch.object(inspect, "local_bond_records", side_effect=cancel):
            with self.assertRaisesRegex(RuntimeError, "任务已停止"):
                inspect_bonds(self.context, [1], own={1: 100100}, region="CN")
        self.assertEqual(self.steps(), ["羁绊换人-等待编队编辑"])

    def test_story_max_overrides_stale_box_without_entering_editor(self):
        with patch.object(inspect, "local_bond_records", return_value={100200: BondRecord((9, 10))}):
            result = inspect_bonds(self.context, [1, 6, 1], own={1: 100100, 6: 100200},
                                   region="CN", confirm=True, capped_ids={100100, 100200})
        self.assertEqual(result, {1: (None, True), 6: (None, True)})
        self.assertEqual(self.steps(), ["羁绊换人-等待队伍确认"])
        self.assertFalse(self.controller.method_calls)

    def test_flame_refuses_invalid_slot_or_level_before_long_press(self):
        for slot, level in [(0, 11), (7, 11), (True, 10), (4, 9), (1, 15), (1, 10.0)]:
            with self.assertRaises(ValueError):
                open_flame_detail(self.context, self.controller, slot, level)
        self.context.run_task.assert_not_called()

    def test_flame_must_start_on_quest_confirmation(self):
        self.context.run_task.return_value = None
        with self.assertRaisesRegex(RuntimeError, "队伍确认页"):
            open_flame_detail(self.context, self.controller, 5, 10)
        self.assertEqual(self.steps(), ["羁绊换人-等待队伍确认"])

    def test_flame_returns_to_team_without_reading_level_again(self):
        close_flame_detail(self.context, 1)
        self.context.run_recognition_direct.assert_not_called()
        self.assertEqual(self.steps()[-2:], ["羁绊换人-详情返回确认页", "羁绊换人-等待队伍确认"])

    def test_flame_requires_aligned_template_and_bright_blue_button_on_both_frames(self):
        image = np.zeros((720, 1280, 3), np.uint8)
        image[620:646, 1090:1190] = (200, 120, 40)
        image[628:634, 1090:1190] = 240
        self.controller.post_screencap.return_value.wait.return_value.get.return_value = image

        def read(*positions):
            positions = iter(positions)

            def recognize(name, frame):
                if name == "羁绊换人-详情等级标签":
                    return NS(hit=True, best_result=NS(box=[757, 505, 60, 22]))
                self.assertEqual(name, "羁绊换人-详情上限开放")
                x = next(positions, None)
                return NS(hit=x is not None, best_result=NS(box=[x, 620, 100, 24]))

            self.context.run_recognition.side_effect = recognize
            return open_flame_detail(self.context, self.controller, 6, 11)

        with self.assertRaisesRegex(RuntimeError, "上限开放"):
            read(1090, None, None)
        with self.assertRaisesRegex(RuntimeError, "上限开放"):
            read(1097, 1097)
        self.assertEqual(read(1090, 1090), (1123, 628, 32, 10))
        image[:] //= 2
        with self.assertRaisesRegex(RuntimeError, "上限开放"):
            read()
        self.context.run_recognition_direct.assert_not_called()
        self.assertNotIn("羁绊换人-详情返回确认页", self.steps())

class LocalBondTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.home, _ = bind(self.root, "123456789012")

    def test_bound_records_preserve_verified_max_and_unknown_levels(self):
        from battle_editor.weekly_progress import record
        rows = Observations("login")
        rows.rows["servants", "100100"] = {"bond_level": 8, "bond_limit": 10}
        rows.rows["servants", "100200"] = {"bond_level": 11, "bond_limit": 11}
        rows.rows["servants", "100300"] = {"bond_level": 9}
        rows.save(self.root, 0)
        self.assertEqual(inspect.local_bond_states(root=self.root), {100100: "available", 100200: "full"})
        self.assertEqual(inspect.local_bond_pair(100100, root=self.root), (8, 10))
        record(self.root, inspect.current(self.root)[1]["tag"], caps={100100, 100400})
        self.assertEqual(inspect.local_bond_states(root=self.root),
                         {100100: "full", 100200: "full", 100400: "full"})
        self.assertIsNone(inspect.local_bond_pair(100100, root=self.root))
        self.assertIsNone(inspect.local_bond_state(100300, root=self.root))
        self.assertEqual(inspect.local_bond_pair(100200, root=self.root), (11, 11))
        self.assertEqual(inspect.local_bond_states(region="JP", root=self.root), {})
        bind(self.root, "123456789013")
        self.assertEqual(inspect.local_bond_states(root=self.root), {})

    def test_only_complete_inventory_in_the_same_region_can_supply_missing_bonds(self):
        path = self.home / "config/Inventory/player_servants.json"
        data = dict(schema_version=1, kind="servants", region="CN", count=2, scan_complete=True,
                    servants=[dict(id=100100, bond_level=9, bond_limit=10),
                              dict(id=100200, bond_level=0, bond_limit=None)])
        path.write_text(json.dumps(data))
        self.assertEqual(inspect.local_bond_states(root=self.root), {100100: "available"})
        path.write_text(json.dumps(dict(data, region="JP")))
        self.assertEqual(inspect.local_bond_states(root=self.root), {})
        path.write_text(json.dumps(dict(data, scan_complete=False)))
        with self.assertRaises(ValueError):
            inspect.local_bond_states(root=self.root)

    def test_older_scan_cannot_override_full_inventory_record(self):
        rows = Observations("details")
        rows.rows["servants", "100100"] = {"bond_level": 8, "bond_limit": 10}
        rows.save(self.root, 1)
        path = self.home / "config/Inventory/player_servants.json"
        data = dict(schema_version=1, kind="servants", region="CN", count=1, scan_complete=True,
                    servants=[dict(id=100100, bond_level=10, bond_limit=10)])
        path.write_text(json.dumps(data))
        self.assertEqual(inspect.local_bond_state(100100, root=self.root), "full")

    def test_settlement_identity_and_local_box_rotate_only_known_slot_without_details(self):
        from bond_rotation_planner import rotation_slots
        from test_bond_rotation import document
        rows = Observations("login")
        rows.rows["servants", "103800"] = {"bond_level": 10, "bond_limit": 10}
        rows.rows["servants", "201300"] = {"bond_level": 4, "bond_limit": 10}
        rows.save(self.root, 0)
        plan = document(replaceNine=False, servantIds=[100300, 103800, 201300])
        active = BondRotation(plan, previous_ids={5: 100200}, max_slots=(5,), max_seen=True)
        edit = rotation._RotationEdit()
        edit.context = Mock(tasker=NS(stopping=False))
        edit.controller = Mock()
        edit.region, edit.grand_class = "CN", ""
        edit._prepare_target_templates = Mock()
        edit._cost = Mock(side_effect=[(85, 118), (76, 118)])
        edit._replace_local_servants = Mock(return_value=True)
        edit._detect_slots_stable = lambda: edit.expected
        with patch.object(inspect, "instance_root", return_value=self.root), \
                patch("bond_rotation_planner._inventory", return_value=(None, set())):
            result = edit._replace(plan, active)
        self.assertEqual(rotation_slots(result[0]), {1: 100100, 5: 201300})
        edit._replace_local_servants.assert_called_once_with(indices=[4])
        self.assertFalse(edit.controller.method_calls)
        self.assertEqual([call.args[0] for call in edit.context.run_task.call_args_list],
                         ["羁绊换人-等待编队编辑"] * 2)

    def test_unbound_switch_or_missing_candidate_does_not_verify_anyone(self):
        with patch.object(inspect, "current", side_effect=[(self.home, {"tag": "A"}), (self.root, None)]):
            with self.assertRaisesRegex(ValueError, "切换"):
                inspect.local_bond_states(root=self.root)
        self.assertEqual(inspect.local_bond_states(root=self.home), {})
        data = {100100: BondRecord((9, 10)), 100200: BondRecord((11, 11)), 100300: BondRecord(None),
                100400: BondRecord((10, 11))}
        with patch.object(rotation, "local_bond_records", return_value=data):
            blocked = rotation._blocked_candidates({"servantIds": list(data) + [100500],
                                                     "replaceMax": False, "replaceNine": True}, "CN")
        self.assertEqual(blocked, {100100, 100200, 100300, 100500})
