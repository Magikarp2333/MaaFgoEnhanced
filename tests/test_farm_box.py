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
from battle_editor import box_accounts, box_scan, data_import
from battle_editor.farm.box import load_box, normalize_box
from battle_editor.storage import EditorError
from import_farm_box import main, project_snapshot


CATALOG = {"servants": [{"id": 100100, "collectionNo": 2, "aliases": [100101]},
                        {"id": 200100, "collectionNo": 11}],
           "equips": [{"id": 9400010, "collectionNo": 1}]}


class CapturedFarmTests(unittest.TestCase):
    """The bound JSON is authoritative even if a later OCR pass finds more rows."""
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.home, _ = box_accounts.bind(self.root, "123456789012")
        self.tables = {
            "userGame": [{"friendCode": "123456789012"}],
            "userSvt": [{"id": 7, "svtId": 100101, "lv": 90, "limitCount": 4,
                         "treasureDeviceLv1": 2, "skillLv1": 10, "skillLv2": 9, "skillLv3": 10},
                        {"id": 8, "svtId": 9400010, "lv": 12, "limitCount": 0}],
            "userSvtCollection": [{"svtId": 100101, "friendshipRank": 9, "friendshipExceedCount": 0,
                                   "friendship": 900000}],
            "userEquip": [{"equipId": 210, "lv": 6}],
        }

    def install(self):
        raw = {"response": [{"nid": "login", "resCode": 0}],
               "cache": {"serverTime": 1786101234, "replaced": self.tables}}
        catalog = {**CATALOG, "mysticCodes": [{"id": 210}]}
        revision = lambda root: "test"
        preview = data_import.preview_login(self.root, json.dumps(raw).encode(), catalog, revision, snapshot=True)
        preview.commit(self.root, preview.key, revision)

    def observe(self, stage, kind, sid, **values):
        batch = box_scan.Observations(stage)
        batch.pair(kind, sid, values, values)
        return batch.save(self.root, 1)

    def test_login_fields_win_and_missing_fields_are_filled(self):
        self.install()
        self.observe("skills", "servants", 100100, lv=101, skillLvs=[8, 8, 8], appendLvs=[1, 0, 0, 0, 0])
        self.observe("details", "servants", 100100, tdLv=5, atkFou=500, hpFou=700)
        self.observe("equips", "equips", 9400010, lv=35, limitBreak=True)
        self.observe("mystic", "mysticCodes", 210, lv=10)
        box = load_box(self.root)
        hero = box["servants"][100100]
        self.assertEqual((hero["lv"], hero["tdLv"], hero["skillLvs"]), (90, 2, [10, 9, 10]))
        self.assertEqual((hero["atkFou"], hero["hpFou"], hero["appendLvs"]), (500, 700, [1, 0, 0, 0, 0]))
        self.assertEqual(hero["uncertain"], [])
        self.assertEqual(box["equips"][9400010]["lv"], 12)
        self.assertIs(box["equips"][9400010]["limitBreak"], False)
        self.assertEqual(box["mysticCodes"], {210: 6})
        origins = box_scan.load(self.root)["servants"]["100100"]["_observed"]
        self.assertEqual((origins["skillLvs"][0], origins["hpFou"][0]), ("login", "details"))

    def test_bond_max_survives_reimport_until_explicitly_unlocked(self):
        self.install()
        self.assertEqual(load_box(self.root)["servants"][100100]["bondValue"], 900000)
        self.observe("details", "servants", 100100, bond_level=10, bond_limit=10)
        self.observe("details", "servants", 100100, bond_level=8, bond_limit=10)
        for _ in range(2):
            hero = load_box(self.root)["servants"][100100]
            self.assertEqual((hero["bond_level"], hero["bond_limit"]), (10, 10))
            self.assertNotIn("bondValue", hero)
            self.install()
        self.tables["userSvtCollection"][0].update(friendshipRank=10, friendshipExceedCount=1, friendship=1200000)
        self.install()
        hero = load_box(self.root)["servants"][100100]
        self.assertEqual((hero["bond_level"], hero["bond_limit"], hero["bondValue"]), (10, 11, 1200000))

    def test_legacy_scan_cannot_add_storage_or_promote_a_duplicate(self):
        self.tables["userSvt"].extend([{"id": 9, "svtId": 200100, "lv": 50},
                                       {"id": 10, "svtId": 200100, "lv": 90}])
        self.tables["userSvtStorage"] = [{"id": 11, "svtId": 300100, "lv": 90}]
        self.install()
        scanned = {"schema_version": 1, "kind": "servants", "count": 2, "scan_complete": True,
                   "source": "scan", "servants": [{"id": 200100}, {"id": 300100}]}
        path = self.home / "config/Inventory/player_servants.json"
        path.write_text(json.dumps(scanned), "utf8")
        roster = load_box(self.root)["servants"]
        self.assertEqual(set(roster), {100100})
        self.assertEqual((roster[100100]["lv"], roster[100100]["bondValue"]), (90, 900000))

    def test_weekly_supplement_does_not_replace_roster(self):
        self.install()
        before = load_box(self.root)
        batch = box_scan.Observations("login")
        self.assertEqual(batch.save(self.root, 0, weekly={"weekId": 5})["written"], 0)
        self.assertEqual(load_box(self.root), before)
        self.assertEqual(box_scan.load(self.root)["weekly"], {"weekId": 5})
        with self.assertRaises(ValueError):
            box_scan.Observations("details").save(self.root, 0, weekly={"weekId": 6})

    def test_legacy_json_cap_is_not_reopened_by_stale_ocr(self):
        self.tables["userSvtCollection"][0]["friendshipRank"] = 10
        self.install()
        summary = self.home / "config/Inventory/stat_cn.json"
        details = json.loads(summary.read_bytes())
        details.pop("roster")
        summary.write_text(json.dumps(details), "utf8")
        scan = self.home / box_scan.FILE
        doc = json.loads(scan.read_bytes())
        row = doc["servants"]["100100"]
        row.update(bond_level=9)
        row.pop("bondValue")
        row["_observed"].update(bond_level=["details", "test"], bond_limit=["details", "test"])
        scan.write_text(json.dumps(doc), "utf8")
        hero = load_box(self.root)["servants"][100100]
        self.assertEqual((hero["bond_level"], hero["bond_limit"], hero["bondValue"]), (10, 10, 900000))
        self.assertEqual(json.loads(scan.read_bytes()), doc)

    def test_duplicate_equips_cannot_borrow_another_copys_level(self):
        self.tables["userSvt"].append({"id": 12, "svtId": 9400010, "limitCount": 0})
        self.install()
        self.observe("equips", "equips", 9400010, lv=100, limitBreak=True)
        ce = load_box(self.root)["equips"][9400010]
        self.assertEqual(ce["uncertain"], ["lv"])
        self.assertIs(ce["limitBreak"], False)

    def test_grand_snapshot_joins_exact_copy_and_forgets_replaced_presets(self):
        self.tables["userGame"][0]["userId"] = "93218542"
        self.tables["userSvt"].append({"id": 9, "svtId": 9400010, "lv": 100, "limitCount": 4})
        self.tables["userSvtGrand"] = [
            {"grandGraphId": 10002, "svtId": 0, "userSvtId": 0},
            {"grandGraphId": "10001", "svtId": 100101, "userSvtId": "7", "userId": 93218542,
             "equipTarget1": {"userSvtId": 8, "svtId": 9400010, "lv": 1},
             "equipTarget2": {"userSvtId": 85555777, "svtId": 9400020, "lv": 80, "limitCount": "4"},
             "equipTarget3": {"svtId": 9400030, "lv": 35},
             "script": {"equipTarget2SkillChange": "1", "token": "private-secret"}}]
        self.tables["userClassBoardSquare"] = [
            {"classBoardBaseId": "1", "classBoardSquareIds": [12, "11", 12], "classBoardUnlockSquareIds": [14]}]
        self.tables["userClassStatistics"] = [{"classId": "1", "type": 4, "typeVal": "120", "userId": 93218542},
                                              {"classId": "4", "type": "2", "value": "86", "userId": 93218542}]
        self.install()
        box = load_box(self.root)
        self.assertTrue(box["equips"][9400010]["limitBreak"])
        grand = box["servants"][100100]["grand"]
        self.assertEqual(grand, {"grandGraphId": 10001, "grandBondEquipSkillChange": True,
                                 "equip1": {"id": 9400010, "lv": 12, "limitBreak": False, "uncertain": []},
                                 "equip2": {"id": 9400020, "lv": 80, "limitBreak": True, "uncertain": []},
                                 "equip3": {"id": 9400030, "lv": 35, "limitBreak": False, "uncertain": ["limitBreak"]}})
        self.assertEqual(box["classBoards"], {"1": {"enhancedSquares": [11, 12], "unlockedSquares": [14]}})
        self.assertEqual(box["classStatistics"], [{"classId": 1, "type": 4, "typeVal": 120},
                                                  {"classId": 4, "type": 2, "typeVal": 86}])
        stored = (self.home / "config/Inventory/stat_cn.json").read_text()
        for secret in ("userId", "userSvtId", "script", "93218542", "85555777", "private-secret"):
            self.assertNotIn(secret, stored + json.dumps(box))
        for table in ("userSvtGrand", "userClassBoardSquare", "userClassStatistics"):
            self.tables.pop(table)
        self.tables["followerClassStatistics"] = [{"classId": 1, "type": 4, "typeVal": 10000}]
        self.install()
        replaced = load_box(self.root)
        self.assertNotIn("grand", replaced["servants"][100100])
        self.assertNotIn("classBoards", replaced)
        self.assertNotIn("classStatistics", replaced)

    def test_grand_login_omits_unmatched_instances_and_unknown_switch(self):
        row = {"grandGraphId": 10001, "svtId": 100101, "userSvtId": 7,
               "equipTarget1": None, "equipTarget2": {"svtId": 0}, "equipTarget3": {}}
        self.tables["userSvtGrand"] = [row]
        raw = {"response": [{"nid": "login", "resCode": 0}], "cache": {"replaced": self.tables}}
        box, _ = project_snapshot(raw, "CN", CATALOG, {})
        self.assertEqual(box["servants"][100100]["grand"], {"grandGraphId": 10001})
        row["script"] = {"equipTarget2SkillChange": 0}
        box, _ = project_snapshot(raw, "CN", CATALOG, {})
        self.assertIs(box["servants"][100100]["grand"]["grandBondEquipSkillChange"], False)
        row["userSvtId"] = 8
        box, notes = project_snapshot(raw, "CN", CATALOG, {})
        self.assertNotIn("grand", box["servants"][100100])
        self.assertTrue(any("冠位登记" in note for note in notes))
        row["userSvtId"] = 7
        self.tables["userSvt"].append({"id": 9, "svtId": 100101, "lv": 5})
        self.tables["userSvt"].append({"id": 10, "svtId": 200100, "lv": 5})
        box, _ = project_snapshot(raw, "CN", CATALOG, {})
        self.assertEqual(set(box["servants"]), {200100})
        self.assertNotIn("grand", box["servants"][200100])

    def test_grand_login_refuses_mixed_or_ambiguous_records(self):
        self.tables["userGame"][0]["userId"] = 123
        row = {"grandGraphId": 10001, "svtId": 100101, "userSvtId": 7}
        for patch in ({"userSvtGrand": [dict(row, userId=321)]}, {"userSvtGrand": [row, row]},
                      {"userSvtGrand": [row, dict(row, grandGraphId=10002)]},
                      {"userSvtGrand": [dict(row, equipTarget1={"svtId": 9400010, "userId": 321})]},
                      {"userSvtGrand": [dict(row, equipTarget1={"svtId": 9400010, "userSvtId": 7})]},
                      {"userClassBoardSquare": [{"classBoardBaseId": 1, "userId": 321}]},
                      {"userClassStatistics": [{"classId": 1, "type": 3, "typeVal": 10, "userId": 321}]}):
            with self.subTest(patch=patch):
                source = {"response": [{"nid": "login", "resCode": 0}], "cache": {"replaced": self.tables | patch}}
                with self.assertRaises(EditorError):
                    project_snapshot(source, "CN", CATALOG, {})
                self.tables.update(patch)
                with self.assertRaises(EditorError):
                    self.install()
                for key in patch:
                    self.tables.pop(key)

    def test_missing_bond_can_be_supplemented_without_replacing_held_roster(self):
        original = self.tables.pop("userSvtCollection")
        self.tables["userSvtCollection"] = []
        self.install()
        self.tables["userSvtCollection"] = original
        raw = {"response": [{"nid": "login", "resCode": 0}],
               "cache": {"serverTime": 1786101235, "replaced": self.tables}}
        catalog = {**CATALOG, "mysticCodes": [{"id": 210}]}
        revision = lambda root: "test"
        preview = data_import.preview_login(self.root, json.dumps(raw).encode(), catalog, revision)
        preview.commit(self.root, preview.key, revision)
        hero = load_box(self.root)["servants"][100100]
        self.assertEqual((hero["bond_level"], hero["bond_limit"], hero["bondValue"]), (9, 10, 900000))

    def test_manual_new_bond_invalidates_old_distances(self):
        folder = self.home / "config/Farm/CN"
        folder.mkdir(parents=True, exist_ok=True)
        (folder/"box.json").write_text(json.dumps({"region": "CN", "servants": {"100100": {
            "bond_level": 9, "bond_limit": 10, "bondValue": 900000, "remaining": 4000}}}), "utf8")
        (folder/"overrides.json").write_text('{"servants":{"100100":{"bond_level":10}}}', "utf8")
        hero = load_box(self.root)["servants"][100100]
        self.assertEqual((hero["bond_level"], hero["bond_limit"]), (10, 10))
        self.assertNotIn("remaining", hero)
        self.assertNotIn("bondValue", hero)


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

    def test_grand_overrides_and_support_are_independent(self):
        self.write("box.json", {"region": "CN", "servants": {"1": {"grand": {"grandGraphId": 10001,
                   "equip1": {"id": 10, "lv": 80}}}}, "classBoards": {"1": {"enhancedSquares": [1]}}})
        preset = {"grandGraphId": "10001", "equip2": {"id": 20}, "grandBondEquipSkillChange": False,
                  "userSvtId": "private"}
        self.write("overrides.json", {"servants": {"1": {"grand": preset}},
                                      "supports": [{"svtId": 1, "grand": {"grandGraphId": 10001}}],
                                      "classBoards": {"2": {"unlockedSquares": [9], "account": "private"}},
                                      "classStatistics": [{"classId": 1, "type": 1, "typeVal": 0, "userId": "private"}]})
        box = load_box(self.root)
        self.assertEqual(box["supports"][0]["grand"], {"grandGraphId": 10001})
        self.assertNotIn("equip1", box["servants"][1]["grand"])
        self.assertEqual(box["servants"][1]["grand"]["equip2"]["uncertain"], ["limitBreak", "lv"])
        self.assertEqual(box["classBoards"], {"2": {"enhancedSquares": [], "unlockedSquares": [9]}})
        self.assertNotIn("private", json.dumps(box))
        normalized = normalize_box(box)
        self.assertEqual(normalize_box(json.loads(json.dumps(normalized))), normalized)
        self.write("overrides.json", {"servants": {"1": {"grand": None}}})
        self.assertNotIn("grand", load_box(self.root)["servants"][1])

    def test_grand_rejects_invalid_or_duplicate_registration_and_bad_statistics(self):
        valid = {"grandGraphId": 10001}
        for grand in (True, {}, {"grandGraphId": 1}, dict(valid, grandBondEquipSkillChange=1),
                      dict(valid, equip2={"id": 20, "limitBreak": 1}), dict(valid, equip3={"id": 20, "lv": 101})):
            with self.subTest(grand=grand), self.assertRaises(EditorError):
                normalize_box({"servants": {"1": {"grand": grand}}})
        stat = {"classId": 1, "type": 1, "typeVal": 70}
        for extra in ({"servants": {"1": {"grand": valid}, "2": {"grand": valid}}},
                      {"classBoards": {"1": {"enhancedSquares": [True]}}},
                      {"classBoards": {"1": {}, "01": {}}}, {"classStatistics": [stat, stat]},
                      {"classStatistics": [dict(stat, typeVal=-1)]}):
            with self.subTest(extra=extra), self.assertRaises(EditorError):
                normalize_box({"servants": {"1": {}}} | extra)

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
