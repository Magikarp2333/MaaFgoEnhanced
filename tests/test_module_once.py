"""Read-only grant checks with simulated timestamps and project bytes."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from agent.modules.bond import once


class OnceRulesTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        shared = {"installation": str(self.root), "project": "test.json", "sha256": "0" * 64,
                  "slot": 6, "servantId": 60, "expiresAt": 4600}
        self.flame = {**shared, "from": 11, "to": 12, "uses": 1}
        self.replacement = {**shared, "level": 10, "limit": 10, "candidates": [80]}

    def test_installation_expiry_and_types_checked_before_reading_project(self):
        for check, settings in ((once.validate_flame_grant, self.flame),
                                (once.validate_reserve_grant, self.replacement)):
            check(settings, self.root, lambda: 1000)
            for change in ({"expiresAt": 1000}, {"expiresAt": 4601}, {"installation": str(self.root.parent)},
                           {"slot": True}, {"servantId": True}, {"extra": 0}):
                with self.subTest(check=check.__name__, change=change), self.assertRaises(ValueError):
                    check({**settings, **change}, self.root, lambda: 1000)
        self.assertEqual(self.replacement["minNext"], 0)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_only_fixed_flame_step_for_authorized_owned_slot(self):
        for change in ({"from": 10}, {"to": 13}, {"uses": 2}):
            with self.assertRaises(ValueError):
                once.validate_flame_grant({**self.flame, **change}, self.root, lambda: 1000)
        member = {"svtId": 60}
        team = {"onFieldSvts": [None] * 3, "backupSvts": [None, None, member]}
        once.verify_flame_member(self.flame, team)
        member["supportType"] = "friend"
        with self.assertRaises(ValueError):
            once.verify_flame_member(self.flame, team)

    def test_duplicate_nested_key_and_changed_project_bytes_rejected(self):
        raw = b'{"team":{"a":1,"a":2}}'
        self.flame["sha256"] = sha256(raw).hexdigest()
        read = Mock(return_value=raw)
        args = dict(name_for=lambda value: value, read=read,
                    unique=lambda pairs: once.unique_object(pairs, "duplicate"),
                    name_error="name", version_error="changed")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            once.bound_plan(self.root, self.flame, **args)
        read.assert_called_once_with(self.root / "config/Battle/test.json", 4 * 1024 * 1024)
        read.return_value = raw + b" "
        with self.assertRaisesRegex(ValueError, "changed"):
            once.bound_plan(self.root, self.flame, **args)

    def test_standalone_and_local_file_limits(self):
        once.require_standalone({"repeat": 1}, "node")
        for node in ({}, {"repeat": 2}, {"next": ["battle"]}, {"on_error": ["another"]}):
            with self.assertRaises(ValueError):
                once.require_standalone(node, "node")
        local = self.root / "small.json"
        for size in (0, 4097):
            local.write_bytes(b" " * size)
            with self.assertRaises(ValueError):
                once.local_bytes(local, once.GRANT_SIZE, "invalid")
        local.write_bytes(b"{}")
        self.assertEqual(once.local_bytes(local, once.GRANT_SIZE, "invalid"), b"{}")

    def test_only_whitelisted_copies_and_canonical_candidates(self):
        rows = [{"svtId": 10 * i} for i in range(1, 7)]
        rows[1]["supportType"] = "friend"
        plan = {"team": {"onFieldSvts": rows[:3], "backupSvts": rows[3:]}}
        options = dict(rotation_slots=lambda p: {1: 10, 3: 30, 4: 40, 5: 50, 6: 60},
                       canonical=lambda i: 80 if i == 81 else i, servant_cost=lambda i: 5)
        once.verify_reserve_plan(self.replacement, plan, **options)
        for change in ({"candidates": [81]}, {"candidates": [80, 80]}, {"candidates": [60]},
                       {"candidateCopies": {"81": {"lv": 90}}}, {"candidateCopies": {"80": {"lv": True}}}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                once.verify_reserve_plan({**self.replacement, **change}, plan, **options)
        self.assertEqual(once.parse_remaining(" １２，３４５ "), 12345)
        self.assertIsNone(once.parse_remaining("12,34"))
