"""Offline restart, retention and one-shot recovery without a controller."""
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
import project_mcp as api
from battle.runtime import progress
from battle_editor import run_history as history
from battle_editor.instance_lock import acquire
from battle_editor.instances import Instance
from battle_editor.scheduler import Scheduler


class HistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = api.build_initial_catalog(ROOT)
        bbc = json.loads((ROOT / "tests/fixtures/bbc/爱尔奎特_光狐_光狐.json").read_bytes())
        cls.data = api.import_bbc_document(ROOT, bbc)["data"]

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        (self.root / "options").mkdir()
        for name in ("Chaldea导入手动输入", "原生自动战斗助战方式"):
            shutil.copy2(ROOT / "assets/options" / (name + ".json"), self.root / "options")
        self.server = self.backend()
        self.runner = self.server.runner
        project = self.server.call("create_project", {"name": "旧作业", "data": self.data})
        self.name, self.hash = project["name"], project["hash"]
        self.plan = self.server._plan(dict(kind="battle", name=self.name, hash=self.hash,
                                            options={"count": 5, "automatic": True}))
        self.info = dict(runId="abc", kind="battle", project=self.name, hash=self.hash,
                         startedAt=time.time(), requested=5)
        self.args = dict(runId="abc", confirmedCompleted=3)
        self.policy = self.root / "config/Tactics/projects" / self.name
        self.policy.parent.mkdir(parents=True)

    def test_refill_stop_overrides_native_success_and_retains_count_in_history(self):
        self.assert_guarded_exit(dict(completed=0, stopReason="refill_stopped", refillStopNode="全局-体力不足"))

    def test_unconfirmed_exchange_is_visible_and_cannot_be_recovered(self):
        self.plan.policy["stormPodExchange"] = 30
        self.assert_guarded_exit(dict(completed=2, stopReason="storm_exchange_unconfirmed",
                                      stormPending=9, stormPodsBought=0, manaPrismsSpent=0,
                                      stormPodsRemaining=None, stormShopRemaining=30))
        item = self.server.call("job_history", {})["runs"][0]
        self.assertEqual((item["stormPending"], item["stormPodExchange"]), (9, 30))
        with self.assertRaisesRegex(ValueError, "不能续跑"):
            self.server.call("preview_recovery", self.args)

    def test_qp_stop_overrides_native_success_and_retains_victory_in_history(self):
        self.assert_guarded_exit(dict(completed=1, stopReason="raid_qp_unconfirmed", battleResult="victory"))

    def assert_guarded_exit(self, state):
        from battle_editor import local_runner
        self.runner.temp = TemporaryDirectory(dir=self.root)
        self.addCleanup(self.runner.close)
        agent = self.enterContext(patch("maa.agent_client.AgentClient")).create_tcp.return_value
        agent.custom_action_list = [self.plan.action]
        self.enterContext(patch("maa.resource.Resource"))
        self.enterContext(patch("maa.toolkit.Toolkit"))
        tasker = self.enterContext(patch("maa.tasker.Tasker")).return_value
        tasker.post_task.return_value.wait.return_value.succeeded = True
        self.enterContext(patch.object(local_runner, "options", return_value={"资源包配置": {"attach": {}}}))
        for target in ("controller_for", "start_agent"):
            self.enterContext(patch.object(local_runner, target))
        self.enterContext(patch.object(local_runner, "resources", return_value=ROOT / "assets"))
        self.runner.info.update(self.info, status="running")
        history.begin(self.runner, self.plan, self.info)
        (Path(self.runner.temp.name) / "progress.json").write_text(json.dumps(state), "utf-8")
        self.runner._run(self.plan)
        tasker.post_task.assert_called_once()
        self.assertEqual(self.runner.info["status"], "failed")
        self.assertNotIn("reason", self.runner.info)
        history.finish(self.root, self.runner.status())
        record = self.backend().call("job_history", {"runId": "abc"})
        self.assertEqual(record["status"], "failed")
        for key, value in state.items():
            self.assertEqual(record["progress"][key], value)

    def test_raid_stop_keeps_confirmed_win_without_inventing_a_successful_exit(self):
        sample = dict(battle=3, completed=2, battleResult="victory", state={"scene": "victory"},
                      stopReason="raid_qp_unconfirmed")
        history.begin(self.runner, self.plan, self.info)
        history.checkpoint(self.root, "abc", sample)
        old = self.backend().call("job_history", {"runId": "abc"})
        self.assertEqual((old["status"], old["progress"]["completed"]), ("unconfirmed", 3))
        self.assertEqual(self.backend().call("job_history", {})["runs"][0]["completed"], 3)
        with self.assertRaisesRegex(ValueError, "只能为中断"):
            self.backend().call("preview_recovery", self.args)
        with patch.dict(os.environ, MAAFGO_PROGRESS_DIR=str(self.root)):
            progress.publish(**sample, requested=5)
            progress.publish(stopReason=sample["stopReason"], completed=2)
        self.assertEqual(json.loads((self.root / "progress.json").read_text("utf8"))["completed"], 3)
        for reason in ("raid_qp_limit", "raid_qp_click_unconfirmed", "raid_qp_unconfirmed"):
            one = dict(sample, battle=1, completed=0, stopReason=reason)
            history.count_raid_victory(one, 1)
            history.count_raid_victory(one, 1)
            self.assertEqual(one["completed"], 1)
            self.assertEqual(one["stopReason"], reason)
        for change in (dict(battleResult=None), dict(state=None), dict(battle=4),
                       dict(_frames={"other": {"battle": 2, "state": {"scene": "victory"}}}),
                       dict(stopReason="raid_inventory_full"), dict(state={"scene": "main_battle"})):
            other = {**sample, **change}
            history.count_raid_victory(other, 5)
            self.assertEqual(other["completed"], 2)

    def test_legacy_last_hand_requires_same_battle_turn_and_raid_receipt(self):
        hand = dict(battle=1, settledTurns=1, observedAt=30, state={"scene": "command_selection"})
        sample = dict(hand, completed=0, settledTurns=2, battleResult="victory",
                      stopReason="raid_qp_unconfirmed", raidQPEvidence="raid_qp_20261227T111216_275488Z_task200000001",
                      _frames={"command_selection": hand})
        self.archive(status="failed", **sample)
        record = self.backend().call("job_history", {"runId": "abc"})
        self.assertEqual((record["status"], record["progress"]["completed"]), ("failed", 1))
        self.assertEqual(self.backend().call("job_history", {})["runs"][0]["completed"], 1)
        self.assertEqual(record["progress"]["stopReason"], "raid_qp_unconfirmed")
        for change in (dict(battleResult="defeat"), dict(raidQPEvidence=None), dict(observedAt=31),
                       dict(settledTurns=1), dict(settledTurns=3), dict(_frames={}),
                       dict(_frames={"command_selection": dict(hand, battle=2)}),
                       dict(_frames={"command_selection": hand, "other": {"state": {"scene": "defeat"}}})):
            with self.subTest(change=change):
                other = {**sample, **change}
                history.count_raid_victory(other, 1)
                self.assertEqual(other["completed"], 0)

    def backend(self, device="localhost:19568", layer="cn"):
        runner = api.NativeRunner(self.root, "dummy", device, layer)
        self.addCleanup(runner.close)
        server = api.Backend(self.root, runner)
        server._catalog = self.catalog
        return server

    def archive(self, status="stopped", **sample):
        history.begin(self.runner, self.plan, self.info)
        history.finish(self.root, {**self.info, "status": status, "endedAt": time.time(),
                                   "progress": {"completed": 2, **sample}})

    def test_reads_are_side_effect_free_and_queries_bounded(self):
        self.assertEqual(self.server.call("job_history", {})["runs"], [])
        self.assertFalse((self.root / "config/MCP").exists())
        for args in ({"limit": 0}, {"limit": 101}, {"limit": True}, {"runId": "../unknown"}):
            with self.assertRaises(ValueError):
                self.server.call("job_history", args)

    def test_desktop_marker_and_pairing_are_independent(self):
        self.addCleanup(api.desktop_pairing_marker.cache_clear)
        for payload, expected in ((None, None), (b"old version", False),
                                  (b"before maafgo-mcp:pipe-v1:catalog-v1 after", True)):
            if payload:
                (self.root / "MaaFgo.exe").write_bytes(payload)
            api.desktop_pairing_marker.cache_clear()
            with patch.dict(os.environ, MAAFGO_MCP_TOKEN="", MAAFGO_MCP_PID=""):
                mxu = self.server.call("capabilities", {})["mxu"]
                self.assertIs(mxu["desktopPairingMarker"], expected)
                self.assertFalse(mxu["pairingConfigured"])

    def test_progress_survives_abrupt_parent_exit_and_never_becomes_live(self):
        history.begin(self.runner, self.plan, self.info)
        (self.root / "run.id").write_text("abc", "ascii")
        with patch.dict(os.environ, MAAFGO_PROGRESS_DIR=str(self.root)), \
             patch.object(progress, "instance_root", return_value=self.root):
            progress.publish(battle=3, completed=2, state={"scene": "main_battle"}, hud={"turn": 2},
                             message="token-in-exception", other="token-in-cmd", identity={"members": [1]})
        server = self.backend()
        info = server.call("job_history", {"runId": "abc"})
        self.assertEqual(info["status"], "unconfirmed")
        self.assertEqual(info["progress"]["completed"], 2)
        self.assertNotIn("_frames", info["progress"])
        frame = server.call("battle_state", {"runId": "abc"})
        self.assertTrue(frame["archived"] and frame["stale"] and frame["available"])
        self.assertEqual(frame["sample"]["identity"]["members"], [1])
        self.assertFalse(server.call("battle_state", {})["available"])
        self.assertTrue(server.call("preview_recovery", self.args)["canStart"])
        raw = history._path(self.root).read_bytes()
        for secret in (b"token-in-", b"localhost", b"dummy"):
            self.assertNotIn(secret, raw)

    def test_recheck_latest_bound_version_and_do_not_grant_extra_budget(self):
        self.policy.write_text(json.dumps({"sha256": self.hash, "refills": {"gold": 7}, "seals": 3,
                                           "recovery": {"layer": "cn"}, "flameLimits": {"2": 1}}))
        self.archive()
        other = self.backend("127.0.0.1:19568")
        first, second = (other.call("preview_recovery", self.args) for _ in range(2))
        self.assertTrue(first["canStart"])
        self.assertEqual(first["count"], 2)
        self.assertTrue(first["options"]["automatic"])
        for key in ("seals", "refills", "flameLimits", "recovery"):
            self.assertFalse(first["policy"][key])
        runner = other.runner
        with patch.object(runner, "_run", side_effect=lambda plan: runner.info.update(status="stopped")):
            run = other.call("start_job", {"planId": first["planId"]})
            runner.thread.join(3)
        self.assertEqual(run["recoveryFrom"], "abc")
        last = other.call("job_history", {"limit": 1})["runs"]
        self.assertEqual(len(last), 1)
        self.assertEqual(last[0]["status"], "stopped")
        self.assertEqual(last[0]["requested"], 2)
        with self.assertRaises(ValueError):
            other.call("start_job", {"planId": second["planId"]})
        with self.assertRaises(ValueError):
            history.read(self.runner, "abc", latest=True)

    def test_no_wrong_device_version_or_uncertain_count(self):
        self.archive()
        for server in (self.backend("other"), self.backend(layer="jp"), self.backend(None)):
            with self.assertRaises(ValueError):
                server.call("preview_recovery", self.args)
        with acquire(self.root, self.runner.device, None), self.assertRaises(ValueError):
            self.server.call("preview_recovery", self.args)
        for n in (1, 5, True, -1, 999):
            with self.assertRaises(ValueError):
                self.server.call("preview_recovery", {**self.args, "confirmedCompleted": n})
        result = self.server.call("preview_recovery", self.args)
        path = self.root / "config/Battle" / self.name
        path.write_bytes(path.read_bytes() + b"\n")
        with self.assertRaises(ValueError):
            self.server.call("start_job", {"planId": result["planId"]})

    def test_drops_require_reconciliation_and_stop_when_reached(self):
        self.plan.policy = {"drops": {"item": 10}}
        self.archive(drops={"item": 4})
        for counts in ({}, {"item": 3}, {"item": 10}, {"item": True}, {"extra": 0, "item": 5}):
            with self.assertRaises(ValueError):
                self.server.call("preview_recovery", {**self.args, "confirmedDrops": counts})
        result = self.server.call("preview_recovery", {**self.args, "confirmedDrops": {"item": 7}})
        self.assertEqual(result["policy"]["drops"], {"item": 3})
        self.assertFalse(result["canStart"])  # missing local drop template

    def test_no_replay_of_success_activity_or_completed_goal(self):
        for i, (status, reason, kind) in enumerate((("completed", None, "battle"),
                                                    ("failed", "drop_goal", "battle"),
                                                    ("stopped", None, "mine"))):
            self.info.update(kind=kind, runId=str(i))
            self.archive(status=status, stopReason=reason)
            with self.assertRaises(ValueError):
                self.server.call("preview_recovery", {**self.args, "runId": str(i)})

    def test_bound_on_retained_runs(self):
        with patch.object(history, "KEEP", 3):
            for i in range(6):
                self.info["runId"] = str(i)
                self.archive()
        self.assertEqual([r["runId"] for r in self.server.call("job_history", {})["runs"]], ["5", "4", "3"])

    def test_queued_receipts_survive_but_never_replay_after_restart(self):
        self.archive()
        profile = Instance("a", self.root, adb=Path("dummy"), device=self.runner.device)
        def scheduler():
            return Scheduler({"a": profile}, 1, api.IDENTITY, lambda *_: self.server, monitor=False)
        self.server.close = self.runner.close
        service = scheduler()
        info = service.call("preview_recovery", dict(instance="a", **self.args))
        queued = service.call("enqueue_job", {"instance": "a", "planId": info["planId"]})
        service.close()
        new = scheduler()
        self.addCleanup(new.close)
        result = new.call("job_history", {"instance": "a"})["tickets"][0]
        self.assertEqual(result["ticketId"], queued["ticketId"])
        self.assertEqual(result["status"], "cancelled")
        self.assertNotIn(info["planId"].encode(), history._path(self.root).read_bytes())
        self.assertFalse(new.call("queue_status", {})["queued"])
        with self.assertRaises(ValueError):
            new.call("start_job", {"instance": "a", "planId": info["planId"]})
