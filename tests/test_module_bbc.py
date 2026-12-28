"""Controller-free BBC bridge contract tests."""
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from agent.modules.bbc import battle, connection, conversion
from agent.core.storage import ProjectError


class BridgeTests(unittest.TestCase):
    def test_import_in_both_layouts_with_only_standard_library(self):
        root = Path(__file__).resolve().parents[1]
        for base, prefix in ((root, "agent."), (root / "agent", "")):
            code = f"""
import sys
sys.path.insert(0, sys.argv[1])
from {prefix}modules.bbc import battle, connection, conversion
from {prefix}battle_editor.bbc_roundtrip import export_bbc_source
assert not set(sys.modules).intersection(("maa", "psutil", "socket", "mfaalog", "chaldea", "subprocess"))
"""
            with self.subTest(prefix=prefix):
                subprocess.run([sys.executable, "-B", "-I", "-S", "-c", code, str(base)], check=True, timeout=10)

    def test_explicit_emulators_and_legacy_auto(self):
        for config, expected, actual in (
            ({"connect": "connect_mumu", "mumu_index": "2", "mumu_app_index": "3"},
             {"path": "", "index": 2, "app_index": 3, "pkg": "com.bilibili.fatego"},
             {"mumu_path": "", "emulator_index": 2, "app_index": 3, "pkg": "com.bilibili.fatego"}),
            ({"connect": "connect_ld", "ld_index": "2", "ld_path": "player"},
             {"path": "player", "index": 2}, {"ld_path": "player", "emulator_index": 2}),
            ({"connect": "connect_adb", "manual_port": "localhost:5555"},
             {"ip": "localhost:5555"}, {"ip": "localhost:5555"}),
        ):
            command, args = connection.connection_options(config)
            self.assertEqual(args, expected)
            self.assertTrue(connection.params_match(command, args, actual))
            self.assertFalse(connection.params_match(command, args, {}))
        self.assertEqual(connection.connection_options({}), ("auto", {"mode": "auto"}))
        self.assertEqual(connection.connection_options({}, verifying=True), ("auto", {}))
        self.assertTrue(connection.params_match("auto", {}, {"detected": True}))

    def test_native_requires_pinned_endpoint_and_explicit_idle(self):
        device = connection.endpoint("LOCALHOST:16384")
        status = {"connected": True, "device_info": {"emulator_params": {"ip": "localhost:16384"}}}
        self.assertFalse(connection.project_matches(device, status))
        self.assertTrue(connection.project_matches(device, dict(status, running=False)))
        self.assertTrue(connection.project_matches(device, dict(status, running=True), idle=False))
        for malformed in ("auto", "192.0.2.1:16384", "127.0.0.1:65000", "127.0.0.1:65536"):
            status["device_info"]["emulator_params"]["ip"] = malformed
            self.assertFalse(connection.project_matches(device, status, idle=False))

    def test_options_and_startup_limits(self):
        attach = {"bbc_team_config": "a.json", "run_count": "2", "apple_type": "silver", "battle_type": 6}
        cfg = battle.BattleOptions.parse(attach)
        self.assertEqual((cfg.run_count, cfg.battle_type), (2, battle.BattleType.MAIN_STORY))
        for invalid in (dict(attach, battle_type=7), dict(attach, run_count=None), {}):
            with self.assertRaises(battle.InvalidBattleOptions):
                battle.BattleOptions.parse(invalid)
        self.assertEqual(battle.attempts(mixed_map=True), battle.Attempts(1, 1))
        self.assertEqual(battle.attempts(mixed_map=False), battle.Attempts(2, 3))
        self.assertTrue(battle.start_conflict({"start_method": "already_running"}, mixed_map=True))
        self.assertFalse(battle.start_conflict({"device_running": True}, mixed_map=False))
        self.assertTrue(battle.startup({"battle_running": True, "device_running": True}).confirmed)
        self.assertTrue(battle.startup({"device_running": True}).error)
        self.assertEqual(battle.startup({"top_label": "请设置阵容"}), battle.Startup())

    def test_popup_deduplication_and_no_unintended_approval(self):
        state = {"finished": False}
        msg = {"event": "popup_show", "popup_title": "助战排序不符合", "popup_id": "1"}
        self.assertIsNone(battle.claim_popup(dict(msg, event="popup_closed"), state, False, True))
        decision = battle.claim_popup(msg, state, False, True)
        self.assertFalse(decision.reply)
        self.assertFalse(state["finished"])
        self.assertIsNone(battle.claim_popup(msg, state, True, True))
        self.assertTrue(decision.apply(state))
        self.assertTrue(state["finished"])
        self.assertEqual(state["popup_title"], "助战排序不符合")
        other = {"finished": False}
        decision = battle.claim_popup(dict(msg, popup_title="队伍配置错误"), other, False, True)
        self.assertTrue(decision.reply)
        self.assertFalse(decision.apply(other))
        self.assertFalse(other["finished"])
        disclaimer = {"popup_title": "脚本停止", "popup_message": "免责声明"}
        self.assertFalse(battle.claim_popup(disclaimer, other, True, True).apply(other))

    def test_script_end_priority_and_mixed_route(self):
        for message, success, restart in (
            ("页面0任务结束", True, False),
            ("页面0任务结束 未检测到刷本阶段 疑似游戏已闪退", False, False),
            ("页面0任务结束\n高速接口获取截图失败", False, True),
        ):
            state = {"finished": False, "popup_title": "", "popup_message": ""}
            popup = battle.claim_popup({"popup_title": "脚本停止", "popup_message": message}, state, False, False)
            self.assertTrue(popup.apply(state))
            outcome = battle.outcome(state, state["popup_title"], state["popup_message"])
            self.assertEqual((outcome["success"], outcome.get("need_restart", False)), (success, restart))
            self.assertNotIn("\n", outcome.get("error", ""))
        self.assertTrue(battle.outcome({}, "未知", "")["success"])
        self.assertFalse(battle.outcome({"ordeal_route": True}, "未知", "")["success"])
        self.assertFalse(battle.support_error([
            SimpleNamespace(completed=False, name="有助战错误"), SimpleNamespace(completed=True, name="无助战错误"),
            SimpleNamespace(completed=True, name="有助战错误"),
        ]))

    def test_roundtrip_requires_matching_origin_and_reimport(self):
        original = {"notes": "保留", "server": "cn"}

        def convert(config, filename):
            data = {"team": {}, "delegate": {}, "notes": config["notes"]}
            return conversion.preview(config, filename, data, [])

        data = convert(original, "a.json")["data"]
        validate = Mock()
        result = conversion.verified_export(data, original, convert=convert, validate=validate)
        self.assertEqual(result["config"], original)
        self.assertIsNot(result["config"], original)
        validate.assert_called_once_with(original)
        with self.assertRaises(ProjectError) as err:
            conversion.verified_export(data, dict(original, server="jp"), convert=convert, validate=validate)
        self.assertEqual(err.exception.code, "source_mismatch")
        changed = deepcopy(data)
        changed["notes"] = "无法表示"
        with self.assertRaises(ProjectError) as err:
            conversion.verified_export(changed, original, convert=convert, validate=validate)
        self.assertEqual(err.exception.code, "bbc_not_representable")
        self.assertEqual(original["notes"], "保留")

    def test_legacy_source_fields_and_forward_override(self):
        self.assertEqual(conversion.bbc_source({"bbc_source_config": " a.json "}), "a.json")
        self.assertEqual(conversion.chaldea_source({"chaldea_import_source_file": " b.json "}), "b.json")
        self.assertEqual(conversion.battle_override("a.json"),
                         {"执行BBC任务": {"attach": {"bbc_team_config": "a.json"}}})
