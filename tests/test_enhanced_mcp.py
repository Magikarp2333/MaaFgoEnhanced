"""Local MCP contract. All writes are temporary, all devices and MXU calls are simulated."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
import project_mcp as api
from battle.runtime import progress, run_policy
from battle_editor.storage import EditorError
from battle_editor.native_jobs import build_job


class EnhancedMCPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = api.build_initial_catalog(ROOT)
        raw = json.loads((ROOT / "tests/fixtures/bbc/爱尔奎特_光狐_光狐.json").read_bytes())
        cls.data = api.import_bbc_document(ROOT, raw)["data"]

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        opts = self.root / "options"
        opts.mkdir()
        for key in ("Chaldea导入手动输入", "原生自动战斗助战方式"):
            shutil.copy2(ROOT / "assets/options" / (key + ".json"), opts)
        self.runner = api.NativeRunner(self.root, "dummy", "memory")
        self.launch = self.enterContext(patch.object(self.runner, "launch", return_value={"status": "starting"}))
        self.server = api.Backend(self.root, self.runner)
        self.server._catalog = self.catalog
        self.call = self.server.call
        self.record = self.call("create_project", {"name": "编队", "data": self.data})
        self.identity = {k: self.record[k] for k in ("name", "hash")}
        self.battle = {"kind": "battle", **self.identity}
        self.policy = self.root / "config/Tactics/projects" / self.record["name"]
        self.policy.parent.mkdir(parents=True)

    def authorize(self, **values):
        self.policy.write_text(json.dumps({"sha256": self.record["hash"], **values}), "utf8")

    def test_bundled_cards_preview_matches_job_and_preserves_local_opt_out(self):
        from battle.perception.config import CARD_FEATURES
        path = self.root / "config/card_fusion.json"
        self.assertFalse(self.call("capabilities", {})["native"]["fusionDefaults"]["cards"])
        missing = self.call("preview_job", {**self.battle, "fusion": {"cards": True}})
        self.assertFalse(missing["canStart"])
        self.assertTrue(any("普通卡融合不可用" in b for b in missing["blockers"]))
        for relative in (CARD_FEATURES, "resource/base/image/CommandCards/manifest"):
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / (relative if relative == CARD_FEATURES else "assets/" + relative), target)
        self.assertFalse(path.exists())
        for local, override, expected in ((None, None, True), (None, False, False), (False, None, False),
                                          (False, True, True), (True, None, True)):
            with self.subTest(local=local, override=override):
                if local is not None:
                    path.write_text(json.dumps({"enabled": local}), "utf8")
                request = dict(self.battle)
                if override is not None:
                    request["fusion"] = {"cards": override}
                preview = self.call("preview_job", request)
                self.assertTrue(preview["canStart"], preview["blockers"])
                self.assertEqual(preview["fusion"], {"np": True, "cards": expected, "equip": True})
                self.call("start_job", {"planId": preview["planId"]})
                self.assertEqual(self.launch.call_args.args[0].fusion, preview["fusion"])
                self.assertIs(self.call("capabilities", {})["native"]["fusionDefaults"]["cards"], local is not False)
        self.runner.layer = "jp"
        self.assertFalse(self.call("capabilities", {})["native"]["fusionDefaults"]["cards"])
        with self.assertRaisesRegex(ValueError, "仅支持国服"):
            self.call("preview_job", {**self.battle, "fusion": {"cards": True}})
        self.runner.layer = "cn"
        (self.root / CARD_FEATURES).write_bytes(b"bad data")
        self.assertFalse(self.call("preview_job", self.battle)["canStart"])
        path.unlink()
        fallback = self.call("preview_job", self.battle)
        self.assertTrue(fallback["canStart"])
        self.assertFalse(fallback["fusion"]["cards"])

    def test_np_fusion_default_matches_preview_launch_and_explicit_overrides(self):
        config = self.root / "config/np_fusion.json"
        self.assertFalse(config.exists())
        self.assertEqual(self.call("capabilities", {})["native"]["fusionDefaults"],
                         {"np": True, "cards": False, "equip": True})
        for local, override, expected in ((None, None, True), (None, False, False),
                                          (False, None, False), (False, True, True), (True, False, False)):
            with self.subTest(local=local, override=override):
                if local is not None:
                    config.write_text(json.dumps({"enabled": local}), "utf-8")
                request = dict(self.battle)
                if override is not None:
                    request["fusion"] = {"np": override}
                preview = self.call("preview_job", request)
                self.assertIs(preview["fusion"]["np"], expected)
                self.call("start_job", {"planId": preview["planId"]})
                self.assertEqual(self.launch.call_args.args[0].fusion, preview["fusion"])
                self.assertIs(self.call("capabilities", {})["native"]["fusionDefaults"]["np"], local is not False)
        self.runner.layer = "jp"
        self.assertFalse(self.call("capabilities", {})["native"]["fusionDefaults"]["np"])
        with self.assertRaisesRegex(ValueError, "仅支持国服"):
            self.call("preview_job", {**self.battle, "fusion": {"np": True}})

    def test_discovery_modern_and_legacy(self):
        self.assertEqual(set(api.workshop_tools()), api.WORKSHOP)
        expected = set(api.TOOLS) | api.WORKSHOP | api.mxu.TOOLS.keys()
        for meta in ({}, {api.mxu.META + "protocolVersion": api.mxu.MODERN,
                          api.mxu.META + "clientCapabilities": {}}):
            response = self.server.dispatch({"jsonrpc": "2.0", "method": "tools/list", "id": 1, "params": {"_meta": meta}})
            result = response["result"]
            names = [t["name"] for t in result["tools"]]
            self.assertCountEqual(names, expected)
            self.assertEqual("resultType" in result, bool(meta))
            for row in result["tools"]:
                schema = row["inputSchema"]
                self.assertFalse(schema["additionalProperties"])
                self.assertTrue(set(schema["required"]) <= schema["properties"].keys())

    def test_real_stdio_from_other_working_directory(self):
        messages = [
            ("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}),
            ("tools/list", {}), ("tools/call", {"name": "capabilities"}),
            ("tools/call", {"name": "inspect_mxu_task", "arguments": {"instance_id": "offline"}}),
            ("tools/call", {"name": "preview_job", "arguments": {"kind": "inventory"}}),
            ("tools/call", {"name": "start_job", "arguments": {"planId": "unknown"}}),
            ("ping", {}),
        ]
        lines = [json.dumps({"jsonrpc": "2.0", "method": m, "params": p, "id": i}) for i, (m, p) in enumerate(messages)]
        lines.insert(1, json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        lines.append('{"jsonrpc":"2.0","id":1,"method":"ping","method":"tools/call"}')
        proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ROOT / "agent/project_mcp.py")],
                              cwd=self.root, env={k: v for k, v in os.environ.items() if not k.startswith("MAAFGO_")},
                              input="\n".join(lines)+"\n", capture_output=True, encoding="utf8", timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        replies = [json.loads(line) for line in proc.stdout.splitlines()]
        replies.sort(key=lambda r: len(messages) if r["id"] is None else r["id"])
        self.assertEqual([r["id"] for r in replies], [*range(len(messages)), None])
        self.assertEqual(replies[-1]["error"]["code"], -32700)
        self.assertGreater(replies[3]["result"]["structuredContent"]["total"], 0)
        self.assertFalse(replies[4]["result"]["structuredContent"]["canStart"])
        self.assertTrue(replies[5]["result"]["isError"])
        self.assertFalse(replies[2]["result"]["structuredContent"]["native"]["deviceConfigured"])
        self.assertFalse((self.root / "config/maa_option.json").exists())

    def test_workshop_and_mxu_do_not_use_a_controller(self):
        server = api.Backend(ROOT, api.NativeRunner(ROOT))
        with patch.dict(os.environ, {"MAAFGO_MCP_TOKEN": "", "MAAFGO_MCP_PID": ""}):
            result = server.call("search", {"kind": "servant", "query": "孔明", "page": 1})
            self.assertTrue(result["results"])
            self.assertIn("results", server.call("lookup_bond", {"servantId": 501900, "scopes": [],
                           "mode": "any", "ascension": None, "ownedOnly": False, "page": 1}))
            self.assertIn("effects", server.call("get_equip", {"id": 9400340}))
            with self.assertRaises(EditorError):
                server.call("search", {"query": "孔明"})
            task = {"task": "登录", "servant": None, "level": None, "options": []}
            plan = server.call("plan_mxu_tasks", {"expected": ["登录"], "changes": [{"op": "add", "step": task}]})
            self.assertIn("://tab-sharing/", plan["import"]["text"])
            self.assertTrue(server.call("workshop_state", {})["mxuDraft"]["tasks"])
            server.call("reset_workshop", {})
            self.assertFalse(server.call("workshop_state", {})["mxuDraft"]["tasks"])
            self.assertFalse(server.call("preview_run", {"instance_id": "offline", "tasks": [{"name": "登录"}]})["canStart"])
            with self.assertRaises(EditorError) as failed:
                server.call("start_run", {"plan_id": "example", "request_id": "once"})
            self.assertEqual(failed.exception.code, "unpaired")

    def test_mxu_preserves_confirmation_and_never_exposes_invalid_arguments(self):
        self.enterContext(patch.dict(os.environ, MAAFGO_MCP_TOKEN="a"*64, MAAFGO_MCP_PID="42",
                                     USERPROFILE=str(self.root), HOME=str(self.root)))
        self.addCleanup(self.server.desktop.closed.set)
        with patch.object(api.mxu, "_call", return_value=({"status": "awaiting_confirmation", "runId": "r"}, None)) as bridge:
            answer = self.call("start_run", {"plan_id": "abc", "request_id": "req"})
            self.assertEqual(answer["status"], "awaiting_confirmation")
            self.assertEqual(bridge.call_args.args[1], {"planId": "abc", "requestId": "req"})
            with self.assertRaises(EditorError):
                self.call("start_run", {"plan_id": "abc", "request_id": "req", "run": True})
            self.assertEqual(bridge.call_count, 1)
        self.launch.assert_not_called()

    def test_storage_and_import_conflicts(self):
        self.assertEqual(self.call("import_chaldea", {"source": self.record["name"]})["data"], self.data)
        with self.assertRaises(EditorError):
            self.call("import_chaldea", {"source": "https://example.org/unknown"})
        self.assertTrue(self.call("favorite", {"name": "编队", "favorite": True})["favorite"])
        draft = {"id": "test", "revision": 0, "data": {}}
        saved = self.call("save_draft", draft)
        self.assertEqual(self.call("read_draft", {"id": "test"}), saved)
        with self.assertRaises(EditorError):
            self.call("save_draft", draft)
        self.authorize(seals=1)
        updated = {**self.data, "team": {**self.data["team"], "name": "新方案"}}
        self.call("update_project", {**self.identity, "data": updated})
        self.assertIn("policyError", self.call("read_project", {"name": "编队"}))
        self.assertTrue(list(self.server.storage.backup_dir.glob("*.json")))
        with self.assertRaises(EditorError):
            self.call("update_project", {**self.identity, "data": self.data})
        with self.assertRaises(ValueError):
            self.call("preview_job", self.battle)

    def test_single_use_and_budget_change(self):
        self.authorize(seals=2, refills={"gold": 1, "silver": 2})
        preview = self.call("preview_job", {**self.battle, "options": {"count": 3, "limits": {"seals": 1}}})
        self.assertEqual(preview["policy"]["seals"], 1)
        self.launch.assert_not_called()
        self.call("start_job", {"planId": preview["planId"]})
        self.assertEqual(self.launch.call_args.args[0].count, 3)
        with self.assertRaises(ValueError):
            self.call("start_job", {"planId": preview["planId"]})
        preview = self.call("preview_job", self.battle)
        self.authorize(seals=2, refills={"silver": 2, "gold": 1})
        with self.assertRaisesRegex(ValueError, "重新预览"):
            self.call("start_job", {"planId": preview["planId"]})
        self.assertEqual(self.launch.call_count, 1)

    def test_strategy_only_requires_explicit_current_team(self):
        record = self.call("create_project", {"name": "仅策略", "data": {"actions": []}})
        job = {"name": record["name"], "hash": record["hash"], "kind": "battle"}
        with self.assertRaisesRegex(ValueError, "useCurrentTeam"):
            self.call("preview_job", job)
        opts = {"useCurrentTeam": True}
        native = self.server._plan({**job, "options": opts})
        self.assertEqual(list(native.override), [native.entry])
        self.assertTrue(native.validation["valid"])
        with self.assertRaises(ValueError):
            self.call("preview_job", {**job, "options": {**opts, "automatic": True}})
        with self.assertRaises(ValueError):
            self.call("preview_job", {**job, "kind": "formation"})

    def test_explicit_bond_stop_checks_all_slots_and_survives_recovery(self):
        job = self.server._plan({**self.battle, "options": {"count": 30, "stopOnBondMax": True}})
        self.assertTrue(job.battle_options["stopOnBondMax"])
        self.assertTrue(job.override["结算-羁绊满停止"]["enabled"])
        settings = job.override["原生自动战斗-羁绊停止配置"]["attach"]
        self.assertEqual(settings["native_bond_stop_mode"], "slots")
        self.assertTrue(all(settings[f"native_bond_stop_slot_{i}"] for i in range(1, 7)))
        with self.assertRaises(ValueError):
            self.server._plan({**self.battle, "options": {"stopOnBondMax": 1}})

    def select_grand_friend(self):
        data = json.loads(json.dumps(self.data))
        data["team"]["onFieldSvts"][2]["grandSvt"] = True
        self.record = self.call("create_project", {"name": "冠位编队", "data": data})
        self.battle = {k: self.record[k] for k in ("name", "hash")}
        self.battle["kind"] = "battle"
        self.policy = self.root / "config/Tactics/projects" / self.record["name"]

    def test_spectrum_uses_only_last_verified_row_and_requires_friend(self):
        opts = {"spectrumAlpha": True, "stopOnBondMax": True}
        with self.assertRaisesRegex(ValueError, "冠位好友"):
            self.server._plan({**self.battle, "options": opts})
        self.select_grand_friend()
        job = self.server._plan({**self.battle, "options": opts})
        self.assertIn("support/friend.png", job.icons)
        self.assertTrue(job.battle_options["spectrumAlpha"])
        self.assertTrue(job.override[job.entry]["attach"]["raid_qp_guard"])
        self.assertEqual(job.policy["refills"], {})
        self.assertEqual(job.override["点击关卡"]["next"], ["进本-点击上一次关卡"])
        row = job.override["进本-点击上一次关卡"]
        self.assertEqual(row["recognition"]["type"], "And")
        self.assertEqual(row["recognition"]["param"]["all_of"][-1]["recognition"]["param"]["expected"], "40")
        support = job.override["Chaldea助战action"]["attach"]
        self.assertTrue(support["cn_grand_friend_only"])
        self.assertFalse(support["fallback_after_refresh"])
        self.assertTrue(job.override["原生自动战斗-羁绊停止配置"]["attach"]["review_obscured_bond_cap"])
        for bad in ({"automatic": True}, {"spectrumAlpha": 1}, {"stopOnBondMax": False}):
            with self.assertRaises(ValueError):
                self.server._plan({**self.battle, "options": {**opts, **bad}})

    def test_guarded_raid_refill_restrictions_in_preview_and_at_runtime(self):
        self.select_grand_friend()
        with self.assertRaises(ValueError):
            run_policy.verify_raid_policy(None)
        opts = {"spectrumAlpha": True, "stopOnBondMax": True}
        for budget in ({"refills": {"gold": 1}}, {"refills": {"blue": 1}, "refillReserves": {"blue": 100}},
                       {"refills": {"colorful": 1}}, {"flameLimits": {"1": 1}}, {"seals": 1},
                       {"refills": {"gold": 1, "silver": 2}, "refillReserves": {"gold": 100, "silver": 100}},
                       {"refills": {"copper": 5}, "refillReserves": {"copper": 99}}):
            self.authorize(**budget)
            self.assertEqual(self.server._plan({**self.battle, "options": opts}).policy["refills"], {})
            limits = {k: v for k, v in budget.items() if k != "refillReserves"}
            with self.assertRaises(ValueError):
                self.server._plan({**self.battle, "options": {**opts, "limits": limits}})
        self.authorize(refills={"gold": 2}, refillReserves={"gold": 100})
        job = self.server._plan({**self.battle, "options": {**opts, "limits": {"refills": {"gold": 1}}}})
        self.assertEqual(job.policy["refills"], {"gold": 1})

    def test_support_refresh_is_bounded_and_part_of_recovery(self):
        job = self.server._plan({**self.battle, "options": {"count": 22, "supportRefreshInterval": 3}})
        self.assertTrue(job.override[job.entry]["attach"]["support_refresh_enabled"])
        self.assertEqual(job.override[job.entry]["attach"]["support_refresh_interval"], 3)
        self.assertEqual(job.battle_options["supportRefreshInterval"], 3)
        for bad in (0, 1000, "3", True):
            with self.assertRaises(ValueError):
                self.server._plan({**self.battle, "options": {"supportRefreshInterval": bad}})

    def test_expiry_run_ids_and_disallowed_controls(self):
        with patch("project_mcp.time.monotonic", return_value=1):
            plan = self.call("preview_job", {"kind": "inventory"})
        with patch("project_mcp.time.monotonic", return_value=302), self.assertRaises(ValueError):
            self.call("start_job", {"planId": plan["planId"]})
        self.runner.info.update(runId="new")
        with self.assertRaises(ValueError):
            self.call("stop", {"runId": "old"})
        for fields in ({"device": "any"}, {"entry": "abc"}, {"options": {"override": {}}},
                       {"fusion": {"cards": 1}}, {"options": {"count": True}},
                       {"options": {"limits": {"seals": 1}}}, {"options": {"limits": {"refills": {"colorful": 1}}}}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.call("preview_job", {**self.battle, **fields})
        self.launch.assert_not_called()

    def test_child_loads_only_reduced_permissions_and_checks_changes(self):
        self.authorize(refills={"gold": 2}, seals=2, flames={"123": 14}, flameLimits={"4": 2})
        limits = {"refills": {}, "seals": 1, "flameLimits": {"4": 0}}
        job = self.server._plan({**self.battle, "options": {"limits": limits}})
        path = self.root / "policy.json"
        path.write_text(json.dumps(job.snapshot))
        args = {"chaldea_import_source": job.name}
        with patch.dict(os.environ, {"MAAFGO_PROGRESS_DIR": str(self.root)}):
            policy = run_policy.load_policy(args, self.root)
            self.assertEqual((policy.apples, policy.seals, policy.flame_limits), ({}, 1, {4: 0}))
            self.authorize(seals=3)
            with self.assertRaisesRegex(ValueError, "重新预览"):
                run_policy.load_policy(args, self.root)

    def test_all_native_entries_and_templates(self):
        for kind, settings in (("tower", {}), ("ooku", {"skip": True}), ("chocolate", {"ten": True}),
                               ("mine", {"items": ["gold"], "bonuses": ["box"], "resets": 1})):
            preview = self.call("preview_job", {"kind": kind, "options": {"limit": 2, **settings}})
            self.assertFalse(preview["canStart"])
            self.assertNotIn("planId", preview)
            self.assertIn(f"events/{kind}/end.png", preview["requiredTemplates"])
        self.assertIn("events/mine/resetConfirm.png", preview["requiredTemplates"])
        for opts in ({"limit": 0}, {"limit": 1, "items": ["../escape"]}, {"limit": 1, "project": "x"},
                     {"limit": 1, "oneClick": True, "items": ["test"]}):
            with self.assertRaises(ValueError):
                self.call("preview_job", {"kind": "mine", "options": opts})
        plan = self.server._plan({**self.identity, "kind": "formation", "options": {"autoEquip": False}})
        self.assertEqual(plan.override["执行自动编队"]["next"], [])
        plan = build_job(self.runner, {"kind": "inventory", "options": {"scope": "equips", "bondOnly": True}})
        self.assertFalse(plan.override["个人库存-执行构建"]["attach"]["scan_servants"])

    def test_progress_timestamps_do_not_refresh_old_observations(self):
        self.runner.temp = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(self.runner.temp.cleanup)
        with patch.dict(os.environ, {"MAAFGO_PROGRESS_DIR": self.runner.temp.name}):
            with patch("time.time", return_value=100):
                progress.publish(state={"scene": "main"}, npPercent={"1": 100})
            with patch("time.time", return_value=120):
                progress.publish(completed=1)
                current = self.runner.status()["progress"]
                self.assertEqual(current["observedAgeSeconds"], 20)
                self.assertEqual(current["evidenceAgeSeconds"], 20)
                progress.publish(state=None, npPercent={}, statuses={}, readiness={})
                self.assertNotIn("observedAgeSeconds", self.runner.status()["progress"])


if __name__ == "__main__":
    unittest.main()
