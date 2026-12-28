"""Box tour and authenticated panel logic, independent of a device or account."""
from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from battle_editor.box_management import BoxManagement
from battle_editor.box_scan import Observations, load
from battle_editor.farm.box import load_box
from battle_editor.storage import EditorError
from box_tour import Tour, ORDER, missing
from box_vision import fou


class LiveBoxTests(unittest.TestCase):
    def test_each_inventory_pass_has_a_fresh_filter_budget(self):
        from box_scan_action import ScanBox
        scroll = "个人库存-从者筛小幅下滑找从者"
        counts = {scroll: 30, "unrelated": 7}
        def reset(node):
            counts[node] = 0
            return True
        scanner = ScanBox()
        scanner.context = SimpleNamespace(get_hit_count=counts.get, clear_hit_count=reset)
        scanner.image_roots = []
        scanner._in_inventory_overview = lambda: True
        scanner._load_rarity_anchor = lambda: None
        def read():
            self.assertEqual(counts[scroll], 0)
            counts[scroll] += 14
            return {"count": 12}
        scanner._build_servant_inventory = read
        for scanner.stage in ("levels", "np_list", "atkFou", "hpFou", "details"):
            scanner._overview()
        self.assertEqual(counts["unrelated"], 7)

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.inventory = self.root / "config/Inventory"
        self.inventory.mkdir(parents=True)
        for k, i in (("servants", 100100), ("equips", 9400340)):
            (self.inventory / ("player_" + k + ".json")).write_text(json.dumps({
                "kind": k, "schema_version": 1, "scan_complete": True, "source": "scan",
                "count": 1, k: [{"id": str(i), "name": "example"}]}))
        self.server = SimpleNamespace(root=self.root, catalog=lambda: {
            "servants": [{"id": 100100, "name": "Artoria"}], "equips": [{"id": 9400340}],
            "mysticCodes": [{"id": 210, "name": "uniform"}]})
        self.panel = BoxManagement(self.server)

    def test_fou(self):
        self.assertEqual(fou("1,720/2,000"), 1720)
        self.assertEqual(fou("0/2.000"), 0)
        self.assertIsNone(fou("1,700"))
        self.assertIsNone(fou("1,995/2,000"))
        self.assertIsNone(fou("2,010/2,000"))

    def test_override_conflict_undo_and_known_zero(self):
        def edit(report, kind, id, **fields):
            return self.panel.dispatch("POST", "edit", dict(kind=kind, id=id, fields=fields, revision=report["revision"]))
        report = self.panel.dispatch("GET", "", None)
        self.assertEqual(report["coverage"]["servants"]["lv"], 0)
        updated = edit(report, "servants", 100100, lv=90, atkFou=0, skillLvs=[10]*3)
        self.assertEqual(updated["coverage"]["servants"]["atkFou"], 1)
        self.assertEqual(updated["servants"][0]["values"]["lv"], 90)
        with self.assertRaises(EditorError):
            edit(report, "servants", 100100, lv=50)
        with self.assertRaises(EditorError):
            edit(updated, "servants", 100100, skillLvs=[11,1,1])
        with self.assertRaises(EditorError):
            edit(updated, "equips", 9400340, unknown=5)
        with self.assertRaises(EditorError):
            edit(updated, "servants", 999999, lv=5)
        updated = edit(updated, "mysticCodes", 210, lv=4)
        updated = edit(updated, "mysticCodes", 210, lv=9)
        self.assertEqual(load_box(self.root)["mysticCodes"], {210: 9})
        updated = edit(updated, "equips", 9400340, limitBreak=False)
        self.assertFalse(updated["equips"][0]["values"]["limitBreak"])
        updated = edit(updated, "servants", 100100, lv=None)
        self.assertIn("lv", updated["servants"][0]["missing"])
        self.assertTrue(self.panel.path.with_suffix(".json.bak").exists())
        self.assertFalse((self.inventory/"box_cn.json").exists())

    def test_quest_input_without_device(self):
        self.assertEqual(self.panel.dispatch("GET", "current", None), {"status":"idle"})
        for op, body in [("quest", {"questId":"../x", "phase":1}),
                         ("search", {"questId":1, "phase":1, "options":{"execute":True}}),
                         ("save", {"searchId":"bad"}), ("edit", {})]:
            with self.assertRaises(EditorError):
                self.panel.dispatch("POST", op, body)

    def test_repair_targets(self):
        self.assertEqual(missing(self.root, "details"), {"100100"})
        obs = Observations("details")
        fields = dict(lv=90, cap=90, atkFou=0, hpFou=500, tdLv=1)
        obs.pair("servants", 100100, fields, fields)
        obs.save(self.root, 1)
        self.assertEqual(missing(self.root, "details"), set())
        self.assertEqual(missing(self.root, "append"), {"100100"})

    def test_resume_and_retry(self):
        visited = []
        s = SimpleNamespace(_check=lambda:None, _focus=lambda text:None)
        def read():
            kind, sid = ("equips", 9400340) if s.stage == "equips" else ("servants",100100)
            results = {"levels":dict(lv=90, cap=90),"np_list":dict(tdLv=5),"hpFou":dict(hpFou=1000),
                       "atkFou":dict(atkFou=1000),"equips":dict(lv=20, cap=100),"append":dict(appendLvs=[0]*5),
                       "skills":dict(skillLvs=[10,10,10])}
            if s.stage == "mystic":
                kind, sid = "mysticCodes", 210
            vals = results.get(s.stage, {"lv":10})
            if s.stage == "skills" and visited.count("skills") == 1:
                vals = {"skillLvs":None}
            s.obs.pair(kind,sid,vals,vals)
        s._overview = s._paged = read
        def enter(tour,stage):
            visited.append(stage)
            tour.empty = stage in ("rank","interlude")
            if len(visited)==2:
                raise RuntimeError("interrupted")
        with patch.object(Tour,"open_stage",enter), patch.object(Tour,"leave"), patch.object(Tour,"save_inventory"), patch.object(Tour,"wait"):
            with self.assertRaises(RuntimeError):
                Tour(s,self.root,"full").run()
            self.assertEqual(load(self.root)["servants"]["100100"]["lv"], 90)
            report = Tour(s,self.root,"resume").run()
            self.assertEqual(report["status"], "complete")
            self.assertEqual(visited.count("levels"), 1)
            self.assertEqual(visited.count("skills"), 2)
            self.assertTrue(set(ORDER).issubset(visited))
            self.assertNotIn("details", visited)
            self.assertTrue({"rank", "interlude"}.isdisjoint(visited))
            self.assertNotIn("94026514",load(self.root)["quests"])
            self.assertEqual(load_box(self.root)["servants"][100100]["uncertain"], [])
