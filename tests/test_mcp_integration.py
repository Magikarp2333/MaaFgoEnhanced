"""Offline MCP integration. Fake launchers, local files and stdio only."""
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch, Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
import project_mcp as api
from battle_editor import mcp_stdio
from battle_editor.instance_lock import acquire, occupancy, LeaseError
from battle_editor.native_jobs import preview_risks
from battle_editor.storage import EditorError
from test_multi_mcp import FakeWorker


class Integration(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, USERPROFILE=str(self.root), HOME=str(self.root),
                                     MAAFGO_MCP_TOKEN="a"*64, MAAFGO_MCP_PID="123"))
        self.enterContext(patch.object(tempfile, "tempdir", str(self.root)))
        self.runner = api.NativeRunner(self.root, "mock", "localhost:4312")
        self.server = api.Backend(self.root, self.runner)
        self.addCleanup(self.server.desktop.closed.set)
        self.call = self.server.call

    def test_single_replay_and_durable_lookup(self):
        plan = self.call("preview_job", {"kind": "inventory"})
        args = {"planId": plan["planId"], "request_id": "read-box"}
        with patch.object(self.runner, "launch", return_value={"runId": "r", "status": "starting"}) as launch:
            self.assertEqual(self.call("start_job", args)["runId"], "r")
            other = api.Backend(self.root, self.runner)
            self.assertTrue(other.call("start_job", args)["receipt"])
            self.assertEqual(other.call("job_history", {"request_id": "read-box"})["runId"], "r")
            with self.assertRaises(EditorError):
                other.call("start_job", {**args, "planId": "different"})
            launch.assert_called_once()
        db = self.root / "config/MCP/history.sqlite3"
        self.assertNotIn(plan["planId"].encode(), db.read_bytes())

    def test_lost_response_is_not_replayed(self):
        plan = self.call("preview_job", {"kind": "inventory"})
        args = {"planId": plan["planId"], "request_id": "lost"}
        with patch.object(self.runner, "launch", side_effect=RuntimeError("offline")) as launch:
            with self.assertRaises(RuntimeError):
                self.call("start_job", args)
            self.assertEqual(self.call("start_job", args)["status"], "unconfirmed")
            launch.assert_called_once()

    def test_multi_reuse_conflict_cancel_and_history(self):
        scheduler = api.Scheduler({"a": "a", "b": "b"}, 1, api.IDENTITY, factory=FakeWorker, monitor=False)
        self.addCleanup(scheduler.close)
        scheduler.roots["a"] = self.root
        for action in ("enqueue_job", "start_job"):
            plan = scheduler.call("preview_job", {"instance": "a", "kind": "inventory"})
            args = {"instance": "a", "planId": plan["planId"], "request_id": action}
            row = scheduler.call(action, args)
            self.assertEqual(scheduler.call(action, args)["ticketId"], row["ticketId"])
            with self.assertRaises(EditorError):
                scheduler.call(action, {**args, "instance": "b"})
            with self.assertRaises(ValueError):
                scheduler.call(action, {**args, "device": "invalid"})
            if action == "enqueue_job":
                scheduler.call("cancel_queued", {"instance": "a", "ticketId": row["ticketId"]})
                self.assertEqual(scheduler.call(action, args)["status"], "cancelled")
            receipt = self.call("job_history", {"request_id": action})
            self.assertEqual(receipt["ticketId"], row["ticketId"])
        self.assertEqual(scheduler.workers["a"].calls, ["inventory"])

    def test_mxu_confirmation_reserves_project_and_serial_through_cleanup(self):
        start = {"request_id": "one", "plan_id": "p"}
        row = {"runId": "desk", "status": "awaiting_confirmation"}
        with patch.object(api.mxu, "_call", return_value=(row, None)) as bridge:
            with acquire(self.root, self.runner.device, None), self.assertRaises(LeaseError):
                self.call("start_run", start)
            bridge.assert_not_called()
            self.call("start_run", start)
            self.call("start_run", start)
            self.assertTrue(occupancy(self.root, "another", None)["externalBusy"])
            with self.assertRaises(LeaseError):
                acquire(self.root / "other", "127.0.0.1:4312", None)
            with acquire(self.root, self.runner.device, None, desktop_task=True):
                pass
            with self.assertRaises(EditorError):
                self.call("start_run", {**start, "request_id": "two"})
            self.server.desktop.closed.set()
            other = api.Backend(self.root, self.runner)
            for rid, status in (("other", "failed"), ("desk", "stopping"), ("desk", "stopped")):
                bridge.return_value = ({"runId": rid, "status": status}, None)
                other.call("get_run", {"run_id": rid})
                self.assertEqual(bool(occupancy(self.root, self.runner.device, None)), status != "stopped")

    def test_mxu_rejection_and_uncertain_start(self):
        args = {"request_id": "once", "plan_id": "p"}
        with patch.object(api.mxu, "_call") as bridge:
            for code in ("plan_changed", "invalid_reply"):
                bridge.return_value = None, code
                with self.assertRaises(EditorError):
                    self.call("start_run", args)
                self.assertEqual(bool(occupancy(self.root, self.runner.device, None)), code == "invalid_reply")

    def test_risks_follow_actual_limits(self):
        risks = preview_risks("battle", {"refills": {"colorful": 1, "silver": 0, "gold": 2},
                              "refillReserves": {"gold": 100}, "flames": {"12": 13}, "flameLimits": {1: 1},
                              "seals": 1, "recovery": {"layer": "cn"}}, {})
        groups = {r["code"]: r for r in risks}
        self.assertEqual(set(groups), {"ap", "formation", "quartz", "apples", "seals", "flame", "recovery"})
        self.assertEqual(groups["apples"]["reserve"], 100)
        self.assertEqual(groups["flame"]["slotLimits"], {"1": 1})
        result = self.call("preview_job", {"kind": "strengthening", "options": {"bondHandling": "check"}})
        self.assertEqual([x["code"] for x in result["risks"]], ["ap"])
        self.assertNotIn("quartz", result["riskLabels"])

    def test_strict_handshake_and_redaction(self):
        methods = [("tools/list", {}), ("initialize", {}), ("initialize", {"protocolVersion": "2025-06-18",
                   "capabilities": {}, "clientInfo": api.IDENTITY}), ("tools/list", {}), ("initialize", {})]
        frames = [{"method": m, "id": i, "jsonrpc": "2.0", "params": p} for i, (m, p) in enumerate(methods)]
        out = io.StringIO()
        mcp_stdio.serve(self.server, io.BytesIO(b"".join((json.dumps(m)+"\n").encode() for m in frames)), out, 2048)
        rows = list(map(json.loads, out.getvalue().splitlines()))
        self.assertEqual([i for i, r in enumerate(rows) if "error" in r], [0, 1, 3, 4])
        with patch.object(self.server, "call", side_effect=ValueError("a"*64 + r" C:\secret\path")):
            response = self.server.dispatch({"method": "tools/call", "jsonrpc": "2.0", "id": 1,
                                             "params": {"name": "status"}})
            self.assertNotIn("secret", str(response))
            self.assertNotIn("a"*64, str(response))

    def test_cancellation_duplicate_id_and_parallel_reads(self):
        started, finish = threading.Event(), threading.Event()
        out = io.StringIO()

        def hold(msg):
            if msg["id"] == 1:
                started.set()
                finish.wait(3)
            else:
                finish.set()
            return {"id": msg["id"], "result": {}}

        with ThreadPoolExecutor(2) as pool:
            sess = mcp_stdio.Session(Mock(dispatch=hold), out, pool)
            sess.ready = True
            msg = {"method": "tools/call", "jsonrpc": "2.0", "id": 1, "params": {"name": "get_context"}}
            sess.accept(msg)
            self.assertTrue(started.wait(2))
            sess.accept(msg)
            sess.accept({"method": "notifications/cancelled", "jsonrpc": "2.0", "params": {"requestId": 1}})
            sess.accept({**msg, "id": 2})
            self.assertTrue(finish.wait(2))
        rows = list(map(json.loads, out.getvalue().splitlines()))
        self.assertEqual([r["id"] for r in rows], [1, 2])
        self.assertEqual(rows[0]["error"]["code"], -32600)

    def test_registry_and_inconsistent_child(self):
        capabilities = self.call("capabilities", {})
        tools = {name for group in capabilities["tools"].values() for name in group}
        self.assertIn("capture_quest", tools)
        self.assertEqual(len(tools), 69)
        self.assertEqual(capabilities["registry"]["toolCount"], len(tools))
        weekly = self.call("farm_weekly", {"date": "2026-12-28"})
        self.assertEqual(weekly["weekId"], 100493)
        self.assertEqual(weekly["status"], "partial")
        scheduler = Mock(workers={"a": Mock(registered={"partial"})})
        with self.assertRaises(ValueError):
            api.MultiBackend(scheduler)
        scheduler.close.assert_called_once()
