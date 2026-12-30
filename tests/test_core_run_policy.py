"""Offline contracts for task-wide budgets and the legacy battle adapter."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from agent.battle.runtime import progress, run_policy as battle
from agent.core import run_policy as shared


ROOT = Path(__file__).resolve().parents[1]


class RunPolicyTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, MAAFGO_PROGRESS_DIR=str(self.root)))
        self.file = self.root / "config/Battle/test.json"
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(b"{}")
        self.digest = hashlib.sha256(self.file.read_bytes()).hexdigest()
        self.limits = {"sha256": self.digest, "refills": {"gold": 2}, "seals": 1,
                       "flames": {"100100": 12}, "flameLimits": {"2": 1}, "drops": {"材料": 2}}

    def test_native_agent_and_package_imports_share_their_task_map(self):
        self.assertIs(battle.ACTIVE, shared.ACTIVE)
        self.assertEqual(shared.ROOT, ROOT)
        program = """
from importlib import import_module
import sys
sys.path[:0] = sys.argv[1:3]
first, second = map(import_module, sys.argv[3:5])
assert first.ACTIVE is second.ACTIVE
assert first.RunPolicy is second.RunPolicy
assert not {'battle', 'battle_editor', 'maa', 'cv2', 'numpy'} & sys.modules.keys()
from battle.runtime import run_policy as native
from agent.battle.runtime import run_policy as offline
assert native.ACTIVE is offline.ACTIVE is first.ACTIVE
native.ACTIVE[11] = native.RunPolicy(seals=1)
offline.ACTIVE[11].reserve("seal", 1)
assert first.ACTIVE[11].spent["seal"] == 1
native.ACTIVE.pop(11)
assert not second.ACTIVE
"""
        names = ("core.run_policy", "agent.core.run_policy")
        for order in (names, names[::-1]):
            with self.subTest(order=order):
                subprocess.run([sys.executable, "-I", "-S", "-B", "-c", program, str(ROOT / "agent"),
                                str(ROOT), *order], check=True, timeout=20)

    def test_separate_installations_do_not_share_authorizations(self):
        other = self.root / "agent/core"
        other.mkdir(parents=True)
        for name in ("run_policy.py", "runtime_state.py", "paths.py"):
            shutil.copy2(Path(shared.__file__).with_name(name), other / name)
        program = """
import sys
sys.path[:0] = sys.argv[1:3]
from core import run_policy as native
from agent.core import run_policy as other
assert native.ROOT != other.ROOT
native.ACTIVE[1] = native.RunPolicy(seals=2)
assert not other.ACTIVE
"""
        subprocess.run([sys.executable, "-I", "-S", "-B", "-c", program, str(ROOT / "agent"),
                        str(self.root)], check=True, timeout=20)

    def test_preview_restrictions_survive_adapter_and_cannot_be_relaxed(self):
        settings = self.root / "config/Tactics/projects/test.json"
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps(self.limits), "utf8")
        args = {"chaldea_import_source": "test"}
        snapshot = {"name": self.file.name, "hash": self.digest, "policy": self.limits,
                    "limits": {"refills": {"gold": 1}, "flameLimits": {}, "seals": 0}}
        (self.root / "policy.json").write_text(json.dumps(snapshot), "utf8")
        policy = battle.load_policy(args, self.root)
        self.assertIsInstance(policy, battle.RunPolicy)
        self.assertIsInstance(policy, shared.RunPolicy)
        self.assertEqual((policy.apples, policy.allowed_flame_slots((2,)), policy.seals), ({"gold": 1}, (), 0))
        settings.write_text(json.dumps({**self.limits, "seals": 2}), "utf8")
        with self.assertRaisesRegex(ValueError, "重新预览"):
            shared.load_policy(args, self.root)

    def test_failed_publication_cannot_restore_a_reserved_attempt(self):
        policy = battle.parse_policy(self.limits, self.file)
        with patch.object(progress, "publish", side_effect=OSError) as publish:
            with self.assertRaises(OSError):
                policy.reserve("seal", policy.seals)
            with self.assertRaisesRegex(ValueError, "额度已用尽"):
                policy.reserve("seal", policy.seals)
        publish.assert_called_once_with(spent={"seal": 1})
        self.assertEqual(policy.spent, {"seal": 1})

    def test_independent_counters_and_modified_plan_blocks_next_reservation(self):
        first, second = (shared.parse_policy(self.limits, self.file) for _ in range(2))
        first.reserve("gold", first.apples["gold"])
        first.observe({"材料": 1})
        first.observe({"材料": 1})
        self.assertFalse(first.reached)
        first.battle += 1
        first.observe({"材料": 1})
        self.assertTrue(first.reached)
        self.assertFalse(second.spent or second.drops)
        self.file.write_bytes(b'{"different":true}')
        with self.assertRaisesRegex(ValueError, "作业已更改"):
            first.reserve("gold", first.apples["gold"])
        self.assertEqual(first.spent, {"gold": 1})

    def test_strict_validation_and_per_job_bounds(self):
        for extra in ({"unknown": 0}, {"seals": True}, {"drops": {"..": 1}}, {"flameLimits": {"7": 1}}):
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, "^maaTactics: "):
                shared.parse_policy({**self.limits, **extra}, self.file)
        for increase in ({"refills": {"gold": 3}}, {"seals": 2}, {"drops": {"材料": 3}},
                         {"flameLimits": {"2": 2}}):
            with self.subTest(increase=increase), self.assertRaises(ValueError):
                shared.restrict_policy(self.limits, increase, self.digest)
