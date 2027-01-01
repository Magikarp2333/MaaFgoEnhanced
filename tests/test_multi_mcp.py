"""Native dispatch contracts, real stdio isolation and OS leases. No ADB calls."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
import project_mcp as api
from battle_editor.instance_lock import acquire
from battle_editor.instances import load_instances
from battle_editor.project_tasks import Step, scan_files
from battle_editor.scheduler import Scheduler
from core import accounts, paths


class FakeWorker:
    def __init__(self, alias, identity):
        self.info = {"instance": alias}
        self.status = {"status": "idle"}
        self.server = api.Backend(ROOT, api.NativeRunner(ROOT, "mock", alias))
        self.server.runner.launch = self.launch
        self.server.runner.status = lambda: self.status.copy()
        self.calls = []
        self.closed = False

    def launch(self, plan):
        self.calls.append(plan.kind)
        self.status = {"status": "running", "runId": self.info["instance"] + str(len(self.calls))}
        return self.status.copy()

    def call(self, tool, args):
        try:
            return self.server.call(tool, args)
        except ValueError as exc:
            raise api.EditorError("request_failed", str(exc)) from exc

    def close(self):
        self.closed = True


class QueueTests(unittest.TestCase):
    def server(self, limit=1, monitor=False):
        self.s = Scheduler({k: k for k in "abc"}, limit, api.IDENTITY, FakeWorker, monitor=monitor)
        self.addCleanup(self.s.close)
        self.server_api = api.MultiBackend(self.s)
        self.call = self.server_api.call
        self.a, self.b, self.c = self.s.workers.values()

    def plan(self, alias):
        row = self.call("preview_job", {"instance": alias, "kind": "inventory"})
        return {"instance": alias, "planId": row["planId"]}

    def test_auto_farm_strategy_follows_the_preview_to_the_queue(self):
        self.server()
        self.call("start_job", self.plan("a"))
        with patch.object(self.b, "call", return_value=dict(kind="farm_rotate", planId="farm",
                validation=dict(autoStrategy="native"), canStart=True, expiresInSeconds=300)):
            args = self.plan("b")
        self.assertEqual(self.call("enqueue_job", args)["autoStrategy"], "native")
        view = self.call("queue_status", {})
        self.assertNotIn("autoStrategy", view["active"][0])
        self.assertEqual(view["queued"][0]["autoStrategy"], "native")

    def test_exchange_cannot_be_queued(self):
        self.server()
        with patch.object(self.a, "call", return_value=dict(
                kind="battle", policy=dict(stormPodExchange=40), planId="single", canStart=True,
                expiresInSeconds=300)):
            args = self.plan("a")
        with self.assertRaisesRegex(ValueError, "不能排队"):
            self.call("enqueue_job", args)
        self.assertFalse(self.a.calls)

    def test_quest_capture_respects_admission_and_queued_ownership(self):
        self.server()
        self.call("start_job", self.plan("a"))
        self.call("enqueue_job", self.plan("b"))
        for alias, error in (("a", "空闲"), ("b", "排队"), ("c", "空闲")):
            with self.assertRaisesRegex(ValueError, error):
                self.call("capture_quest", {"instance": alias})

    def test_discovery_and_target_validation(self):
        self.server()
        tools = {r["name"]: r["inputSchema"] for r in self.server_api.tools("2025-06-18")}
        info = self.call("capabilities", {})
        self.assertEqual(set(tools), {t for group in info["tools"].values() for t in group})
        self.assertEqual(len(info["instances"]), 3)
        self.assertEqual(tools["inventory"]["properties"]["instance"]["enum"], list("abc"))
        self.assertCountEqual(tools["stop"]["required"], ["runId", "instance"])
        self.assertNotIn("instance", next(t for t in api.tool_list("2025-06-18")
                                         if t["name"] == "inventory")["inputSchema"]["properties"])
        for name, args in (("inventory", {}), ("status", {"instance": "d"}), ("instances", {"instance": "a"}),
                           ("pause", {"instance": "b"}), ("queue_status", {"runId": "xyz"})):
            with self.assertRaises(ValueError):
                self.call(name, args)

    def test_admission_ownership_reuse_cancellation_and_expiry(self):
        self.server()
        run = self.call("start_job", self.plan("a"))
        self.assertEqual(run["runId"], "a1")
        plan = self.plan("b")
        for request in ({**plan, "instance": "c"}, {**plan, "device": "x"}, plan):
            with self.assertRaises(ValueError):
                self.call("start_job", request)
        queued = self.call("enqueue_job", plan)
        cancel = {"ticketId": queued["ticketId"], "instance": "b"}
        with self.assertRaises(ValueError):
            self.call("cancel_queued", {**cancel, "instance": "c"})
        self.assertEqual(self.call("cancel_queued", cancel)["status"], "cancelled")
        with self.assertRaises(ValueError):
            self.call("enqueue_job", plan)
        self.call("enqueue_job", self.plan("c"))
        self.s.pending[0].expires = 0
        self.s._tick()
        self.assertEqual(self.call("queue_status", {})["recent"][0]["status"], "expired")
        self.assertFalse(self.b.calls or self.c.calls)

    def test_parallel_fifo_and_failure_do_not_consume_a_second_slot(self):
        self.server(2)
        for k in "abc":
            self.call("enqueue_job", self.plan(k))
        self.s._tick()
        self.assertEqual(list(self.s.active), ["a", "b"])
        self.assertFalse(self.c.calls)
        self.a.status.update(status="completed", cleanupPending=True)
        self.s._tick()
        self.assertFalse(self.c.calls)
        self.a.status.pop("cleanupPending")
        self.s._tick()
        self.assertEqual(list(self.s.active), ["b", "c"])
        self.assertEqual(self.c.calls, ["inventory"])
        self.assertEqual(self.call("queue_status", {})["recent"][0]["runId"], "a1")

    def test_revalidation_and_lost_launch_response(self):
        self.server()
        for k in "abc":
            self.call("enqueue_job", self.plan(k))
        self.a.server.plans.clear()  # invalidated in the worker before dequeue
        with patch.object(self.b, "call", side_effect=RuntimeError("lost")):
            self.s._tick()
        self.s._tick()
        self.assertFalse(self.a.calls or self.b.calls or self.c.calls)
        self.assertEqual(self.s.finished[0]["status"], "rejected")
        self.assertEqual(self.s.active["b"].state, "unknown")
        self.assertEqual(len(self.s.pending), 1)
        self.s.close()
        self.assertTrue(all(w.closed for w in self.s.workers.values()))
        self.assertFalse(self.c.calls)

    def test_real_monitor_advances_without_a_client_poll(self):
        self.server(monitor=True)
        self.call("enqueue_job", self.plan("a"))
        self.call("enqueue_job", self.plan("b"))
        for worker in [self.a, self.b]:
            deadline = time.monotonic() + 5
            while not worker.calls and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertEqual(worker.calls, ["inventory"])
            worker.status["status"] = "stopped"


class InstanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.file = self.temp / "instances.json"
        self.rows = [{"alias": k, "root": k} for k in "ab"]
        for row in self.rows:
            folder = self.temp / row["root"] / "agent"
            folder.mkdir(parents=True)
            for name in ("project_mcp.py", "main.py"):
                (folder / name).touch()

    def load(self, rows, **config):
        self.file.write_text(json.dumps({"instances": rows, **config}), "utf-8")
        return load_instances(self.file)

    def test_manifest_and_credentials_are_local_and_disjoint(self):
        a, b = self.rows
        profiles, limit = self.load([a, {**b, "desktop": True}])
        self.assertEqual(limit, 1)
        env = {"MAAFGO_MCP_TOKEN": "global", "MAAFGO_MCP_B_TOKEN": "b-secret", "MAAFGO_MCP_B_PID": "5",
               "MAAFGO_PROGRESS_DIR": "should-not-inherit"}
        with patch.dict(os.environ, env):
            self.assertFalse(any(k.startswith("MAAFGO_") for k in profiles["a"].environment()))
            child = profiles["b"].environment()
            self.assertEqual(child["MAAFGO_MCP_TOKEN"], "b-secret")
            self.assertNotIn("MAAFGO_MCP_B_TOKEN", child)
        target = {"adb": sys.executable, "device": "localhost:1234"}
        for rows in ([a, a], [a, {**b, "root": "./a"}], [a, {**b, "alias": "../x"}],
                     [{**a, **target}, {**b, **target, "device": "127.0.0.1:01234"}],
                     [{**a, **target, "desktop": True}], [{**a, **target, "device": "--port"}],
                     [{**a, "adb": sys.executable}], [{**a, "token": "forbidden"}], [{**b, "layer": "us"}]):
            with self.assertRaises(ValueError):
                self.load(rows)
        for n in (0, 3, True):
            with self.assertRaises(ValueError):
                self.load(self.rows, maxParallel=n)
        self.file.write_text('{"instances":[],"instances":[]}', "utf-8")
        with self.assertRaises(ValueError):
            load_instances(self.file)

    def test_os_locks_cover_both_workspace_and_device_across_processes(self):
        snippet = ('import sys;sys.path.insert(0, "agent");from battle_editor.instance_lock import acquire\n'
                   'try: lock = acquire(sys.argv[1], sys.argv[2], None)\n'
                   'except ValueError: sys.exit(42)\n'
                   'lock.close()')
        def check(root, addr):
            return subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", snippet, str(root), addr],
                                  cwd=ROOT, timeout=10).returncode
        with acquire(self.temp, "localhost:1234", None):
            self.assertEqual(check(self.temp, "other"), 42)
            self.assertEqual(check(self.temp / "b", "127.0.0.1:1234"), 42)
            self.assertEqual(check(self.temp / "b", "other"), 0)
        self.assertEqual(check(self.temp, "localhost:1234"), 0)

    def _copy_program(self, base):
        # Include workshop data so the actual child tool schemas are checked at startup.
        shutil.copytree(ROOT / "agent", base / "agent", dirs_exist_ok=True,
                        ignore=lambda path, names: [n for n in names if n == "__pycache__"
                            or not n.endswith(".py") and (Path(path)/n).is_file()])
        shutil.copytree(ROOT / "agent/battle_editor/data", base / "agent/battle_editor/data",
                        dirs_exist_ok=True)

    def test_two_real_stdio_children_keep_data_separate(self):
        for alias in "ab":
            self._copy_program(self.temp / alias)
        self._assert_stdio_isolation(ROOT)

    def test_console_projects_receives_picker_summary_without_loading_the_document(self):
        root = self.temp / "a"
        self._copy_program(root)
        self.load(self.rows[:1])
        folder = root / "config/Battle"
        folder.mkdir(parents=True)
        plan = {"team": {"onFieldSvts": [{"svtId": 101, "ceId": 73}]},
                "actions": [{"type": "skill", "svt": 0, "skill": 2},
                            {"type": "attack", "attacks": [{"isTD": True, "svt": 0}]}],
                "private": "not-in-library"}
        (folder / "plan.json").write_text(json.dumps(plan), "utf8")
        requests = [("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": api.IDENTITY}),
                    ("tools/call", {"name": "projects", "arguments": {"instance": "a"}})]
        lines = [json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": i})
                 for i, (method, params) in enumerate(requests)]
        lines.insert(1, json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        cmd = [sys.executable, "-B", "-X", "utf8", str(ROOT / "console/stdio_host.py"), "--instances", str(self.file)]
        proc = subprocess.run(cmd, cwd=self.temp, input="\n".join(lines) + "\n",
                              capture_output=True, encoding="utf8", timeout=45)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        reply = next(r for r in map(json.loads, proc.stdout.splitlines()) if r["id"] == 1)
        self.assertNotIn("error", reply)
        result = reply["result"]
        self.assertFalse(result["isError"], result)
        self.assertNotIn("not-in-library", proc.stdout)
        row, = result["structuredContent"]["battles"]
        self.assertEqual(row["lineup"][0], dict(svtId=101, supportType="none", ceId=73, ceIds=[73]))
        self.assertEqual(row["turnPreview"], [dict(skills=1, nps=[0])])
        self.assertEqual((row["skillCount"], row["npCount"], row["swapCount"]), (1, 1, 0))

    def shared_profiles(self):
        self.enterContext(patch.object(paths, "_INSTALL", self.temp))
        for row in self.rows:
            row["root"] = "Instances/" + row["alias"]
            folder = self.temp / row["root"]
            folder.mkdir(parents=True)
            (folder / ".shared-runtime").touch()

    def test_shared_program_has_two_real_workers_and_private_drafts(self):
        self._copy_program(self.temp)
        self.shared_profiles()
        self._assert_stdio_isolation(self.temp, shared=True)
        self.assertFalse((self.temp / "config/BattleEditor").exists())
        for row in self.rows:
            self.assertFalse((self.temp / row["root"] / "agent").exists())

    @unittest.skipUnless(sys.platform == "darwin", "macOS bundle layout")
    def test_mac_app_primary_and_secondary_workers_use_application_support(self):
        home = self.temp
        program = home / "移动后的应用.app/Contents/Resources/MaaFgo"
        self._copy_program(program)
        self.enterContext(patch.dict(os.environ, HOME=str(home)))
        self.enterContext(patch.object(paths, "_INSTALL", program))
        self.enterContext(patch.object(paths, "_APP_DATA", paths._mac_app_data()))
        self.temp = home / "Library/Application Support/MaaFgo Enhanced"
        self.assertEqual(paths.instance_root(), self.temp)
        self.file = self.temp / "config/gui-instances.json"
        self.file.parent.mkdir(parents=True)
        second = self.temp / "Instances/b"
        second.mkdir(parents=True)
        for invalid in (second, program, home / "a"):
            with self.assertRaises(ValueError):
                self.load([{"alias": "invalid", "root": str(invalid)}])
        (second / ".shared-runtime").touch()
        self.rows = [{"alias": "a", "root": ".."}, {"alias": "b", "root": "../Instances/b"}]
        self._assert_stdio_isolation(program, shared=True)
        self.assertTrue((self.temp / "config/BattleEditor/drafts/local.json").is_file())
        self.assertFalse((second / "config/BattleEditor/drafts/local.json").exists())
        for name in ("config", "debug", "Instances", "history", "cache"):
            self.assertFalse((program / name).exists())

    def test_shared_markers_and_account_registries(self):
        self.shared_profiles()
        parent = self.temp / "Instances"
        # An old account registry must not merge private profiles, even for the same ID.
        (parent / "enhanced-instances.json").write_text(json.dumps(
            {"instances": [{"root": name} for name in "ab"]}), "utf8")
        for name in "ab":
            root = parent / name
            self.assertEqual(paths.program_root(root), self.temp)
            accounts.bind(root, "123456789012")
            self.assertEqual(accounts.data_root(root).parent, root / "config/BoxAccounts/CN")
        self.assertFalse((parent / "BoxAccounts").exists())
        outside = self.temp / "a"
        (outside / ".shared-runtime").touch()
        self.assertEqual(paths.program_root(outside), outside)
        with patch.dict(os.environ, paths.worker_environment({}, parent / "a")):
            self.assertEqual(paths.instance_root(), parent / "a")
            (parent / "a/.shared-runtime").unlink()
            with self.assertRaises(ValueError):
                paths.instance_root()

    def test_shared_task_templates_revalidate_on_update_but_private_files_stay_local(self):
        self.shared_profiles()
        spec = {"scan_dir": "resource/base/image/lizhuang/满破", "scan_filter": "*.png"}
        folder = self.temp / "assets" / spec["scan_dir"]
        folder.mkdir(parents=True)
        template = folder / "sample.png"
        template.write_bytes(b"original")
        plans = {}
        for name in "ab":
            root = self.temp / "Instances" / name
            step = plans[root] = Step("task", "entry")
            step.bind(root, scan_files(root, spec)[template.name])
            team = root / "config/Battle/team.json"
            team.parent.mkdir(parents=True)
            team.write_text(name, encoding="utf8")
            step.bind(root, team)
            step.recheck(root)
        a, b = plans
        with self.assertRaises(ValueError):
            plans[b].bind(b, a / "config/Battle/team.json")
        template.write_bytes(b"updated")
        for root, step in plans.items():
            with self.assertRaisesRegex(ValueError, "已变化"):
                step.recheck(root)
            self.assertEqual(scan_files(root, spec)[template.name].read_bytes(), b"updated")

    def _assert_stdio_isolation(self, program, *, shared=False):
        # The worker round-trips its AVD in capabilities. No task is started.
        self.rows[0].update(adb=sys.executable, device="emulator-5556", avd="Pixel_7", autoReconnect=True)
        self.load(self.rows, maxParallel=2)
        calls = [("capabilities", {}), ("instances", {}), ("status", {}),
                 ("save_draft", {"instance": "a", "id": "local", "revision": 0, "data": {"title": "A"}}),
                 ("read_draft", {"instance": "b", "id": "local"}),
                 ("read_draft", {"instance": "a", "id": "local"}),
                 ("battle_state", {"instance": "b"}), ("queue_status", {})]
        lines = [json.dumps({"jsonrpc": "2.0", "id": i, "method": "tools/call",
                             "params": {"name": name, "arguments": args}}) for i, (name, args) in enumerate(calls)]
        cmd = [sys.executable, "-B", "-X", "utf8", str(program / "agent/project_mcp.py"), "--instances", str(self.file)]
        conf = subprocess.run([*cmd, "--print-config", "json"], cwd=self.temp, capture_output=True, encoding="utf8")
        self.assertEqual(json.loads(conf.stdout)["mcpServers"]["maafgo_enhanced"]["args"], cmd[1:])
        lines[:0] = [json.dumps({"jsonrpc": "2.0", "id": -1, "method": "initialize",
                     "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": api.IDENTITY}}),
                     json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})]
        proc = subprocess.run(cmd, cwd=self.temp, input="\n".join(lines)+"\n", capture_output=True,
                              encoding="utf8", timeout=45)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        replies = sorted(map(json.loads, proc.stdout.splitlines()), key=lambda r: r["id"])
        self.assertEqual(replies[0]["result"]["serverInfo"], api.IDENTITY)
        rows = [msg["result"] for msg in replies[1:]]
        self.assertEqual([i for i, row in enumerate(rows) if row["isError"]], [2, 4], rows)
        results = [row["structuredContent"] for row in rows]
        self.assertEqual(results[0]["maxParallel"], 2)
        self.assertEqual([s["instance"] for s in results[1]["instances"]], list("ab"))
        self.assertEqual([Path(s["projectRoot"]) for s in results[1]["instances"]],
                         [(self.file.parent / r["root"]).resolve() for r in self.rows])
        self.assertEqual([s.get("sharedRuntime", False) for s in results[1]["instances"]],
                         [shared] * 2)
        self.assertEqual(results[1]["instances"][0]["avd"], "Pixel_7")
        self.assertNotIn("avd", results[1]["instances"][1])
        self.assertEqual(results[5]["data"], {"title": "A"})
        self.assertFalse(results[6]["available"])
        self.assertEqual(results[7]["active"], [])
