"""Synthetic snapshots only. Exercise both the editor boundary and persisted farm view."""
import gzip
import http.client
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "agent"), str(ROOT / "tools")]
from battle_editor import box_accounts, box_scan
from battle_editor.ai_team.training import update_training
from battle_editor.bond_optimizer import read_inventory
from battle_editor.box_management import BoxManagement
from battle_editor.farm import planner, repair
from battle_editor.farm.box import load_box, normalize_box
from battle_editor.farm.login import master_cost, project_login
from battle_editor.inventory_storage import save_capture_inventory
from battle_editor.stat_import import account_cost
from battle_editor.server import create_server
from battle_editor.storage import EditorError
import check_stat_exporter


CODE = "123456789012"
CATALOG = {"servants": [{"id": 100100, "name": "A", "aliases": [100101]}, {"id": 800100, "name": "B"}],
           "equips": [{"id": 9400340, "name": "CE"}], "mysticCodes": [{"id": 210, "name": "M"}]}


def fixture():
    return {"response": [{"nid": "login", "resCode": "00", "success": {"usk": "secret-key"}}],
            "cache": {"serverTime": "1786100000", "replaced": {
                "userGame": [{"friendCode": CODE, "userId": "900876543", "qp": "12345678", "name": "secret-name"}],
                "userSvt": [{"id": "99887766", "svtId": "100101", "lv": "90", "limitCount": "4",
                             "userId": 900876543, "treasureDeviceLv1": "2", "adjustAtk": 120, "adjustHp": "80",
                             "skillLv1": "10", "skillLv2": 9, "skillLv3": 10},
                            {"id": 2, "svtId": 9400340, "lv": 55, "limitCount": 4},
                            {"id": 3, "svtId": 800100, "lv": 80}, {"id": 4, "svtId": 999999}],
                "userSvtCollection": [{"svtId": 100101, "friendshipRank": "10", "friendshipExceedCount": 1,
                                       "friendship": "1350000"},
                                      {"svtId": 800100, "friendshipRank": 5, "friendshipExceedCount": 0}],
                "userSvtStorage": [{"id": 7, "svtId": 100100, "lv": 50}],
                "userSvtAppendPassiveSkill": [{"svtId": 100101, "unlockNums": [100, "101"]}],
                "userSvtAppendPassiveSkillLv": [{"userSvtId": 99887766, "appendPassiveSkillNums": [101],
                                                 "appendPassiveSkillLvs": ["9"]}],
                "userEquip": [{"equipId": "210", "lv": "8"}],
                "userItem": [{"itemId": 1000, "num": "4"}], "userSvtCoin": [{"svtId": 100101, "num": 30}],
                "userQuest": [{"questId": 4000824, "clearNum": 123, "challengeNum": 999},
                              {"questId": 1000008, "clearNum": 1}, {"questId": 4000825, "challengeNum": 4}]
            }}}


class StatImportTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.home, _ = box_accounts.bind(self.root, CODE)
        self.directory = self.home / "config/Inventory"
        self.panel = BoxManagement(SimpleNamespace(root=self.root, catalog=lambda: CATALOG))

    def preview(self, doc=None):
        data = json.dumps(doc or fixture()).encode()
        return self.panel.dispatch("POST", "snapshot-preview", gzip.compress(data))

    def commit(self, preview):
        return self.panel.dispatch("POST", "import-confirm", {"previewId": preview["previewId"]})

    def test_master_cost_prefers_direct_value_and_uses_only_known_level_tiers(self):
        self.assertEqual(master_cost({"lv": 180, "costMax": "113"}), 113)
        for level, expected in ((1, 56), (2, 56), (3, 57), (88, 99), (89, 100), (91, 100), (92, 101),
                                (107, 106), (110, 106), (111, 107), (127, 111), (139, 111), (140, 112),
                                (160, 114), (189, 116), (190, 117), (199, 117), (200, 118)):
            self.assertEqual(master_cost({"lv": str(level), "costMax": 0}), expected, level)
        for bad in ({}, None, {"lv": 201}, {"lv": 0}, {"lv": True}, {"costMax": True}, {"costMax": "301"},
                    {"lv": 1.0}, {"costMax": "x"}, {"actMax": 130}):
            self.assertIsNone(master_cost(bad), bad)

    def test_cost_is_bound_to_the_confirmed_account_without_changing_party_digest(self):
        doc = fixture()
        player = doc["cache"]["replaced"]["userGame"][0]
        player["lv"] = "180"
        preview = self.preview(doc)
        self.assertEqual(preview["costMax"], 116)
        self.assertIsNone(account_cost(self.root))
        self.commit(preview)
        self.assertEqual(account_cost(self.root), 116)
        details = json.loads((self.directory / "stat_cn.json").read_bytes())
        self.assertNotIn("lv", details)
        self.assertNotIn("userGame", details)
        original = planner._account(self.root)
        self.assertNotIn("costMax", original)
        player.update(costMax=117)
        self.commit(self.preview(doc))
        self.assertEqual(account_cost(self.root), 117)
        self.assertEqual(planner._account(self.root), original)
        box_accounts.bind(self.root, "223456789012")
        self.assertIsNone(account_cost(self.root))
        box_accounts.bind(self.root, CODE)
        self.assertEqual(account_cost(self.root), 117)

    def test_old_or_missing_master_fields_do_not_mix_cost_across_sources(self):
        doc = fixture()
        doc["cache"]["replaced"]["userGame"][0].update(costMax=112)
        raw = normalize_box(project_login(doc, CATALOG, []))
        self.assertEqual(raw["costMax"], 112)
        path = self.home / "config/Farm/CN/box.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(raw))
        self.assertEqual(account_cost(self.root), 112)
        self.assertNotIn("costMax", load_box(self.root))
        self.commit(self.preview())
        self.assertIsNone(account_cost(self.root))
        self.commit(self.preview(doc))
        self.assertEqual(account_cost(self.root), 112)
        from battle_editor.capture_inventory import project_capture
        save_capture_inventory(self.root, project_capture(fixture(), CATALOG))
        self.assertEqual(account_cost(self.root), 112)
        self.commit(self.preview())
        self.assertIsNone(account_cost(self.root))

    def test_empty_box_aliases_shared_views_and_no_credentials(self):
        preview = self.preview()
        self.assertEqual(preview["roster"]["servants"], {"added": 2, "removed": 0, "total": 2})
        self.assertEqual(preview["skipped"], 1)
        self.assertFalse(list(self.directory.iterdir()))
        pending = repr(self.panel.pending)
        receipt = self.commit(preview)
        self.assertFalse(receipt["backupCreated"])
        self.assertEqual(receipt["written"], 4)
        box = load_box(self.root)
        row = box["servants"][100100]
        self.assertEqual((row["lv"], row["tdLv"], row["limitCount"], row["skillLvs"]), (90, 2, 4, [10, 9, 10]))
        self.assertEqual((row["atkFou"], row["hpFou"], row["appendLvs"]), (1200, 800, [1, 9, 0, 0, 0]))
        self.assertEqual((row["bond_level"], row["bond_limit"], row["bondValue"]), (10, 11, 1350000))
        self.assertEqual(box["servants"][800100]["bond_limit"], 5)
        self.assertEqual(box["mysticCodes"], {210: 8})
        self.assertTrue(box["equips"][9400340]["limitBreak"])
        self.assertEqual(box_scan.load(self.root)["quests"]["1000008"]["state"], "completed")
        self.assertNotIn("4000824", box_scan.load(self.root)["quests"])
        details = self.panel.dispatch("GET", "snapshot", None)["details"]
        self.assertEqual(details["clears"], {"4000824": 123, "1000008": 1})
        self.assertEqual(details["storage"], [{"id": 100100, "lv": 50}])
        self.assertEqual((details["qp"], details["coins"], details["items"]), (12345678, {"100101": 30}, {"1000": 4}))
        self.assertEqual(self.panel.dispatch("GET", "", None)["coverage"]["servants"]["tdLv"], 1)
        stored = "".join(p.read_text(encoding="utf8") for p in self.directory.glob("*.json"))
        for text in ("99887766", CODE, "900876543", "secret-key", "secret-name", "userId", "userSvtId", "usk"):
            self.assertNotIn(text, pending + stored + json.dumps([receipt, preview, details]))
        with self.assertRaises(EditorError):
            self.commit(preview)

    def test_duplicate_instances_have_independent_appends_and_one_bond(self):
        doc = fixture()
        tables = doc["cache"]["replaced"]
        tables["userSvt"].append(dict(tables["userSvt"][0], id=6, lv=20, treasureDeviceLv1=1))
        tables["userSvt"].append(dict(tables["userSvt"][1], id=7, lv=5, limitCount=0))
        self.commit(self.preview(doc))
        inventory = read_inventory(self.root)["servants"][1]
        self.assertEqual((inventory[100100]["copies"], inventory[100100]["bond_level"]), (2, 10))
        self.assertNotIn(100100, load_box(self.root)["servants"])
        cards = self.panel.dispatch("GET", "snapshot", None)["details"]["copies"][0]["cards"]
        self.assertEqual([(r["lv"], r["appendLvs"][1]) for r in cards], [(90, 9), (20, 1)])
        self.assertEqual(load_box(self.root)["equips"][9400340]["lv"], 55)

    def test_missing_tables_are_unknown_and_no_stale_observations(self):
        self.commit(self.preview())
        doc = fixture()
        tables = doc["cache"]["replaced"]
        del tables["userSvtAppendPassiveSkillLv"], tables["userItem"], tables["userQuest"]
        tables["userSvt"] = tables["userSvt"][:1]
        preview = self.preview(doc)
        self.assertEqual(preview["roster"]["servants"]["removed"], 1)
        self.assertEqual(preview["roster"]["equips"]["removed"], 1)
        self.assertTrue(self.commit(preview)["backupCreated"])
        self.assertEqual(len(list((self.directory / "capture_backups").glob("*/*.json"))), 4)
        box = load_box(self.root)
        self.assertIn("appendLvs", box["servants"][100100]["uncertain"])
        self.assertNotIn(800100, box["servants"])
        self.assertIsNone(self.panel.dispatch("GET", "snapshot", None)["details"]["items"])
        self.assertIn("1000008", box_scan.load(self.root)["quests"])

    def test_overrides_and_training_survive_replacement(self):
        override = self.home / "config/Farm/CN/overrides.json"
        override.parent.mkdir(parents=True)
        override.write_bytes(b'{"region":"CN","servants":{"100100":{"lv":100}}}')
        update_training(self.root, 100100, {"np": 5})
        self.commit(self.preview())
        row = load_box(self.root)["servants"][100100]
        self.assertEqual((row["lv"], row["tdLv"]), (100, 5))
        override.write_bytes(b'{"region":"CN","servants":{"123":{"lv":100}}}')
        with self.assertRaises(EditorError):
            self.preview()

    def test_reject_ambiguous_owners_failed_login_bad_appends_and_wrong_region(self):
        for change in (
            lambda t: t["userGame"].append(t["userGame"][0]),
            lambda t: t["userGame"][0].update(friendCode="123456789"),
            lambda t: t["userGame"][0].update(friendCode="223456789012"),
            lambda t: t["userItem"][0].update(userId=5),
            lambda t: t["userSvtAppendPassiveSkillLv"][0].update(appendPassiveSkillLvs=[]),
            lambda t: t["userSvtAppendPassiveSkillLv"].append(t["userSvtAppendPassiveSkillLv"][0]),
            lambda t: t.update(userSvt=[]),
        ):
            doc = fixture()
            change(doc["cache"]["replaced"])
            with self.assertRaises(EditorError):
                self.preview(doc)
            self.assertIsNone(self.panel.pending)
        doc = fixture()
        doc["response"][0]["fail"] = {"message": "private"}
        with self.assertRaises(EditorError):
            self.preview(doc)
        self.assertFalse(list(self.directory.iterdir()))

    def test_reject_old_or_stale_and_switched_account(self):
        self.commit(self.preview())
        doc = fixture()
        doc["cache"]["serverTime"] = 1786099999
        with self.assertRaisesRegex(EditorError, "早于"):
            self.preview(doc)
        preview = self.preview()
        update_training(self.root, 100100, {"np": 3})
        with self.assertRaises(EditorError):
            self.commit(preview)
        preview = self.preview()
        self.panel.pending.expires = 0
        with self.assertRaises(EditorError):
            self.commit(preview)
        preview = self.preview()
        box_accounts.bind(self.root, "223456789012")
        with self.assertRaises(EditorError):
            self.commit(preview)
        self.assertIsNone(self.panel.dispatch("GET", "snapshot", None)["details"])

    def test_duplicate_json_keys_and_missing_timestamp(self):
        data = json.dumps(fixture()).replace('"qp":', '"qp": 1, "qp":')
        with self.assertRaises(EditorError):
            self.panel.dispatch("POST", "snapshot-preview", data.encode())
        doc = fixture()
        del doc["cache"]["serverTime"]
        with self.assertRaisesRegex(EditorError, "服务器时间"):
            self.preview(doc)
        self.assertFalse(list(self.directory.iterdir()))

    def test_confirmed_capture_takes_priority_without_overwriting_standalone_box(self):
        roster = self.home / "config/Farm/CN/box.json"
        roster.parent.mkdir(parents=True)
        original = json.dumps({"region": "CN", "servants": {"100100": {"lv": 45}, "123": {}},
                               "equips": {"456": {}}, "mysticCodes": {"1": 10}}).encode()
        roster.write_bytes(original)
        preview = self.preview()
        self.assertIn("box.json", " ".join(preview["notes"]))
        self.assertEqual(load_box(self.root)["servants"][100100]["lv"], 45)
        self.assertFalse(list(self.directory.iterdir()))
        self.commit(preview)
        self.assertEqual(roster.read_bytes(), original)
        box = planner._account(self.root)
        self.assertEqual(set(box["servants"]), {100100, 800100})
        self.assertEqual(box["servants"][100100]["lv"], 90)
        self.assertEqual(set(box["equips"]), {9400340})
        self.assertEqual(box["mysticCodes"], {210: 8})
        self.assertEqual(load_box(self.home)["servants"], box["servants"])
        self.assertEqual(self.panel.dispatch("GET", "", None)["coverage"]["servants"]["lv"], 2)
        meta = {"region": "CN", "boxDigest": planner.fingerprint({k: v for k, v in box.items() if k != "warnings"})}
        self.assertEqual(planner.unique_login_card(self.root, meta, "servants", 100100), box["servants"][100100])

    def test_standalone_box_cannot_hide_capture_gaps_or_add_held_cards(self):
        doc = fixture()
        del doc["cache"]["replaced"]["userEquip"]
        del doc["cache"]["replaced"]["userSvt"][0]["adjustHp"]
        self.commit(self.preview(doc))
        roster = self.home / "config/Farm/CN/box.json"
        roster.parent.mkdir(parents=True)
        roster.write_bytes(b'{"region":"CN","servants":{"100100":{"hpFou":999},"123":{}},"mysticCodes":{"210":10}}')
        box = load_box(self.root)
        self.assertEqual(box["mysticCodes"], {})
        self.assertNotIn(123, box["servants"])
        self.assertEqual(repair.requests(self.root, box, {}), {
            "hpFou": {"100100": ["hpFou"]}, "mystic": {"*": ["lv"]}})
        scan = box_scan.Observations("farm_ocr")
        fields = {"lv": 99, "hpFou": 500}
        scan.pair("servants", 100100, fields, fields)
        scan.save(self.root, 1)
        hero = load_box(self.root)["servants"][100100]
        self.assertEqual((hero["lv"], hero["hpFou"]), (90, 500))

    def test_fill_only_keeps_standalone_roster_and_its_known_fields(self):
        roster = self.home / "config/Farm/CN/box.json"
        roster.parent.mkdir(parents=True)
        roster.write_bytes(b'{"region":"CN","servants":{"100100":{"lv":45}}}')
        preview = self.panel.dispatch("POST", "import-preview", json.dumps(fixture()).encode())
        self.commit(preview)
        box = load_box(self.root)
        self.assertEqual(set(box["servants"]), {100100})
        self.assertEqual(box["servants"][100100]["lv"], 45)
        self.assertEqual(box["servants"][100100]["tdLv"], 2)
        self.assertEqual(repair.requests(self.root, box, {}), {})

    def test_only_duplicate_servants_are_visible_but_not_autoselected(self):
        doc = fixture()
        cards = doc["cache"]["replaced"]["userSvt"]
        cards[2] = dict(cards[0], id=5, lv=20)
        self.commit(self.preview(doc))
        self.assertEqual(self.panel.dispatch("GET", "", None)["servants"], [])
        self.assertEqual(len(self.panel.dispatch("GET", "snapshot", None)["details"]["copies"]), 1)
        with self.assertRaises(EditorError):
            load_box(self.root)

    def test_last_file_failure_restores_all_files(self):
        self.commit(self.preview())
        before = {p.name: p.read_bytes() for p in self.directory.glob("*.json")}
        doc = fixture()
        doc["cache"]["replaced"]["userSvt"][0]["lv"] = 100
        preview = self.preview(doc)
        replace = os.replace

        def fail(source, dest):
            if dest.name == "stat_cn.json":
                raise PermissionError("fixture")
            replace(source, dest)

        with patch("battle_editor.inventory_storage.os.replace", side_effect=fail), self.assertRaises(EditorError):
            self.commit(preview)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.directory.glob("*.json")})

    def test_failed_second_preview_invalidates_the_first_without_writing(self):
        first = self.panel.dispatch("POST", "snapshot-preview", json.dumps(fixture()).encode())
        with self.assertRaises(EditorError):
            self.panel.dispatch("POST", "snapshot-preview", b'{"cache":')
        with self.assertRaises(EditorError) as invalid:
            self.commit(first)
        self.assertEqual(invalid.exception.code, "box_preview_missing")
        self.assertFalse(list(self.directory.iterdir()))

    def test_editor_http_snapshot_and_confirmation(self):
        web = self.root / "assets/web/battle-editor"
        web.mkdir(parents=True)
        (web / "index.html").write_text("fixture")
        server = create_server(self.root, 0)
        server.catalog = lambda: CATALOG
        worker = threading.Thread(target=server.serve_forever)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join, 5)
        self.addCleanup(server.stop)

        def request(path, data=None, token=True):
            conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
            try:
                headers = {"Content-Type": "application/json"}
                if token:
                    headers["X-Editor-Token"] = server.token
                conn.request("GET" if data is None else "POST", "/api/box/"+path,
                             None if data is None else json.dumps(data), headers)
                response = conn.getresponse()
                return response.status, json.loads(response.read())
            finally:
                conn.close()

        self.assertNotEqual(request("snapshot-preview", fixture(), False)[0], 200)
        status, preview = request("snapshot-preview", fixture() | {"unused": "x" * (5*1024*1024)})
        self.assertEqual(status, 200, preview)
        self.assertFalse(list(self.directory.iterdir()))
        self.assertEqual(request("import-confirm", {"previewId": preview["previewId"]})[0], 200)
        self.assertEqual(request("import-confirm", {"previewId": preview["previewId"]})[0], 409)
        self.assertEqual(request("snapshot")[1]["details"]["items"], {"1000": 4})
        self.assertEqual(request("")[1]["coverage"]["servants"]["lv"], 2)

    def test_upstream_contract_uses_static_declarations(self):
        source = "raise AssertionError()\n_CARD = 'id svtId'\n_FIELDS = {'userSvt':_CARD, 'unused':run()}"
        missing = check_stat_exporter.compare(source)
        self.assertIn("skillLv1", missing["userSvt"])
        self.assertNotIn("id", missing["userSvt"])
        self.assertIn("qp", missing["userGame"])
        with self.assertRaises(ValueError):
            check_stat_exporter.compare("_FIELDS = {'userSvt':run()}")
