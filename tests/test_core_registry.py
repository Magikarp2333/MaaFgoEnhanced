"""Agent startup order and platform gates, without starting a server or loading a device."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import call, patch

from agent.core import registry


AGENT = Path(__file__).resolve().parents[1] / "agent"
ANDROID_ONLY = ("current_quest_action", "android_grand_action")
DESKTOP_ONLY = (
    "bbc_action", "bbc_start", "bbc_stop", "chaldea_import_action", "bbc_to_chaldea_action",
    "battle_editor_action", "bond_flame_once", "bond_replace_once", "merlin_skill_guard", "raid_loot_guard",
    "farm_route_action",
)
SHARED = (
    "box_action", "material_exchange_action", "expball_action", "ticket_summon_action",
    "formation_action", "teapot_action", "bond_completion_action", "bond_rotation_action",
    "current_bond_completion_action", "inventory_scan_action", "box_scan_action", "servant_up_action",
    "general_navigation_action", "ocr_logger", "support_action", "auto_battle_action",
    "auto_battle_repeat_action", "apple_refill_action", "event_entry_action", "event_tools",
    "finale_recognition", "bond_stop_action", "main_story_recognition", "main_story_action",
    "main_interlude_action", "interlude_recognition", "interlude_action", "strengthening_recognition",
    "strengthening_action", "free_quest_recognition", "free_quest_action", "ordeal_call_action",
)


class AgentRegistryTests(unittest.TestCase):
    def test_registration_probe_runs_on_import_in_both_platform_modes(self):
        # Simulate runpy from outside the installation while keeping the standard library available.
        paths = [p for p in sys.path if p not in (str(AGENT), str(AGENT / "custom"))]
        stubs = {
            "maa.agent.agent_server": SimpleNamespace(AgentServer=object()),
            "maa.tasker": SimpleNamespace(Tasker=object()),
            "mfaalog": SimpleNamespace(debug=lambda _: None),
            "core.registry": registry,
        }
        for platform, setting, expected in (
            ("win32", "", DESKTOP_ONLY + SHARED),
            ("linux", "", DESKTOP_ONLY + SHARED),
            ("android", "", SHARED + ANDROID_ONLY),
            ("win32", "android", SHARED + ANDROID_ONLY),
        ):
            with self.subTest(platform=platform, setting=setting), patch.dict(sys.modules, stubs), \
                    patch.object(sys, "platform", platform), patch.object(sys, "path", paths.copy()), \
                    patch.dict(os.environ, MAAFGO_PLATFORM=setting), patch.object(registry, "import_module") as load:
                runpy.run_path(str(AGENT / "main.py"), run_name="_registration_probe")
                self.assertEqual(sys.path[:2], [str(AGENT / "custom"), str(AGENT)])
                self.assertEqual(load.call_args_list, [call(name) for name in expected])

    def test_invalid_or_duplicate_entries_fail_before_the_first_import(self):
        first = registry.RegistrationGroup("first", ("common",))
        for invalid in (
            registry.RegistrationGroup("first", ("other",)),
            registry.RegistrationGroup("second", ("common",), desktop_only=True),
            registry.RegistrationGroup("second", ("custom.common",)),
        ):
            with self.subTest(group=invalid), patch.object(registry, "AGENT_GROUPS", (first, invalid)), \
                    patch.object(registry, "import_module") as load:
                with self.assertRaises(ValueError):
                    registry.register_agent_modules(android=True)
                load.assert_not_called()

    def test_import_error_prevents_subsequent_registration(self):
        error = ImportError("missing registration dependency")
        with patch.object(registry, "import_module", side_effect=[None, error]) as load:
            with self.assertRaises(ImportError) as caught:
                registry.register_agent_modules(android=True)
        self.assertIs(caught.exception, error)
        self.assertEqual(load.call_args_list, [call(name) for name in SHARED[:2]])

    @unittest.skipUnless(all(find_spec(name) for name in ("maa", "cv2", "numpy", "PIL", "onnxruntime")),
                         "requires the MaaFramework test environment")
    def test_android_copy_registers_the_same_actions_recognitions_and_sinks_as_source(self):
        # Maa's server mode is process-wide. Never initialize it in the main test runner.
        probe = """
import json, runpy, sys
from pathlib import Path
from maa.agent.agent_server import AgentServer
agent = Path(sys.argv[1])
if sys.argv[2] == "source":
    sys.path.insert(0, str(agent.parent))
    from agent import main
else:
    assert not (agent / "battle_editor").exists()
    runpy.run_path(str(agent / "main.py"), run_name="_registration_probe")
    assert not any(name.startswith("battle_editor") for name in sys.modules)
    from modules.farm.quest_match import BUNDLED, read_index
    assert read_index(BUNDLED) and BUNDLED.is_relative_to(agent)
print(json.dumps({
    "actions": sorted(AgentServer._custom_action_holder),
    "recognitions": sorted(AgentServer._custom_recognition_holder),
    "sinks": sorted(type(s).__name__ for s in AgentServer._sink_holder.values()),
}))
"""
        env = {k: v for k, v in os.environ.items() if not k.startswith("MAAFGO_")}
        env["MAAFGO_PLATFORM"] = "android"
        with TemporaryDirectory() as folder:
            packaged = Path(folder).resolve() / "agent"
            with patch.object(sys, "path", sys.path.copy()):
                from tools.prepare_android import copy_agent
                copy_agent(AGENT, packaged)

            def registrations(path, mode):
                result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", probe, str(path), mode],
                                        env=env, cwd=folder, capture_output=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stderr.decode("utf8", errors="replace"))
                return json.loads(result.stdout.splitlines()[-1])

            source = registrations(AGENT, "source")
            self.assertIn("scan_cn_box", source["actions"])
            self.assertIn("inspect_current_quest", source["actions"])
            self.assertIn("native_bond_max", source["recognitions"])
            self.assertIn("BondStopLifecycle", source["sinks"])
            self.assertEqual(registrations(packaged, "packaged"), source)
