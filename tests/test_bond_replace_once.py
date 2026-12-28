"""Isolated reserve replacement with simulated page observations. No device."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import formation_test_support  # noqa: F401
from battle_editor.storage import EditorError
from maa.agent.agent_server import AgentServer

with patch.object(AgentServer, "custom_action", lambda *_: lambda cls: cls), \
     patch.object(AgentServer, "custom_recognition", lambda *_: lambda cls: cls):
    import bond_replace_once as action


def member(sid, eid, support=False):
    return {"svtId": sid, "supportType": "friend" if support else "none",
            "equip1": {"id": eid, "limitBreak": True}, "skillLvs": [9, 9, 9]}


class ReserveTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(action, "ROOT", self.root))
        self.file = self.root / "config/Battle/本机作业.json"
        self.file.parent.mkdir(parents=True)
        self.plan = {"team": {
            "onFieldSvts": [dict(member(704700, 9400480), grandSvt=True),
                            member(704700, 9400480, True), member(2800900, 9408060)],
            "backupSvts": [member(300500, 9401970), member(504300, 9408800),
                           member(500700, 9403990)]}, "actions": []}
        self.file.write_text(json.dumps(self.plan), "utf8")
        self.grant = {"installation": str(self.root), "project": self.file.name,
                      "sha256": hashlib.sha256(self.file.read_bytes()).hexdigest(),
                      "slot": 6, "servantId": 500700, "level": 10, "limit": 10,
                      "candidates": [501500], "expiresAt": int(time.time())+1200, "minNext": 15000}
        self.path = self.root / "config/Tactics/replace-once.json"
        self.path.parent.mkdir()
        self.write()
        self.context = Mock()
        self.context.tasker.stopping = False
        self.context.get_node_data.return_value = {"next": [], "on_error": [], "repeat": 1}
        self.inventory = self.enterContext(patch.object(action, "_inventory",
                                                       return_value=({501500, 501400, 300600}, set())))

    def write(self, **edits):
        self.path.write_text(json.dumps({**self.grant, **edits}), "utf8")

    def test_first_reserve_can_only_be_replaced_when_idle(self):
        self.write(slot=4, servantId=300500)
        self.assertEqual(action._authorization()[0]["slot"], 4)
        for extra in ({"delegate": {"replaceMemberIndexes": [[2, 0]]}},
                      {"actions": [{"type": "retire", "svt": 0}]},
                      {"delegate": {"maaTactics": {"turns": [{}]}}}):
            self.file.write_text(json.dumps({**self.plan, **extra}), "utf8")
            self.write(slot=4, servantId=300500, sha256=hashlib.sha256(self.file.read_bytes()).hexdigest())
            with self.assertRaisesRegex(ValueError, "4 号位"):
                action._authorization()

    def test_only_bound_current_local_reserves_and_known_whitelist(self):
        self.assertEqual(action._authorization(), (self.grant, self.plan))
        for change in ({"slot": 3}, {"level": 8}, {"level": 11}, {"limit": 9}, {"level": True},
                       {"servantId": 504300}, {"slot": 2, "servantId": 704700},
                       {"installation": str(self.root.parent)}, {"project": "../test.json"},
                       {"sha256": "0"*64}, {"expiresAt": 1}, {"minNext": -1}, {"other": 0},
                       {"candidates": [704700]}, {"candidates": [501500, 501500]}, {"candidates": [True]},
                       {"candidates": [800100]}, {"candidates": [300500]}, {"candidates": []}):
            self.write(**change)
            with self.subTest(change=change), self.assertRaises((EditorError, ValueError)):
                action._authorization()
        self.write(slot=5, servantId=504300, level=9, limit=10)
        self.assertEqual(action._authorization()[0]["level"], 9)
        self.file.write_bytes(self.file.read_bytes()+b" ")
        with self.assertRaisesRegex(ValueError, "版本"):
            action._authorization()

    def test_no_chaining_retries_or_lock_collision(self):
        for change in ({"next": ["执行进本"]}, {"on_error": ["执行进本"]}, {"repeat": 2}):
            self.context.get_node_data.return_value = change
            with self.assertRaises(ValueError):
                action.execute(self.context, "test")
        self.context.get_node_data.return_value = {"next": [], "on_error": []}
        with action.acquire(self.root, "memory", None), self.assertRaises(ValueError):
            action.execute(self.context, "test")
        self.context.tasker.controller.post_click.assert_not_called()
        self.context.override_pipeline.return_value = False
        with self.assertRaisesRegex(ValueError, "全局异常恢复"):
            action.execute(self.context, "test")

    def test_inventory_and_cost_gate(self):
        # Original COST 115 - 4 + 7 exceeds 117. Slot 5 is a 7-cost servant.
        self.grant.update(candidates=[501400, 501500, 300600, 300900])
        self.assertEqual(action._eligible(self.grant, "CN", (115, 117)), [501500, 300600])
        self.grant.update(slot=5, servantId=504300)
        self.inventory.return_value = ({501400, 501500}, {501500})
        self.assertEqual(action._eligible(self.grant, "CN", (115, 117)), [501400])
        self.inventory.return_value = (None, set())
        with self.assertRaises(ValueError):
            action._eligible(self.grant, "CN", (115, 117))

    def test_member_update_retains_equips_and_unrelated_data(self):
        copy = action._with_member(self.plan, 6, 501500)
        final = copy["team"]["backupSvts"][2]
        self.assertEqual(final, {"svtId": 501500, "supportType": "none",
                                 "equip1": {"id": 9403990, "limitBreak": True}})
        self.assertEqual(self.plan["team"]["backupSvts"][2]["svtId"], 500700)
        self.assertEqual(self.plan["team"]["onFieldSvts"], copy["team"]["onFieldSvts"])
        self.assertEqual(self.plan["team"]["backupSvts"][:2], copy["team"]["backupSvts"][:2])

    def test_reserve_detail_uses_slot_six_stationary_hold_in_both_views(self):
        helper = action._ReserveEdit()
        helper.context, helper.controller, helper.grant = self.context, self.context.tasker.controller, self.grant
        helper.controller.info = {"type": "adb", "input_methods": 1}
        for confirm, name in ((True, action.inspect._OPEN_CONFIRM), (False, action.inspect._OPEN)):
            self.context.run_task.reset_mock()
            with patch.object(action.inspect, "_observe", return_value=(8, 10)):
                self.assertEqual(helper._candidate(6, confirm), (8, 10, None))
            calls = [c for c in self.context.run_task.call_args_list if c.args[0] == name]
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0].kwargs["pipeline_override"][name]["action"], {
                "type": "Swipe", "param": {"begin": [1149, 298, 1, 1], "end": [1149, 298, 1, 1], "duration": 3000}})
        helper.controller.post_click.assert_not_called()

    def test_candidate_levels_and_remaining_points(self):
        helper = action._ReserveEdit()
        helper.context, helper.controller, helper.grant = self.context, self.context.tasker.controller, self.grant
        with patch.object(action.inspect, "_step"), patch.object(action.inspect, "_open"), \
             patch.object(action.inspect, "_observe") as observe, patch.object(action.inspect, "_close") as close, \
             patch.object(action, "_remaining", side_effect=[14000, 15000]):
            for pair, ok in (((11, 12), False), ((10, 10), False), ((8, 10), True),
                             ((9, 10), False), ((9, 10), True)):
                observe.return_value = pair
                with self.subTest(pair=pair):
                    self.assertEqual(helper._candidate(5, confirm=False) is not None, ok)
            self.assertEqual(close.call_count, 5)

    def test_extended_candidates_require_opt_in_and_measured_remaining_points(self):
        self.write(includeExtended=True, minNext=0)
        with self.assertRaises(ValueError):
            action._authorization()
        self.write(includeExtended=True)
        helper = action._ReserveEdit()
        helper.context, helper.controller = self.context, self.context.tasker.controller
        helper.grant = action._authorization()[0]
        with patch.object(action.inspect, "_step"), patch.object(action.inspect, "_open"), \
             patch.object(action.inspect, "_observe") as observe, patch.object(action.inspect, "_close"), \
             patch.object(action, "_remaining", side_effect=[14999, 20000]):
            observe.return_value = (11, 11)
            self.assertIsNone(helper._candidate(5, confirm=False))
            observe.return_value = (11, 12)
            self.assertIsNone(helper._candidate(5, confirm=False))
            self.assertEqual(helper._candidate(5, confirm=True), (11, 12, 20000))

    def test_digit_verification_never_treats_unknown_as_sufficient(self):
        def ocr(value):
            return NS(hit=True, best_result=NS(text=value))
        with patch.object(action.inspect, "_step"), patch.object(action.inspect, "_detail_anchor", return_value=(757, 474)):
            self.context.run_recognition_direct.side_effect = [ocr("7,700"), ocr("21,049"), ocr("21,049")]
            self.assertEqual(action._remaining(self.context, self.context.tasker.controller), 21049)
            self.assertEqual(self.context.run_recognition_direct.call_args.args[1].roi, (1079, 528, 126, 31))
            with patch.object(action.inspect, "_detail_anchor", return_value=(757, 505)):
                self.context.run_recognition_direct.side_effect = [ocr("25,433"), ocr("25,433")]
                self.assertEqual(action._remaining(self.context, self.context.tasker.controller), 25433)
                self.assertEqual(self.context.run_recognition_direct.call_args.args[1].roi, (1079, 559, 126, 31))
            self.context.run_recognition_direct.side_effect = [ocr("222,2")] * 6
            with self.assertRaises(ValueError):
                action._remaining(self.context, self.context.tasker.controller)

    def simulate(self):
        edit = self.edit = action._ReserveEdit()
        self.enterContext(patch.object(action, "_ReserveEdit", return_value=edit))
        self.enterContext(patch.object(action, "resolve_resource_package", return_value="cn"))
        self.initial = self.enterContext(patch.object(action.inspect, "inspect_confirmed_pair", return_value=(10, 10)))
        self.step = self.enterContext(patch.object(action.inspect, "_step"))
        self.pair = (8, 10, None)
        edit._init_paths = Mock()
        edit._init_scale = Mock(return_value=NS(shape=(720, 1280, 3)))
        edit._set_targets = Mock()
        edit._open_initial_configuration = Mock(return_value="edit")
        edit._wait_for_formation_page = Mock(return_value="confirm")
        edit._layout = Mock()
        edit._confirmed_main_equip = Mock(return_value=9403990)
        edit.expected = [{"kind": "LOCAL" if i != 1 else "SUPPORT"} for i in range(6)]
        edit._cost = Mock(side_effect=[(115, 117), (115, 117), (114, 117), (114, 117)])
        edit._select = Mock()
        edit._candidate = Mock(return_value=self.pair)
        edit._confirmed_now = Mock(return_value=True)
        edit._confirm_formation_change_if_present = Mock()

    def run_action(self):
        return action.execute(self.context, "test")

    def test_commit_once_then_stop_on_confirmation_page(self):
        self.simulate()
        self.assertEqual(self.run_action(), 501500)
        self.context.override_pipeline.assert_called_once_with({"Global_Null": {
            "enabled": False, "next": [], "on_error": []}})
        self.edit._select.assert_called_once_with(6, 501500)
        self.assertEqual(self.edit._candidate.call_args_list[-1].kwargs, {"confirm": True})
        self.assertEqual([call.args[1] for call in self.step.call_args_list],
                         [action.inspect._EDIT, "自动编队-编队决定"])
        self.assertEqual(self.step.call_args.args[-1]["next"], [])
        with self.assertRaisesRegex(ValueError, "禁止重试"):
            self.run_action()
        self.assertEqual(self.edit._select.call_count, 1)
        self.assertEqual(json.loads(self.file.read_bytes()), self.plan)

    def test_mismatched_original_bond_and_equipment_prevent_selection(self):
        self.simulate()
        self.initial.return_value = (11, 11)
        with self.assertRaisesRegex(ValueError, "实测羁绊"):
            self.run_action()
        self.initial.return_value = (10, 10)
        self.edit._confirmed_main_equip.return_value = None
        with self.assertRaisesRegex(ValueError, "主礼装"):
            self.run_action()
        self.edit._select.assert_not_called()
        self.step.assert_not_called()

    def test_candidate_failure_and_inconsistent_cost_never_submit(self):
        self.simulate()
        self.edit._candidate.return_value = None
        with self.assertRaisesRegex(ValueError, "未提交"):
            self.run_action()
        self.edit._cost.side_effect = [(115, 117), (115, 117), (115, 117)]
        with self.assertRaisesRegex(ValueError, "COST"):
            self.run_action()
        self.step.assert_not_called()

    def test_stale_authorization_before_commit(self):
        self.simulate()
        def changed(*args, **kwargs):
            self.write(servantId=501900)
            return self.pair
        self.edit._candidate.side_effect = changed
        with self.assertRaises(ValueError):
            self.run_action()
        self.step.assert_not_called()

    def test_failed_second_review_cannot_submit_again(self):
        self.simulate()
        self.edit._candidate.side_effect = [self.pair, None]
        with self.assertRaisesRegex(ValueError, "提交后"):
            self.run_action()
        with self.assertRaisesRegex(ValueError, "禁止重试"):
            self.run_action()
        self.assertEqual(self.edit._select.call_count, 1)
