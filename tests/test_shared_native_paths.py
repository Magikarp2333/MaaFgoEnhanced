"""Each native Agent binds to one data root before registering its action modules."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


def probe(install, instance):
    # Run the real desktop registrations, but never start an Agent server or controller.
    sys.path.insert(0, str(install / "agent"))
    import main
    with patch.object(main, "AgentServer"), patch.object(main, "Tasker"):
        main.main()
    assert Path.cwd() == instance

    import bond_completion_action
    import bond_rotation_planner
    import box_scan_action
    import formation_action
    import inventory_scan_action
    import mfaalog
    import support_action
    from battle.perception import tactical
    from battle.perception.composed_card import ComposedCardRecognizer
    from battle.runtime import progress, run_policy
    from chaldea import bbc_importer

    inventory = instance / "config/Inventory/player_servants.json"
    assert box_scan_action.ROOT == run_policy.ROOT == instance
    assert bond_rotation_planner._inventory_path() == inventory
    assert Path(bond_completion_action._PLAYER_SERVANTS_PATH) == inventory
    assert Path(inventory_scan_action.SERVANT_OUTPUT) == inventory
    assert tactical.TEMPLATES == instance / "config/Tactics"
    assert progress._EVIDENCE_DIR == instance / "debug/battle-observations"
    assert mfaalog._DIAGNOSTIC_PATH.parent == instance / "debug"
    assert mfaalog._DIAGNOSTIC_PATH.is_file()
    assert support_action._ROOT_DIR == instance
    assert bbc_importer.ROOT == instance
    servants, equips = bbc_importer.load_bbc_catalogs(instance)
    assert servants["local"]["SN"] == int(instance.name) and len(servants) > 1 and equips

    images = install / "assets/resource/base/image"
    formation = formation_action.AutoFormationFromChaldea()
    formation.context = SimpleNamespace(get_node_data=lambda _: {"attach": {"loaded_resource_package": "cn"}})
    formation._init_paths()
    assert formation.resource_install_root == instance and str(images) in formation.image_roots
    cards = ComposedCardRecognizer(region="CN")
    assert cards.fast_np == (instance.name == "1")
    assert images / "CommandCards" in cards.composer.roots
    assert cards._metadata


@unittest.skipUnless(all(find_spec(name) for name in ("maa", "cv2", "numpy", "PIL", "onnxruntime")),
                     "requires the MaaFramework test environment")
class SharedNativeTests(unittest.TestCase):
    def test_two_data_roots_use_the_same_agent_and_resources(self):
        with tempfile.TemporaryDirectory() as directory:
            install = Path(directory).resolve()
            shutil.copytree(Path(__file__).resolve().parents[1] / "agent", install / "agent",
                            ignore=shutil.ignore_patterns("__pycache__", "*.onnx", "media"))
            (install / "assets/resource/base/image/CommandCards").mkdir(parents=True)
            env = {k: v for k, v in os.environ.items() if not k.startswith("MAAFGO_")}
            for name in ("1", "2"):
                instance = install / "Instances" / name
                (instance / "config").mkdir(parents=True)
                (instance / ".shared-runtime").touch()
                (instance / "config/np_fusion.json").write_text(json.dumps({"enabled": name == "1"}))
                (instance / "BBchannel").mkdir()
                (instance / "BBchannel/servant_info_CH.json").write_text(json.dumps({"local": {"SN": int(name)}}))
                result = subprocess.run(
                    [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()), "--probe"],
                    cwd=install, env={**env, "MAAFGO_INSTANCE_ROOT": str(instance)}, capture_output=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stderr.decode("utf8", errors="replace"))
                self.assertFalse((instance / "agent").exists())
            self.assertFalse((install / "debug").exists())
            self.assertFalse((install / "config").exists())


if __name__ == "__main__":
    if sys.argv[1:2] == ["--probe"]:
        probe(Path.cwd(), Path(os.environ["MAAFGO_INSTANCE_ROOT"]))
    else:
        unittest.main()
