"""Offline one-time unlock guards. No game, network or ADB."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, PropertyMock, patch

import formation_test_support  # noqa: F401
from maa.agent.agent_server import AgentServer
with patch.object(AgentServer, "custom_action", lambda *args: lambda cls: cls):
    import bond_flame_once as action
from bond_rotation_inspect import open_flame_detail


class SingleUseTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(action, "ROOT", self.root))
        self.project = self.root / "config/Battle/本机作业.json"
        self.project.parent.mkdir(parents=True)
        self.project.write_text(json.dumps({"team": {
            "onFieldSvts": [{"svtId": 4000100, "supportType": "none"}, None,
                            {"svtId": 500800, "supportType": "friend"}],
            "backupSvts": [None] * 3}}), "utf8")
        self.auth = self.root / "config/Tactics/flame-once.json"
        self.auth.parent.mkdir(parents=True)
        self.grant = {"installation": str(self.root), "project": self.project.name,
                      "sha256": hashlib.sha256(self.project.read_bytes()).hexdigest(),
                      "slot": 1, "servantId": 4000100, "from": 11, "to": 12, "uses": 1,
                      "expiresAt": int(time.time()) + 600}
        self.write()
        self.context = Mock()
        self.context.tasker.stopping = False
        self.context.get_node_data.return_value = {"next": [], "on_error": [], "repeat": 1}
        self.context.run_recognition.return_value = None
        self.reader = self.enterContext(patch.object(action, "_reader")).return_value
        self.rows = [NS(slot=i, status="identified", servant_id="4000100" if i == 1 else "500800",
                        is_support=i == 3, reason="") for i in range(1, 7)]
        self.reader.read_frame.return_value = self.rows
        self.pairs = self.enterContext(patch.object(action, "inspect_confirmed_pair",
                                                    side_effect=[(11, 11), (11, 12)]))
        self.use = self.enterContext(patch.object(action, "use_flame"))
        self.use.side_effect = self.submit

    def write(self, **change):
        self.auth.write_text(json.dumps({**self.grant, **change}), "utf8")

    def submit(self, ctx, controller, slot, level, *, expected_pair, before_submit):
        self.assertEqual((slot, level, expected_pair), (1, 11, (11, 11)))
        self.assertTrue((self.auth.parent / "flame-4000100-11-12.used").exists())
        before_submit()
        return True

    def attempt(self):
        action.execute(self.context, "截图")

    def test_one_attempt_survives_restart_and_does_not_use_attach(self):
        self.context.get_node_data.return_value["attach"] = {"slot": 3, "servantId": 500800}
        self.attempt()
        self.assertEqual(self.reader.read_frame.call_count, 8)
        self.assertEqual([call.args[-1] for call in self.pairs.call_args_list], [1, 1])
        self.write(expiresAt=int(time.time())+900)
        with self.assertRaisesRegex(ValueError, "已经占用"):
            self.attempt()
        self.use.assert_called_once()

    def test_token_cannot_be_submitted_twice_even_in_one_callback(self):
        def repeated(*args, before_submit, **kwargs):
            before_submit()
            before_submit()
            return True
        self.use.side_effect = repeated
        with self.assertRaisesRegex(ValueError, "禁止再次提交"):
            self.attempt()
        with self.assertRaisesRegex(ValueError, "已经占用"):
            self.attempt()
        self.use.assert_called_once()

    def test_one_controller_proxy_for_identity_and_both_detail_checks(self):
        # On the remote Agent a second property lookup can invalidate a retained controller.
        controller = Mock()
        with patch.object(type(self.context.tasker), "controller", create=True,
                          new_callable=PropertyMock, side_effect=[controller]) as get_controller:
            self.attempt()
            get_controller.assert_called_once_with()
        self.assertEqual(controller.post_screencap.call_count, 8)
        self.assertEqual([c.args[1] for c in self.pairs.call_args_list], [controller, controller])
        self.assertIs(self.use.call_args.args[1], controller)

    def test_invalid_grants_and_wrong_party_fail_before_any_interaction(self):
        for change in ({"slot": True}, {"slot": 2}, {"servantId": 12}, {"uses": 2},
                       {"slot": 3, "servantId": 500800}, {"expiresAt": 0}, {"to": 13},
                       {"sha256": "0"*64}, {"installation": str(self.root.parent)}):
            self.write(**change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.attempt()
        self.auth.unlink()
        with self.assertRaises(ValueError):
            self.attempt()
        self.context.tasker.controller.post_screencap.assert_not_called()
        self.use.assert_not_called()

    def test_no_continuation_after_success_or_failure_and_no_concurrency(self):
        for change in ({"next": ["执行进本"]}, {"on_error": ["执行进本"]}, {"repeat": 2}):
            self.context.get_node_data.return_value = change
            with self.assertRaises(ValueError):
                self.attempt()
        self.context.get_node_data.return_value = {"next": []}
        with action.acquire(self.root, "other", None), self.assertRaises(ValueError):
            self.attempt()
        self.use.assert_not_called()

    def test_identity_or_support_evidence_required_twice(self):
        for change in ({"status": "unknown"}, {"servant_id": "500800"}, {"is_support": True},
                       {"is_support": None}, {"reason": "class_identity_conflict"}):
            wrong = NS(**{**vars(self.rows[0]), **change})
            self.reader.read_frame.side_effect = [self.rows, [wrong, *self.rows[1:]]]
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.attempt()
        self.pairs.assert_not_called()
        self.use.assert_not_called()

    def test_no_unlock_at_ten_of_eleven_or_uncertain_levels(self):
        for pair in ((10, 11), (10, 10), (11, 12), (12, 12), None):
            self.pairs.side_effect = [pair]
            with self.subTest(pair=pair), self.assertRaises((ValueError, TypeError)):
                self.attempt()
        self.use.assert_not_called()

    def test_recheck_digest_at_submit_and_block_retries_after_interruption(self):
        def changed(*args, **kwargs):
            self.project.write_bytes(self.project.read_bytes() + b" ")
            kwargs["before_submit"]()
        original = self.project.read_bytes()
        self.use.side_effect = changed
        with self.assertRaisesRegex(ValueError, "作业内容已变化"):
            self.attempt()
        self.project.write_bytes(original)
        with self.assertRaisesRegex(ValueError, "已经占用"):
            self.attempt()
        self.use.assert_called_once()

    def test_all_other_post_readings_fail_closed(self):
        self.pairs.side_effect = [(11, 11), (11, 13)]
        with self.assertRaisesRegex(ValueError, "未复核"):
            self.attempt()
        with self.assertRaisesRegex(ValueError, "已经占用"):
            self.attempt()
        self.use.assert_called_once()

    def test_changed_second_detail_closes_without_opening(self):
        self.context.run_task.return_value = NS(status=NS(succeeded=True))
        with patch("bond_rotation_inspect._observe", return_value=(10, 11)) as observe:
            with self.assertRaisesRegex(ValueError, "未使用梦火"):
                open_flame_detail(self.context, self.context.tasker.controller, 1, 11, expected_pair=(11, 11))
        self.assertEqual([c.args[0] for c in self.context.run_task.call_args_list], [
            "羁绊换人-等待队伍确认", "羁绊换人-确认页打开详情", "羁绊换人-详情返回确认页", "羁绊换人-等待队伍确认"])
        observe.assert_called_once()
