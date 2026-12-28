"""Exercise the bond API without an Agent, desktop editor, game, or live player files."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from agent.modules import bond


ROOT = Path(__file__).resolve().parents[1]


def party():
    return {
        "team": {"onFieldSvts": [{"svtId": 100100}, {"svtId": 100200, "supportType": "friend"}]},
        "maaBondRotation": {"enabled": True, "replaceMax": True, "replaceNine": False,
                            "servantIds": [100600, 103800]},
    }


class BondModuleTests(unittest.TestCase):
    def test_standalone_api_without_site_packages_or_path_bootstrap(self):
        code = """
import sys
sys.path.insert(0, sys.argv[1])
paths = sys.path.copy()
from agent.modules import bond
from agent.modules.bond import matcher
assert matcher.rarity_order(4)[0] == 4
plan = {"team": {"onFieldSvts": [{"svtId": 1002100}]}}
rotation = bond.BondRotation(plan, stop_slots=(1,), previous_ids={1: 1002000})
assert bond.decide_batch(plan, rotation, {1: (10, True)}).stop_reason == "bond_max"
assert paths == sys.path
for name in sys.modules:
    assert not set(name.split(".")).intersection({
        "maa", "cv2", "numpy", "custom", "battle_editor", "runtime", "inventory_lock",
    }), name
"""
        result = subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", "-c", code, str(ROOT)],
                                capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf8", errors="replace"))

    def test_inventory_is_injected_lazily_and_never_cached_between_calls(self):
        original = party()
        plan = deepcopy(original)
        inventory = Mock(side_effect=[({100600}, set()), ({103800}, set())])
        used = set()
        for level, full, expected in [(8, False, 100100), (10, True, 100600), (10, True, 103800)]:
            proposed = bond.plan_rotation(plan, {1: (level, full)}, used, current_cost=(85, 118),
                                          region="CN", inventory=inventory)
            self.assertEqual(bond.rotation_slots(proposed), {1: expected})
            if not full:
                inventory.assert_not_called()
        self.assertEqual(inventory.call_count, 2)
        inventory.assert_called_with(plan["maaBondRotation"], "CN")
        self.assertEqual(plan, original)
        self.assertEqual(used, set())

    def test_exhausted_flame_budget_and_mixed_stop_block_the_batch(self):
        plan = party()
        plan["team"]["backupSvts"] = [{"svtId": 100300}, {"svtId": 100500}]
        plan["maaBondRotation"]["slots"] = [1]
        rotation = bond.BondRotation(plan, previous_ids=bond.rotation_slots(plan), flame_slots=(1,),
                                     flame_limits={1: 1}, flame_used={1: 1}, nine_seen=True)
        scope = bond.settlement_targets("slot", 4, True, rotation, flame_targets={1}, order=(1, 4, 5))
        self.assertEqual(scope, ("short", (1, 4), True))
        readings = {1: (12, True), 4: (10, True), 5: (9, False)}
        batch = bond.decide_batch(plan, rotation, readings)
        self.assertEqual((batch.feed, batch.replace, batch.stop_max, batch.stop_nine), ([], [1], [4], [5]))
        self.assertEqual(batch.stop_reason, "bond_max")
        self.assertEqual(rotation.capped_ids, {1: 100100})
        self.assertEqual(rotation.flame_used, {1: 1})

    def test_root_task_reuse_drops_old_callbacks_and_keeps_other_tasks(self):
        from agent.battle.runtime.bond_stop_state import BondStopStates
        self.assertIs(BondStopStates, bond.BondStopStates)
        states = BondStopStates()
        old = states.begin(1)
        other = states.begin(2)
        states.start_rotation(2, party())
        states.battle_started(2, 1, another_battle_planned=True)
        states.begin(1)
        current = states.start_rotation(1, party())
        states.battle_started(1, 1, another_battle_planned=True)
        self.assertFalse(states.request_rotation(1, old, "bond_max", slots=(1,)))
        self.assertTrue(states.request_rotation(2, other, "bond_max", slots=(1,)))
        self.assertFalse(current.pending)
        self.assertEqual(states.rotation(2).max_slots, (1,))

    def test_desktop_resolves_active_profile_each_time_and_rejects_broken_binding(self):
        from agent.battle_editor import box_accounts
        from agent.battle_editor.storage import EditorError
        from agent.custom import bond_rotation_planner as legacy

        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            self.enterContext(patch.object(legacy, "_CUSTOM", root / "agent/custom"))
            self.enterContext(patch.object(legacy, "_INVENTORY", root / "config/Inventory/player_servants.json"))
            self.enterContext(patch.object(legacy, "is_android", return_value=False))
            for code, sid in [("123456789012", 100600), ("123456789013", 103800)]:
                box_accounts.bind(root, code)
                path = box_accounts.data_root(root) / "config/Inventory/player_servants.json"
                path.write_text(json.dumps({"kind": "servants", "schema_version": 1, "scan_complete": True,
                                            "count": 1, "servants": [{"id": sid}]}), "utf8")
                proposal = legacy.plan_rotation(party(), {1: (10, True)}, set(), current_cost=(85, 118))
                self.assertEqual(bond.rotation_slots(proposal), {1: sid})
            (root / box_accounts.POINTER).write_text("{}", "utf8")
            with self.assertRaises(EditorError):
                legacy.plan_rotation(party(), {1: (10, True)}, set(), current_cost=(85, 118))
            with patch.object(legacy, "is_android", return_value=True), self.assertRaises(ValueError):
                legacy.plan_rotation(party(), {1: (10, True)}, set(), current_cost=(85, 118))
