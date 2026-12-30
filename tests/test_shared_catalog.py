"""Shared app resources must never select the app's or a sibling's inventory."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent.battle_editor.bond_optimizer import BondPlanner
from agent.battle_editor.catalog import build_catalog, build_initial_catalog, resolve_media
from agent.battle_editor.equip_filters import read_equip_filters
from agent.battle_editor.np_cards import NpCardRenderer
from agent.core import paths


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


class SharedCatalogTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.install = Path(temporary.name).resolve()
        self.enterContext(patch.object(paths, "_INSTALL", self.install))
        self.a, self.b = (self.install / "Instances" / name for name in ("a", "b"))
        for instance in (self.a, self.b):
            instance.mkdir(parents=True)
            (instance / ".shared-runtime").touch()
        custom = self.install / "agent/custom"
        write(custom / "servant_list.json", {"servants": [
            {"id": "100", "name": "共享从者", "images": ["f_1000.png"]}]})
        write(custom / "equip_list.json", {"equips": [{"id": "900", "images": ["f_9000.png"]}]})
        write(custom / "bond_completion_costs.json", {"servants": {"100": 9}, "equips": {"900": 5}})
        self.image = self.install / "assets/resource/base/image/servant_face/f_1000.png"
        self.image.parent.mkdir(parents=True)
        self.image.touch()

    def test_shared_media_and_private_inventory_and_support_extensions(self):
        for root, sid in ((self.install, 999), (self.a, 100)):
            write(root / "config/Inventory/player_servants.json",
                  {"schema_version": 1, "kind": "servants", "count": 1,
                   "servants": [{"id": sid}], "scan_complete": True})
        extension = self.a / "config/SupportCE"
        write(extension / "manifest.json", {"schemaVersion": 1, "type": "maafgo-support-ce",
              "name": "独立扩展", "version": "1", "equips": [{"id": 900, "name": "礼装",
              "templates": {"满破": "满破/a.png"}, "images": {"team": "team/a.png"}}]})
        for relative in ("满破/a.png", "team/a.png"):
            (extension / relative).parent.mkdir()
            (extension / relative).touch()

        for build in (build_initial_catalog, build_catalog):
            a, b = build(self.a), build(self.b)
            self.assertEqual(a["inventory"]["servants"], [100])
            self.assertEqual(b["inventory"]["servants"], [])
            self.assertEqual(a["equips"][0]["image"], "/media/equip/f_9000.png")
            self.assertIsNone(b["equips"][0]["image"])
            for instance, result in ((self.a, a), (self.b, b)):
                self.assertEqual(result["servants"][0]["image"], "/media/servant/f_1000.png")
                self.assertEqual(resolve_media(instance, "servant", "f_1000.png"), self.image)
                self.assertFalse((instance / "agent").exists())
        self.assertEqual(resolve_media(self.a, "supportce", "support_900_max.png"), extension / "满破/a.png")
        self.assertIsNone(resolve_media(self.b, "supportce", "support_900_max.png"))
        self.assertEqual(set(BondPlanner(self.a).owned_servants), {100})
        self.assertFalse(BondPlanner(self.b).owned_servants)

    def test_packaged_cards_and_filter_data(self):
        (self.install / "resource/base/image/CommandCards").mkdir(parents=True)
        write(self.install / "agent/battle_editor/data/equip_filters.json",
              {"schemaVersion": 1, "equips": {"900": {}}})
        for instance in (self.a, self.b):
            self.assertEqual(NpCardRenderer(instance)._resource_root(), self.install / "resource")
            self.assertIn("900", read_equip_filters(instance)["equips"])

    def test_a_private_directory_inside_the_install_is_not_a_public_media_source(self):
        private = self.b / "config/SupportCE/team"
        private.mkdir(parents=True)
        (private / "f_9000.png").touch()
        directory = self.install / "assets/resource/base/image/EquipFaces/team"
        directory.parent.mkdir()
        try:
            directory.symlink_to(private, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"Directory symlinks unavailable: {exc}")
        self.assertIsNone(resolve_media(self.a, "equip", "f_9000.png"))
        self.assertIsNone(build_initial_catalog(self.a)["equips"][0]["image"])
