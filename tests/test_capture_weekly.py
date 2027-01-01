"""Account-bound snapshot / native job integration. All login rows and controls are synthetic."""
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "agent"), str(ROOT / "tests"), str(ROOT / "tools")]
from test_stat_import import CATALOG, CODE, fixture
from test_farm_route import DAY, GOALS, WEEK, MemoryTasker, left
from test_farm_flow import sample_box
from battle_editor import box_scan, weekly_progress as progress
from battle_editor.box_accounts import bind
from battle_editor.box_management import BoxManagement
from battle_editor.bond_optimizer import BondPlanner
from battle_editor.farm import automation as auto, planner, repair
from battle_editor.farm.box import load_box
from battle_editor.local_runner import NativeRunner
from battle_editor.storage import EditorError
from mission_solver.live import read_rows
from project_mcp import Backend


class Clock(datetime):
    value = datetime(2026, 12, 29, 3, 10, tzinfo=timezone.utc)

    @classmethod
    def now(cls, tz=None):
        return cls.value.astimezone(tz)


def login():
    doc = fixture()
    doc["cache"]["serverTime"] = int(Clock.value.timestamp()) - 10
    tables = doc["cache"]["replaced"]
    tables["userEventMission"] = [dict(missionId="2003431", missionProgressType="4", missionTargetId="100493"),
                                  dict(missionId=2003432, missionProgressType=3, missionTargetId=100493)]
    tables["userEventMissionFix"] = [dict(missionId="2003432", num="8")]
    tables["userEventMissionConditionDetail"] = [
        dict(conditionDetailId=2002529, missionTargetId=100493, progressNum="25"),
        dict(conditionDetailId="2002530", missionTargetId="100493", progressNum=20)]
    return doc


class CaptureWeeklyTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(progress, "datetime", Clock))
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.home, info = bind(self.root, CODE)
        self.tag = info["tag"]
        self.panel = BoxManagement(SimpleNamespace(root=self.root, catalog=lambda: CATALOG))

    def install(self, doc, *, fill=False):
        preview = self.panel.dispatch("POST", "import-preview" if fill else "snapshot-preview",
                                      json.dumps(doc).encode())
        self.panel.dispatch("POST", "import-confirm", {"previewId": preview["previewId"]})
        return preview

    def test_projection_and_manual_precedence(self):
        preview = self.install(login())
        expected = left(0, 7, 0, 15, 0, 10)
        self.assertEqual(preview["weekly"]["remaining"], expected)
        self.assertEqual(preview["weekly"]["weekId"], 100493)
        plan = self.panel.dispatch("POST", "weekly", {"date": DAY, "remaining": {"2003432": 2}})
        self.assertEqual(plan["progress"]["manualIds"], ["2003432"])
        self.assertEqual(len(plan["progress"]["ids"]), 5)
        self.assertEqual([g["remaining"] for g in plan["goals"]], [0, 2, 0, 15, 0, 10])
        self.assertEqual(progress.resolve(self.home, WEEK[1])[0], expected)
        self.assertNotIn("userEventMission", (self.home/"config/Inventory/stat_cn.json").read_text("utf8"))
        self.assertEqual(self.panel.dispatch("POST", "weekly", {"date": "2026-12-25"})["progress"]["source"], "stale")
        bind(self.root, "323456789012")
        self.assertEqual(self.panel.dispatch("POST", "weekly", {"date": DAY})["progress"]["source"], "none")

    def test_missing_duplicate_wrong_week_and_conflict(self):
        doc = login()
        tables = doc["cache"]["replaced"]
        rows = tables["userEventMissionConditionDetail"]
        rows[0]["missionTargetId"] = 100492
        rows.append(dict(conditionDetailId=2002528, missionTargetId=100493, progressNum=4))
        rows.append(dict(rows[1]))
        tables["userEventMission"][0]["missionProgressType"] = 5
        self.assertEqual(self.install(doc)["weekly"]["remaining"], {"2003431": 0})
        for bad in (-1, True, None, "not-a-number"):
            self.assertEqual(progress.project_week({"userEventMissionFix": [dict(missionId=2003431, num=bad)]},
                                                   Clock.value.isoformat())["remaining"], {})
        tables["userEventMissionFix"][0]["userId"] = 99
        with self.assertRaises(EditorError):
            self.install(doc)

    def test_supplement_only_adds_missing_and_stale_never_revives(self):
        doc = login()
        doc["cache"]["replaced"].pop("userEventMissionFix")
        self.install(doc)
        self.assertNotIn("2003432", progress.resolve(self.home, WEEK[1])[0])
        fill = login()
        fill["cache"]["replaced"]["userEventMissionConditionDetail"][0]["progressNum"] = 32
        self.assertEqual(self.install(fill, fill=True)["weekly"]["remaining"], {"2003432": 7})
        self.assertEqual(progress.resolve(self.home, WEEK[1])[0], left(0, 7, 0, 15, 0, 10))
        progress.record(self.root, self.tag, spent=True)
        self.assertEqual(progress.resolve(self.home, WEEK[1], for_battle=True)[0],
                         {"2003431": 0, "2003433": 0, "2003435": 0})
        with patch.object(Clock, "value", Clock.value + timedelta(seconds=1)):
            after = left(0, 2, 0, 8, 0, 1)
            progress.record(self.root, self.tag, week_id=100493, remaining=after)
            values, source = progress.resolve(self.home, WEEK[1])
            self.assertEqual(values, after)
            self.assertIn("2003432", source["liveIds"])
            self.assertNotIn("2003432", progress.resolve(self.home, WEEK[1], for_battle=True)[0])

    def test_previous_day_and_future_clock(self):
        doc = login()
        doc["cache"]["serverTime"] -= 86400
        self.install(doc)
        self.assertEqual(len(progress.resolve(self.home, WEEK[1])[0]), 6)
        self.assertEqual(len(progress.resolve(self.home, WEEK[1], for_battle=True)[0]), 3)
        with patch.object(Clock, "value", Clock.value - timedelta(days=2)):
            self.assertFalse(progress.resolve(self.home, WEEK[1])[0])

    def test_missing_collection_and_partial_ocr(self):
        doc = login()
        tables = doc["cache"]["replaced"]
        tables.pop("userSvtCollection")
        tables.pop("userEquip")
        self.install(doc)
        box = load_box(self.root)
        gaps = repair.requests(self.root, box, {})
        self.assertEqual(set(gaps["details"]), {"100100", "800100"})
        self.assertIn("mystic", gaps)
        self.assertNotIn("100100", gaps["skills"])
        first = box_scan.Observations("details")
        for sid in (100100, 800100):
            data = {"bond_level": 10, "bond_limit": 10, "lv": 1}
            first.pair("servants", sid, data, data)
        batch = box_scan.Observations("farm_ocr")
        repair.collect(batch, first, "details", {"100100": gaps["details"]["100100"]})
        self.assertEqual(set(batch.rows), {("servants", "100100")})
        batch.save(self.home, 1)
        box = load_box(self.root)
        self.assertEqual(box["servants"][100100]["lv"], 90)
        self.assertEqual(box["servants"][100100]["bond_level"], 10)
        self.assertNotIn("100100", repair.requests(self.root, box, {})["details"])

    def test_live_max_persists_until_later_login_proves_new_capacity(self):
        doc = login()
        self.install(doc)
        progress.record(self.root, self.tag, caps=[100100])
        self.assertEqual(progress.live_caps(self.root), {100100})
        self.install(doc)
        self.assertEqual(progress.live_caps(self.root), {100100})
        with patch.object(Clock, "value", Clock.value + timedelta(minutes=1)):
            doc = login()
            self.install(doc)
            self.assertEqual(progress.live_caps(self.root), {100100})
            doc["cache"]["replaced"]["userSvtCollection"][0]["friendshipRank"] = 11
            doc["cache"]["replaced"]["userSvtCollection"][0]["friendshipExceedCount"] = 2
            self.install(doc)
            self.assertEqual(progress.live_caps(self.root), set())

    def test_ignore_unrequested_neighbour(self):
        words = [dict(text=s, box=[10, y, 200, 20], score=.97) for s,y in (
            (GOALS[2]["description"], 160), ("7/40", 182), (GOALS[3]["description"], 310), ("20/40", 325))]
        self.assertEqual(read_rows(GOALS, words, required={"2003434"}), {"2003434": 20})

    def test_cumulative_clears_prefer_accessible_stages_without_crediting_weekly_kills(self):
        doc = login()
        tables = doc["cache"]["replaced"]
        tables["userQuest"] = [dict(questId=93000003, clearNum=91),
                               dict(questId=93000004, clearNum=0, challengeNum=50)]
        self.install(doc)
        values = left(0, 2, 0, 0, 0, 0)
        plan = progress.account_plan(self.root, {"date": DAY, "remaining": values})
        self.assertEqual(plan["goals"][1]["remaining"], 2)
        self.assertEqual(plan["candidateCount"], 1)
        self.assertTrue(plan["route"][0]["cleared"])
        self.assertEqual(plan["route"][0]["questId"], 93000003)
        values = left(5, 0, 0, 0, 0, 0)
        plan = progress.account_plan(self.root, {"date": DAY, "remaining": values})
        self.assertGreater(plan["candidateCount"], 1)


class DirectRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = planner.build_catalog(ROOT)

    def setUp(self):
        self.enterContext(patch.object(progress, "datetime", Clock))
        self.enterContext(patch.object(auto, "cn_day", return_value=DAY))
        self.enterContext(patch.object(auto, "weekly_entry", return_value=WEEK))
        self.enterContext(patch.object(planner, "build_catalog", return_value=self.catalog))
        self.enterContext(patch.object(planner, "BondPlanner", side_effect=lambda r, c: BondPlanner(ROOT, c)))
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        shutil.copytree(ROOT / "assets/options", self.root / "options")
        self.home, binding = bind(self.root, CODE)
        self.tag = binding["tag"]
        self.runner = NativeRunner(self.root, "fake-adb", "no-controller")
        self.addCleanup(self.runner.close)
        self.api = Backend(self.root, self.runner)
        self.panel = BoxManagement(SimpleNamespace(root=self.root, catalog=lambda: self.catalog))

    def install(self, values, drop_field=False):
        doc = login()
        tables = doc["cache"]["replaced"]
        for key in ("userEventMission", "userEventMissionConditionDetail"):
            del tables[key]
        tables["userEventMissionFix"] = [dict(missionId=g["id"], num=g["count"]-values[g["id"]])
                                          for g in GOALS if g["id"] in values]
        roster = sample_box()
        tables["userSvt"] = [dict(id=i, svtId=u["svtId"], lv=u["lv"], limitCount=4, treasureDeviceLv1=1,
                                  skillLv1=10, skillLv2=10, skillLv3=10, adjustAtk=100, adjustHp=100)
                             for i,u in enumerate(roster["servants"], 1)]
        if drop_field:
            del tables["userSvt"][0]["skillLv3"]
        tables["userSvt"].append(dict(id=500, svtId=9400340, lv=20, limitCount=4))
        tables["userSvtCollection"] = [dict(svtId=u["svtId"], friendshipRank=10 if i==2 else 6,
                                             friendshipExceedCount=0) for i,u in enumerate(roster["servants"])]
        tables["userSvtAppendPassiveSkillLv"] = []
        tables["userSvtAppendPassiveSkill"] = []
        tables["userEquip"] = [{"equipId": 210, "lv": 10}]
        preview = self.panel.dispatch("POST", "snapshot-preview", json.dumps(doc).encode())
        self.panel.dispatch("POST", "import-confirm", {"previewId": preview["previewId"]})

    def simulate(self, readings, results):
        device = MemoryTasker(self.runner, self.tag, readings, results)
        self.enterContext(patch.object(auto, "_session", return_value=nullcontext(device)))
        preview = self.api.call("preview_job", dict(kind="weekly", options=dict(count=3, maxAP=30)))
        self.assertTrue(preview["canStart"], preview)
        self.assertEqual(preview["validation"]["boxOCR"], {})
        self.api.call("start_job", {"planId": preview["planId"]})
        self.runner.thread.join(60)
        status = self.runner.status()
        self.assertEqual(status["status"], "completed", status)
        return device, status

    def test_snapshot_only_needs_post_battle_ocr_and_excludes_max(self):
        self.install(left(0, 0, 0, 0, 0, 1))
        plan = self.api.call("farm_weekly", dict(date=DAY))
        self.assertEqual(len(plan["progress"]["ids"]), 6)
        device, status = self.simulate([{"2003436":0}], [{}])
        self.assertEqual(device.mission_requests, [["2003436"]])
        self.assertNotIn(100100, device.lineups[0])
        self.assertEqual(status["progress"]["completed"], 1)

    def test_partial_only_reads_missing_tasks(self):
        values = left(0, 0, 0, 0, 0, 0)
        del values["2003432"]
        self.install(values)
        device, status = self.simulate([{"2003432":0}], [])
        self.assertEqual(device.mission_requests, [["2003432"]])
        self.assertFalse(device.lineups)
        self.assertEqual(status["progress"]["completed"], 0)

    def test_complete_skips_weekly_view_and_sorts(self):
        self.install(left(0, 0, 0, 0, 0, 0))
        device, _ = self.simulate([], [])
        self.assertEqual(device.entries, [auto.CHECK])

    def test_rotation_uses_capture_and_scans_only_missing_fields_with_standalone_box(self):
        path = self.home / "config/Farm/CN/box.json"
        path.parent.mkdir(parents=True)
        path.write_bytes(b'{"region":"CN","servants":{"2300500":{"skillLvs":[1,1,1]}}}')
        options = dict(questId=93000002, count=1, maxAP=10, offline=True)
        with patch.object(planner, "Laplace"):
            for partial, expected in [(False, {}), (True, {"skills": 1})]:
                self.install(left(0, 0, 0, 0, 0, 0), drop_field=partial)
                for extra in ({}, {"autoStrategy": "speed"}, {"autoStrategy": "bond"}):
                    preview = self.api.call("preview_job", dict(kind="farm_rotate", options={**options, **extra}))
                    self.assertTrue(preview["canStart"], preview)
                    self.assertEqual(preview["validation"]["boxOCR"], expected)
                    if extra:
                        self.assertEqual(preview["validation"]["boxSource"], "capture")

    def test_auto_farm_uses_confirmed_login_even_with_a_conflicting_file(self):
        path = self.home / "config/Farm/CN/box.json"
        path.parent.mkdir(parents=True)
        path.write_bytes(b'{"region":"CN","servants":[]}')
        self.install(left(0, 0, 0, 0, 0, 0))
        device = MemoryTasker(self.runner, self.tag, [], [
            dict(stopReason="bond_max", bondSlots=[6], bondColumns=[5]), {}])
        self.enterContext(patch.object(auto, "_session", return_value=nullcontext(device)))
        self.enterContext(patch.object(planner, "Laplace", side_effect=AssertionError("native started Laplace")))
        args = dict(kind="farm_rotate", options=dict(autoStrategy="native", questId=93000002, count=2, maxAP=8))
        preview = self.api.call("preview_job", args)
        self.assertTrue(preview["canStart"], preview)
        self.assertEqual(preview["validation"]["boxSource"], "capture")
        self.assertEqual(preview["validation"]["boxOCR"], {})
        self.assertEqual(preview["policy"]["apRequired"], 8)
        self.api.call("start_job", {"planId": preview["planId"]})
        self.runner.thread.join(60)
        status = self.runner.status()
        self.assertEqual(status["status"], "completed", status)
        self.assertEqual(status["autoStrategy"], "native")
        self.assertEqual(status["progress"]["completed"], 2)
        self.assertFalse(device.mission_requests)
        a, b = device.lineups
        self.assertNotIn(100100, a + b)
        self.assertNotIn(a[-1], b)
        self.assertEqual(a[:3], b[:3])

    def test_ocr_gap_scope_is_visible_before_start(self):
        self.install(left(0, 0, 0, 0, 0, 3), drop_field=True)
        preview = self.api.call("preview_job", dict(kind="weekly", options=dict(count=1, maxAP=10)))
        self.assertEqual(preview["validation"]["boxOCR"], {"skills": 1})
        self.assertIn("inventory", [r["code"] for r in preview["risks"]])
        row = load_box(self.root)["servants"][2300500]
        self.assertEqual(row["skillLvs"], [10, 10, 0])
        self.assertIn("skillLvs", row["uncertain"])
        batch = box_scan.Observations("farm_ocr")
        batch.pair("servants", 2300500, {"skillLvs": [6, 7, 8]}, {"skillLvs": [6, 7, 8]})
        batch.save(self.home, 1)
        self.assertEqual(load_box(self.root)["servants"][2300500]["skillLvs"], [10, 10, 8])
        with self.assertRaisesRegex(ValueError, "预览"):
            self.api.call("start_job", {"planId": preview["planId"]})

    def test_scanned_skill_is_used_before_launch_then_only_remaining_goal_is_read(self):
        from battle_editor.box_management import _revision
        self.install(left(0, 0, 0, 0, 0, 3), drop_field=True)
        owner = self

        class RepairTasker(MemoryTasker):
            def post_task(self, entry, overrides):
                cmd = overrides[-1].get(auto.CHECK, {}).get("attach", {})
                if cmd.get("step") != "box":
                    return super().post_task(entry, overrides)
                owner.assertEqual(cmd["tag"], owner.tag)
                batch = box_scan.Observations("farm_ocr")
                batch.pair("servants", 2300500, {"skillLvs": [9, 9, 10]}, {"skillLvs": [9, 9, 10]})
                batch.save(owner.home, 1)
                result = dict(nonce=cmd["nonce"], written=1, revision=_revision(owner.root))
                (Path(self.runner.temp.name)/"route.json").write_text(json.dumps(result), "utf8")
                return SimpleNamespace(wait=lambda: SimpleNamespace(succeeded=True))

        device = RepairTasker(self.runner, self.tag, [{"2003436":0}], [{}])
        self.enterContext(patch.object(auto, "_session", return_value=nullcontext(device)))
        args = dict(kind="weekly", options=dict(count=1, maxAP=10))
        preview = self.api.call("preview_job", args)
        self.api.call("start_job", {"planId": preview["planId"]})
        self.runner.thread.join(60)
        status = self.runner.status()
        self.assertEqual(status["status"], "completed", status)
        self.assertEqual(status["progress"]["boxGaps"], {})
        self.assertEqual(status["progress"]["snapshotIds"], list(left(0, 0, 0, 0, 0, 0))[:5])
        self.assertEqual(device.mission_requests, [["2003436"]])
        self.assertEqual(self.api.call("preview_job", args)["validation"]["boxOCR"], {})
