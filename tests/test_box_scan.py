"""Run with project Python. No emulator or account files required."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from modules.box import observations as box
from battle_editor.ai_team.training import list_training, update_training
from battle_editor.bond_optimizer import read_inventory
from battle_editor.farm.box import load_box
from battle_editor.farm.laplace import _player
from battle_editor.native_jobs import build_job
from battle_editor.storage import EditorError
import box_vision as vision
from box_scan_action import _quest_rows, ScanBox


class TestReaders(unittest.TestCase):
    def test_frames(self):
        self.assertEqual(vision.level("等级 90／90"), {"lv": 90, "cap": 90})
        self.assertEqual(vision.level("Lv. 120/120"), {"lv": 120, "cap": 120})
        for bad in ("ATK1234", "60", "21/11", "9090", "120/120/120"):
            self.assertEqual(vision.level(bad), {})
        self.assertEqual(vision.skills("10/10/10", 3), [10]*3)
        self.assertEqual(vision.skills("－/4/-/-/10", 5), [0, 4, 0, 0, 10])
        for bad in ("", "1//5", "1/0/5", "10/11/10", "1/-/1", "10110"):
            self.assertIsNone(vision.skills(bad, 3))

    def test_fou_np_and_bond(self):
        self.assertEqual(vision.np_card(["等级 90/90", "3/5"]), 3)
        self.assertIsNone(vision.np_card(["等级 90/90", "1/5", "2/5"]))
        self.assertIsNone(vision.np_card(["等级 1/25"]))
        self.assertEqual(vision.detail(["ATK 13999", "HP 14000", "宝具威力提升"]), {})
        self.assertEqual(vision.detail(["ATK +1,000/2,000", "HP+500/2000", "宝具等级 3/5", "牵绊等级 11/12"]),
                         {"atkFou": 1000, "hpFou": 500, "tdLv": 3, "bond_level": 11, "bond_limit": 12})
        self.assertEqual(vision.detail(["ATK+400/1000", "ATK+500/1000"]), {})
        self.assertEqual(vision.detail(["宝具等级 3/5", "宝具等级 4/5"]), {})

    def test_ascension_and_ce(self):
        self.assertEqual(box.enrich("servants", 100100, {"cap": 90})["limitCount"], 4)
        self.assertEqual(box.enrich("servants", 100100, {"cap": 120})["limitCount"], 4)
        self.assertNotIn("limitCount", box.enrich("servants", 100100, {"cap": 89}))
        self.assertTrue(box.enrich("equips", 9400340, {"lv": 22, "cap": 100})["limitBreak"])
        self.assertFalse(box.enrich("equips", 9400340, {"cap": 80})["limitBreak"])
        self.assertNotIn("limitBreak", box.enrich("equips", 1, {"cap": 20}))

    def test_rank_records_and_interludes(self):
        title = "强化关卡 阿尔托莉雅·潘德拉贡 2"
        self.assertIsNone(box.quest_row(title, "completed", "rank"))
        rank = box.quest_row(title, "completed", "rank", lambda candidates: 100100)
        self.assertEqual(rank, ("94052299", {"state": "completed", "phase": 3}))
        self.assertEqual(box.quest_row("圣剑觉醒", "completed", "interlude")[0], "91100102")
        self.assertIsNone(box.quest_row("圣剑觉醒", "completed", "rank"))
        self.assertIsNone(box.quest_row("强化关卡 阿尔", "completed", "rank"))
        self.assertIsNone(box.quest_row("圣剑觉醒", "uncertain", "interlude"))
        row = {"row_box": [624, 113, 601, 145], "status": "available", "ocr": [
            {"text": "圣剑觉醒", "box": [781, 130, 86, 26], "score": .98}]}
        self.assertEqual(_quest_rows({"rows": [row]}, "interlude", lambda y: True)["91100102"]["phase"], 3)
        self.assertEqual(_quest_rows({"rows": [row]}, "interlude", lambda y: False)["91100102"]["phase"], 0)

    def test_version_conditions(self):
        progress = {"94052299": {"state": "completed", "phase": 2},
                    "94026514": {"state": "locked", "phase": 0},
                    "91100102": {"state": "available", "phase": 0}}
        unit = {"limitCount": 4, "lv": 90}
        self.assertEqual(box.resolve(100100, unit, progress), {})
        progress["94052299"]["phase"] = 3
        self.assertEqual(box.resolve(100100, unit, progress, now=0), {})
        self.assertEqual(box.resolve(100100, {"limitCount": 0}, progress), {})
        self.assertEqual(box.resolve(100100, unit, progress), {"skillIds": [0, 756450, 0]})
        progress["94026514"] = {"state": "available", "phase": 3}
        progress["91100102"] = {"state": "completed", "phase": 3}
        self.assertEqual(box.resolve(100100, unit, progress), {"skillIds": [0, 756450, 0], "tdId": 100102})

    def test_not_on_list(self):
        scanner = ScanBox()
        scanner.stage = "skills"
        scanner._text = lambda *a: ["宝具强化"]
        with self.assertRaises(RuntimeError):
            scanner._check_page(None)

    def test_sort_label_exact_only_and_no_level_reader_for_bond(self):
        self.assertTrue(vision.shows_level(["等级顺序"]))
        import numpy as np
        frame = np.zeros((720, 1280, 3), np.uint8)
        for labels in ([], ["牵绊等级顺序"], ["宝具等级顺序"], ["等级顺序", "牵绊等级顺序"]):
            self.assertFalse(vision.shows_level(labels))
            with patch.object(vision, "find_faces", return_value=[("400600",97,200)]), \
                 patch.object(vision, "current_skills", return_value=[0,10,0,0,0]), \
                 patch.object(vision, "read_level", side_effect=AssertionError("not a level")):
                rows = vision.skill_cards(frame, None, None, 5, None, read_levels=vision.shows_level(labels))
            self.assertEqual(rows["400600"], {"appendLvs":[0,10,0,0,0]})

    def test_cn_progress_preserves_explicit_evidence(self):
        unit = {"limitCount": 4, "lv": 90}
        self.assertEqual(box.resolve(100100, unit, {}, now=0), {})
        self.assertEqual(box.resolve(100100, unit, {}, assume_open=False), {})
        box.apply_versions(100100, unit, {})
        self.assertEqual(unit["skillIds"], [0,756450,501650])
        self.assertEqual(unit["tdId"], 100102)
        self.assertEqual(set(unit["cnAssumed"]), {"技能2","技能3","宝具"})
        manual = {"lv":90, "limitCount":4, "skillIds":[5450,92550,57550], "tdId":100101}
        box.apply_versions(100100,manual,{})
        self.assertNotIn("cnAssumed",manual)
        self.assertEqual(manual["tdId"],100101)
        self.assertEqual(manual["skillIds"][1],92550)

    def test_future_and_story_gates_stay_closed(self):
        gate = {"name":"强化关卡 示例", "type":"event", "final":3, "open":100}
        row = {"versions":[{"id":5,"slot":0,"priority":2,"condQuestId":44,"condQuestPhase":3}]}
        with patch.object(box, "rules", return_value={"quests":{"44":gate},"servants":{"7":row}}):
            self.assertEqual(box.resolve(7, {}, {}, now=99), {})
            self.assertEqual(box.resolve(7, {}, {}, now=100), {"tdId":5})
            gate.update(type="main", name="主线")
            self.assertEqual(box.resolve(7, {}, {}, now=110), {})


class TestBoxIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.inv = self.root / "config/Inventory"
        self.inv.mkdir(parents=True)
        for kind, sid in (("servants", 100100), ("equips", 9400340)):
            (self.inv / f"player_{kind}.json").write_text(json.dumps(
                dict(schema_version=1, kind=kind, source="scan", count=1, scan_complete=True,
                     **{kind: [{"id": str(sid), "name": "fixture"}]})), encoding="utf8")

    def add(self, stage, kind, sid, **values):
        batch = box.Observations(stage)
        batch.pair(kind, sid, values, values)
        return batch.save(self.root, 1)

    def test_combined_box(self):
        self.add("skills", "servants", 100100, lv=90, cap=90, skillLvs=[10, 10, 10])
        self.add("append", "servants", 100100, appendLvs=[0, 10, 0, 0, 1])
        self.add("details", "servants", 100100, tdLv=4, atkFou=1200, hpFou=1000)
        self.add("mystic", "mysticCodes", 210, lv=10)
        self.add("equips", "equips", 9400340, lv=65, cap=100)
        self.add("rank", "quests", 94026514, state="completed", phase=3)
        self.add("interlude", "quests", 91100102, state="completed", phase=3)
        data = load_box(self.root)
        row = data["servants"][100100]
        self.assertEqual(row["uncertain"], [])
        self.assertEqual(data["mysticCodes"], {210: 10})
        self.assertEqual(data["equips"][9400340], {"id": 9400340, "lv": 65, "limitBreak": True, "uncertain": []})
        self.assertEqual(row["skillIds"], [0, 756450, 501650])
        self.assertEqual(row["cnAssumed"], ["技能2"])
        self.assertEqual(row["tdId"], 100102)
        versions = box.rules()["servants"]["100100"]["versions"]
        def entries(np):
            return [dict(id=v["id"], num=v["slot"] or 1, priority=v["priority"])
                    for v in versions if (v["slot"] == 0) == np]
        player = _player(row, {"skills": entries(False), "noblePhantasms": entries(True)})
        self.assertEqual(player["skill_ids"], [5450, 756450, 501650])
        self.assertEqual(player["np_id"], 100102)
        self.assertEqual(player["append_levels"][1], 10)
        self.assertEqual(read_inventory(self.root)["equips"][1][9400340]["limit_break"], True)
        self.assertEqual(list_training(self.root)[0]["np"], 4)
        self.assertTrue((self.inv / "box_cn.json.bak").is_file())
        self.assertNotIn("skillLvs", (self.inv / "player_servants.json").read_text())

    def test_append_survives_bond_ratio_and_lower_level(self):
        self.add("levels","servants",100100,lv=90,cap=90)
        for lv,cap in [(11,11),(80,80)]:
            report=self.add("append","servants",100100,lv=lv,cap=cap,appendLvs=[0,10,0,0,0])
            row=box.load(self.root)["servants"]["100100"]
            self.assertEqual((row["lv"],row["cap"],row["limitCount"]),(90,90,4))
            self.assertEqual(row["appendLvs"],[0,10,0,0,0])
            self.assertIn(("servants","100100","lv"),report["review"])
        self.assertNotIn("94052299",box.load(self.root)["quests"])
        self.assertEqual(load_box(self.root)["servants"][100100]["tdId"],100102)

    def test_impossible_legacy_cap_is_quarantined_on_read(self):
        self.add("append","servants",400600,appendLvs=[0]*5)
        file=self.root/box.FILE
        doc=json.loads(file.read_bytes())
        row=doc["servants"]["400600"]
        row.update(lv=11,cap=11)
        row["_observed"].update(lv=["append","x"],cap=["append","x"])
        file.write_text(json.dumps(doc))
        before=file.read_bytes()
        clean=box.load(self.root)["servants"]["400600"]
        self.assertNotIn("lv",clean)
        self.assertNotIn("cap",clean)
        self.assertEqual(clean["appendLvs"],[0]*5)
        self.assertEqual(file.read_bytes(),before)

    def test_manual_and_override(self):
        self.add("skills", "servants", 100100, skillLvs=[10, 10, 10])
        self.add("details", "servants", 100100, tdLv=3)
        update_training(self.root, 100100, {"np": 5})
        self.assertEqual(list_training(self.root)[0]["np"], 5)
        self.assertEqual(load_box(self.root)["servants"][100100]["tdLv"], 5)
        stored = json.loads((self.root / "config/BattleEditor/ai-team/training.json").read_bytes())
        self.assertIsNone(stored["entries"][0]["skills"])
        directory = self.root / "config/Farm/CN"
        directory.mkdir(parents=True)
        (directory / "box.json").write_text('{"region":"CN","servants":{"100100":{"lv":92}}}')
        (directory / "overrides.json").write_text('{"servants":{"100100":{"tdLv":2}}}')
        record = load_box(self.root)["servants"][100100]
        self.assertEqual((record["tdLv"], record["lv"], record["skillLvs"]), (2, 92, [10]*3))

    def test_failed_or_ambiguous_scan_preserves_previous(self):
        self.add("details", "servants", 100100, tdLv=3)
        file = self.root / box.FILE
        original = file.read_bytes()
        for a, b in ((1, 4), (0, 0), (True, 1), (6, 6), (1, 1)):
            batch = box.Observations("details")
            batch.pair("servants", 100100, {"tdLv": a}, {"tdLv": b})
            with self.assertRaises(ValueError):
                batch.save(self.root, 2)
        batch = box.Observations("skills")
        for level in (4, 5):
            batch.pair("servants", 100100, {"tdLv": level}, {"tdLv": level})
        with self.assertRaises(ValueError):
            batch.save(self.root, 2)
        with patch("core.storage.os.replace", side_effect=OSError("busy")):
            with self.assertRaises(OSError):
                self.add("details", "servants", 100100, tdLv=4)
        self.assertEqual(file.read_bytes(), original)
        self.assertEqual(box.load(self.root.parent / "unrelated")["servants"], {})

    def test_invalid_document(self):
        (self.root / box.FILE).write_text('{"schema":1,"region":"JP"}')
        with self.assertRaises(EditorError):
            box.load(self.root)

    def test_inventory_plan(self):
        runner = SimpleNamespace(root=self.root, layer="cn")
        for stage in ("levels", "skills", "append", "np", "mystic", "details", "equips", "rank", "interlude"):
            job = build_job(runner, dict(kind="inventory", options={"boxStage": stage}))
            self.assertEqual(job.action, "scan_cn_box")
            self.assertEqual(job.override[job.entry]["attach"]["stage"], stage)
        for opts in ({"boxStage": "arbitrary"}, {"boxStage": "rank", "bondOnly": True},
                     {"boxStage": "rank", "detailLimit": 10}, {"boxStage": "details", "pageLimit": -2}):
            with self.assertRaises(ValueError):
                build_job(runner, dict(kind="inventory", options=opts))


if __name__ == "__main__":
    unittest.main()
