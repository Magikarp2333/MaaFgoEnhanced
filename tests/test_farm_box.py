"""Exercise the local roster without credentials, clients, network or device access."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "tools")]

from battle_editor.ai_team.training import update_training
from battle_editor.farm.box import load_box, normalize_box
from battle_editor.storage import EditorError
from import_farm_box import main, project_snapshot


CATALOG = {"servants": [{"id": 100100, "collectionNo": 2, "aliases": [100101]},
                        {"id": 200100, "collectionNo": 11}],
           "equips": [{"id": 9400010, "collectionNo": 1}]}


class FarmBoxTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.directory = self.root / "config/Farm/CN"
        self.directory.mkdir(parents=True)

    def write(self, name, data):
        (self.directory / name).write_text(json.dumps(data), encoding="utf-8")

    def test_normalization_projections_survive_roundtrip(self):
        raw = {"region": "cn", "servants": {"100100": {"lv": 55, "tdLv": 2, "skillIds": [1, 2, 0],
               "tdId": 123, "remaining": 500, "to15": 450, "bond_level": 14, "bond_limit": 16,
               "account": "fixture-private"}}, "mysticCodes": {"210": 10},
               "equips": [{"id": "9400010", "limitBreak": True}],
               "supports": [{"svtId": 100100, "lv": 90, "equip1": {"id": 9400010, "lv": 1, "limitBreak": True}}]}
        box = normalize_box(raw)
        self.assertEqual(box["servants"][100100]["skillLvs"], [0, 0, 0])
        self.assertEqual(box["servants"][100100]["tdId"], 123)
        self.assertEqual(box["servants"][100100]["remaining"], 500)
        self.assertEqual(box["equips"][9400010]["uncertain"], ["lv"])
        self.assertEqual(box["supports"][0]["equip1"]["uncertain"], [])
        self.assertNotIn("fixture-private", json.dumps(box))
        self.assertEqual(normalize_box(json.loads(json.dumps(box))), box)

    def test_bad_region_or_impossible_numbers(self):
        for fields in ({"lv": True}, {"lv": 121}, {"tdLv": 0}, {"skillLvs": [10, 11, 10]},
                       {"appendLvs": [1, 2]}, {"limitCount": 5}, {"atkFou": -1},
                       {"remaining": 100, "to15": 200},
                       {"bond_level": 12, "bond_limit": 10}):
            with self.subTest(fields=fields), self.assertRaises(EditorError):
                normalize_box({"servants": {"1": fields}})
        for extra in ({"region": "JP"}, {"mysticCodes": {"210": 11}}, {"equips": {"1": {"limitBreak": 1}}},
                      {"servants": [{"svtId": 123}, {"svtId": 123}]}, {"servants": {"1": {"svtId": 12}}}):
            with self.subTest(extra=extra), self.assertRaises(EditorError):
                normalize_box({"servants": {"1": {}}} | extra)

    def test_overrides_update_existing_only(self):
        self.write("box.json", {"region": "CN", "servants": {"1": {"lv": 40, "uncertain": ["lv"]}},
                                "mysticCodes": {"1": 1}})
        self.write("overrides.json", {"servants": {"1": {"lv": 90}}, "mysticCodes": {"1": 10},
                                      "supports": [{"svtId": 2, "lv": 100}]})
        box = load_box(self.root)
        self.assertNotIn("lv", box["servants"][1]["uncertain"])
        self.assertEqual(box["mysticCodes"], {1: 10})
        self.assertEqual(box["supports"][0]["lv"], 100)
        for patch in ({"servants": {"2": {"lv": 10}}}, {"region": "JP"}):
            self.write("overrides.json", patch)
            with self.assertRaises(EditorError):
                load_box(self.root)

    def inventory(self, kind, rows, region="CN"):
        path = self.root / "config/Inventory" / ("player_" + kind + ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"schema_version": 1, "scan_complete": True, "source": "capture",
                        "kind": kind, kind: rows, "region": region, "count": len(rows)}), encoding="utf-8")

    def test_inventory_is_joined_to_declared_training_and_does_not_mix_regions(self):
        self.inventory("servants", [{"id": "11"}, {"id": "12", "copies": 2}])
        self.inventory("equips", [{"id": "1", "limit_break": True, "limit_break_known": False}])
        update_training(self.root, 11, {"np": 3, "skills": [1, 5, 10]})
        update_training(self.root, 13, {"np": 1})
        box = load_box(self.root)
        self.assertEqual(set(box["servants"]), {11})
        self.assertEqual(box["servants"][11]["skillLvs"], [1, 5, 10])
        self.assertEqual(box["servants"][11]["tdLv"], 3)
        self.assertFalse(box["equips"][1]["limitBreak"])
        self.assertIn("limitBreak", box["equips"][1]["uncertain"])
        self.inventory("equips", [], region="JP")
        with self.assertRaises(EditorError):
            load_box(self.root)

    def test_chaldea_real_fields_and_multiple_accounts(self):
        current = {"favorite": True, "ascension": 4, "skills": [1, 2, 3], "npLv": 3, "bondLimit": 12,
                   "fouAtk3": 10, "fouHp": 20}
        user = {"region": "cn", "name": "fixture-private", "servants": {
            "2": {"cur": current, "bond": 8}, "11": {"cur": {"favorite": False}}},
            "craftEssences": {"1": {"status": 2, "lv": 50, "limitCount": 4}}, "mysticCodes": {"210": 7}}
        raw = {"users": [{}, user]}
        with self.assertRaises(ValueError):
            project_snapshot(raw, "CN", CATALOG, {})
        box, notices = project_snapshot(raw, "CN", CATALOG, {"100100": {"lvMax": 90}}, 1)
        self.assertEqual(set(box["servants"]), {100100})
        row = box["servants"][100100]
        self.assertEqual((row["tdLv"], row["lv"], row["atkFou"], row["hpFou"]), (3, 80, 500, 1400))
        self.assertIn("lv", row["uncertain"])
        self.assertTrue(box["equips"][9400010]["limitBreak"])
        self.assertNotIn("fixture-private", json.dumps((box, notices)))

    def test_chaldea_default_values_and_explicit_import(self):
        current = {"favorite": True, "ascension": 4, "npLv": 5, "fouAtk3": 20, "fouHp3": 20}
        user = {"region": "cn", "servants": {"2": {"cur": current}}, "craftEssences": {}}
        catalog = {"servants": [{"collectionNo": 2, "id": 10, "rarity": 3}], "equips": []}
        box, warnings = project_snapshot(user, "CN", catalog, {})
        row = box["servants"][10]
        self.assertEqual((row["tdLv"], row["atkFou"], row["hpFou"]), (1, 0, 0))
        self.assertIn("tdLv", row["uncertain"])
        self.assertTrue(any("手动规划档" in w for w in warnings))
        user["lastImportId"] = "fixture-private"
        box, warnings = project_snapshot(user, "CN", catalog, {})
        row = box["servants"][10]
        self.assertEqual((row["tdLv"], row["atkFou"], row["hpFou"]), (5, 1000, 1000))
        self.assertNotIn("fixture-private", json.dumps([box, warnings]))
        current.pop("npLv")
        box, _ = project_snapshot(user, "CN", catalog, {})
        self.assertEqual(box["servants"][10]["tdLv"], 1)

    def test_toplogin_appends_by_instance_equips_and_redaction(self):
        raw = {"response": [{"nid": "login", "resCode": 0, "usk": "fixture-secret"}],
               "cache": {"replaced": {
                   "userGame": [{"friendCode": "123456789012"}],
                   "userSvt": [{"id": 72, "svtId": 100101, "lv": 70, "limitCount": 3,
                                "treasureDeviceLv1": "2", "skillLv1": "10", "skillLv2": 3,
                                "skillLv3": 2, "adjustAtk": 120, "adjustHp": 80},
                               {"id": 73, "svtId": 9400010, "lv": 27, "limitCount": 4},
                               {"id": 74, "svtId": 9400010, "lv": 10, "limitCount": 4}],
                   "userSvtCollection": [{"svtId": 100101, "friendshipRank": 8, "friendshipExceedCount": 1}],
                   "userSvtAppendPassiveSkill": [{"svtId": 100101, "unlockNums": [100, 101]}],
                   "userSvtAppendPassiveSkillLv": [{"userSvtId": 72, "appendPassiveSkillNums": [101],
                                                    "appendPassiveSkillLvs": [10]}],
                   "userEquip": [{"equipId": 20, "lv": 7}]}}}
        box, notices = project_snapshot(raw, "CN", CATALOG, {})
        self.assertEqual(box["mysticCodes"], {20: 7})
        row = box["servants"][100100]
        self.assertEqual(row["appendLvs"], [1, 10, 0, 0, 0])
        self.assertEqual(row["uncertain"], [])
        self.assertEqual((row["atkFou"], row["hpFou"], row["bond_level"]), (1200, 800, 8))
        self.assertEqual(box["equips"][9400010]["lv"], 10)
        output = json.dumps((box, notices))
        for private in ("fixture-secret", "123456789012", "userSvtId"):
            self.assertNotIn(private, output)
        with self.assertRaises(EditorError):
            project_snapshot(raw, "JP", CATALOG, {})

    def test_cli_dry_run_then_atomic_no_overwrite(self):
        self.write("source.json", {"region": "CN", "servants": {"11": {"lv": 10}}, "secret": "fixture-secret"})
        args = [str(self.directory / "source.json"), "--project", str(self.root)]
        target = self.directory / "box.json"
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            main(args + ["--dry-run"])
            self.assertFalse(target.exists())
            main(args)
            self.assertNotIn("fixture-secret", target.read_text("utf-8"))
            self.assertEqual(load_box(self.root)["servants"][11]["lv"], 10)
            with self.assertRaises(SystemExit):
                main(args)
