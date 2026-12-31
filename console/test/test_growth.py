"""Offline acceptance tests through the same RPC as the desktop clients."""
import base64
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "console"))
from workshop_service import NativeWorkshop
from battle_editor import growth, growth_data
from battle_editor.box_accounts import bind, current
from battle_editor.storage import EditorError


def user():
    return dict(region="cn", name="private-name", lastImportId="private-id", secret="private-secret",
                servants={"2": {"cur": dict(favorite=True, ascension=1, skills=[1, 1, 1], npLv=2, lv=50,
                                            appendSkills=[0, 0, 0], bondLimit=10)},
                          "309": {"cur": dict(favorite=False)}},
                items={"1": 100000, "6001": 4, "10010001": 80}, itemsLeft={"1": 0},
                craftEssences={"1": dict(status=2, lv=20, limitCount=4), "2": dict(status=1)},
                mysticCodes={"210": 8},
                plans=[{"title": "候补"}, {"title": "主力", "servants": {
                    "2": dict(ascension=2, skills=[2, 1, 1], appendSkills=[1, 0, 0]),
                    "309": dict(ascension=4, skills=[10, 10, 10])}}],
                curSvtPlanNo=1)


def find(rows, value):
    return next(row for row in rows if row["id"] == value)


def packed(doc, files=("chaldea/userdata.json",)):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        for file in files:
            archive.writestr(file, json.dumps(doc))
        archive.writestr("other/file", b"unused")
    return stream.getvalue()


class GrowthTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name).resolve()
        self.app = NativeWorkshop(self.home, "cn")
        self.addCleanup(self.app.close_services)
        self.file = self.home / "config/Farm/CN/growth.json"
        self.box = self.file.with_name("box.json")

    def call(self, action, **args):
        return self.app.handle("growth", dict(action=action, **args))

    def preview(self, source):
        if not isinstance(source, bytes):
            source = json.dumps(source).encode()
        return self.call("preview", bytes=base64.b64encode(source).decode())

    def save(self, state, action, **args):
        return self.call(action, **{k: state[k] for k in ("profile", "plan", "revision")}, **args)

    def test_zip_multi_account_privacy_costs_and_reload(self):
        preview = self.preview(packed({"version": 4, "users": [{"region": "JP"}, user(), user()]}))
        self.assertFalse(self.file.exists())
        self.assertEqual([p["index"] for p in preview["users"]], [1, 2])
        state = self.call("import", previewId=preview["previewId"], user=2)
        self.assertFalse(self.box.exists())
        self.assertEqual(state["plan"], "1")
        self.assertEqual(state["servants"][0]["id"], 100100)
        self.assertFalse(find(state["servants"], 704000)["owned"])
        self.assertEqual(len(state["equips"]), 1)
        self.assertTrue(state["equips"][0]["limitBreak"])
        self.assertEqual(state["mysticCodes"][0]["lv"], 8)
        for item, need, missing in [(1, 500000, 400000), (6001, 5, 1), (7001, 12, 12), (10010001, 120, 40)]:
            row = find(state["items"], item)
            self.assertEqual((row["need"], row["missing"]), (need, missing))
        self.assertTrue(state["routes"])
        self.assertNotIn("private-", json.dumps([preview, state]) + self.file.read_text())
        self.assertEqual(growth.Growth(self.home).handle({"action": "read"})["servants"], state["servants"])
        with self.assertRaises(EditorError):
            self.call("import", previewId=preview["previewId"], user=2)
        empty = self.call("read", profile=state["profile"], plan="0")
        self.assertFalse(any(row["need"] for row in empty["items"]))
        empty = self.save(empty, "renameProfile", name="国服主号")
        self.assertEqual(empty["profiles"][-1]["name"], "国服主号")
        self.assertEqual(self.save(empty, "deleteProfile")["profile"], "box")

    def test_apply_explicit_current_values_backup_and_rollback(self):
        self.box.parent.mkdir(parents=True)
        before = b'{"region":"CN","servants":{"704000":{"lv":73}}}'
        self.box.write_bytes(before)
        args = dict(previewId=self.preview(user())["previewId"], user=0, applyBox=True)
        original = growth.atomic_write

        def failing(path, *a, **kw):
            if path == self.box:
                raise OSError("test")
            original(path, *a, **kw)
        with patch.object(growth, "atomic_write", failing), self.assertRaises(OSError):
            self.call("import", **args)
        self.assertEqual(self.box.read_bytes(), before)
        self.assertFalse(self.file.exists())
        self.call("import", previewId=self.preview(user())["previewId"], user=0, applyBox=True)
        self.assertEqual(next(self.box.parent.glob("box.before-chaldea-*.json")).read_bytes(), before)
        battle = json.loads(self.box.read_bytes())
        self.assertEqual(list(battle["servants"]), ["100100"])
        s = battle["servants"]["100100"]
        self.assertEqual((s["limitCount"], s["skillLvs"], s["appendLvs"]), (1, [1, 1, 0], [0]*5))
        self.assertNotIn("private-", self.box.read_text())

    def test_account_and_preview_guards(self):
        pid = self.preview(user())["previewId"]
        bind(self.home, "123456789012")
        with self.assertRaises(EditorError):
            self.call("import", previewId=pid, user=0)
        p = self.preview(user())
        self.assertFalse(p["canApply"])
        with self.assertRaises(EditorError):
            self.call("import", previewId=p["previewId"], user=0, applyBox=True)
        account = current(self.home)[0]
        self.call("import", previewId=self.preview(user())["previewId"], user=0)
        self.assertTrue((account / "config/Farm/CN/growth.json").exists())
        self.assertFalse((account / "config/Farm/CN/box.json").exists())
        self.assertFalse(self.file.exists())
        bind(self.home, "123456789013")
        self.assertEqual(len(self.call("read")["profiles"]), 1)
        pid = self.preview(user())["previewId"]
        with patch.object(growth.time, "monotonic", return_value=1e20), self.assertRaises(EditorError):
            self.call("import", previewId=pid, user=0)

    def test_legacy_duplicates_and_shared_stock(self):
        u = user()
        u["dupServantMapping"] = {"10000201": 2}
        u["servants"]["10000201"] = u["servants"]["2"]
        u["servants"]["309"]["cur"]["favorite"] = True
        goal = u.pop("plans")[1]["servants"]["2"]
        goal.update(bondLimit=11, costumes={"100130": 1}, fouHp3=10)
        u["svtPlanGroups"] = [{"2": goal, "10000201": goal}]
        state = self.call("import", previewId=self.preview(u)["previewId"], user=0, applyBox=True)
        self.assertEqual(list(json.loads(self.box.read_bytes())["servants"]), ["704000"])
        for item, need in [(6001, 10), (10010001, 120), (1000, 1), (9570300, 20), (6512, 46)]:
            self.assertEqual(find(state["items"], item)["need"], need)
        mat = find(state["items"], 6001)
        self.assertEqual((mat["missing"], len(mat["sources"])), (6, 2))
        state = self.save(state, "stock", id=6001, count=13)
        self.assertEqual(find(state["items"], 6001)["missing"], 0)

    def test_live_qp_coins_and_updates(self):
        inventory = self.home / "config/Inventory"
        inventory.mkdir(parents=True)
        stats = dict(schema=1, region="CN", capturedAt="test", items=None, qp=123456, coins={"100100": 99})
        (inventory / "stat_cn.json").write_text(json.dumps(stats))
        self.box.parent.mkdir(parents=True)
        member = dict(lv=92, limitCount=4, skillLvs=[3, 2, 1], hpFou=1220)
        self.box.write_text(json.dumps({"region": "CN", "servants": {"100100": member}}))
        state = self.call("read")
        self.assertEqual(find(state["items"], 1)["have"], 123456)
        self.assertEqual(find(state["items"], 10010001)["have"], 99)
        cur = find(state["servants"], 100100)["current"]
        self.assertEqual((cur["grail"], cur["fouHp3"], cur["fouHp"]), (1, 20, 11))
        target = dict(cur, skills=[5, 2, 1], grail=6, bondLimit=11)
        state = self.save(state, "saveServant", id=100100, current=cur, target=target)
        self.assertEqual(find(state["items"], 10010001)["need"], 30)
        self.assertEqual(find(state["items"], 7999)["need"], 5)
        member.update(skillLvs=[7, 2, 1])
        self.box.write_text(json.dumps({"region": "CN", "servants": {"100100": member}}))
        with self.assertRaises(EditorError):
            self.save(state, "resetServant", id=100100)
        new = find(self.call("read")["servants"], 100100)
        self.assertEqual(new["current"]["skills"], new["target"]["skills"])
        self.assertEqual(new["current"]["skills"][0], 7)

    def test_plans_limits_revision_and_validation(self):
        old = self.call("read")
        for args in (dict(id=1, count=True), dict(id=1, count=-1), dict(id=0, count=1)):
            with self.assertRaises(EditorError):
                self.save(old, "stock", **args)
        for action in ("deleteProfile", "deletePlan"):
            with self.assertRaises(EditorError):
                self.save(old, action)
        cur = dict(ascension=1, skills=[1]*3, appendSkills=[0]*5)
        for goal in (dict(cur, ascension=0), dict(cur, skills=[11]*3), dict(cur, appendSkills=[1]*3)):
            with self.assertRaises(EditorError):
                self.save(old, "saveServant", id=100100, current=cur, target=goal)
        self.assertFalse(self.file.exists())
        new = self.save(old, "saveServant", id=100100, current=cur, target=dict(cur, skills=[2]*3))
        self.assertFalse(self.box.exists())
        with self.assertRaises(EditorError):
            self.save(old, "stock", id=1, count=10)
        new = self.save(new, "resetServant", id=100100)
        self.assertEqual(find(new["items"], 1)["need"], 0)
        new = self.save(new, "renamePlan", name="主力")
        for i in range(4):
            new = self.save(new, "createPlan", name=f"副队 {i}")
        with self.assertRaises(EditorError):
            self.save(new, "createPlan", name="第六套")
        self.assertEqual(len(self.save(new, "deletePlan")["plans"]), 4)

    def test_invalid_imports_no_write(self):
        for doc in (b'{"region":"CN","region":"JP"}', b"PK-invalid", {"region": "JP"},
                    packed(user(), ["a/userdata.json", "b/userdata.json"]), packed(user(), ["other.json"]),
                    dict(user(), items={"1": -1}), dict(user(), servants={"2": {"cur": {"favorite": True,
                                                                                          "skills": [11]*3}}})):
            with self.assertRaises(EditorError):
                self.preview(doc)
        self.assertFalse(self.file.exists())
        self.app.layer = "jp"
        with self.assertRaises(ValueError):
            self.call("read")

    def test_shared_drops_are_counted_once(self):
        q = dict(phase=1, name="目标", spot="地点", chapter="章节", rate=1, questId=5, ap=15)
        rates = {"1": [dict(q, questId=1, ap=10), q], "2": [dict(q, questId=2, ap=10), q]}
        routes = growth_data._routes({"1": 5, "2": 5}, rates, {"1": "骨", "2": "牙"})
        self.assertEqual([(r["questId"], r["runs"]) for r in routes], [(5, 5)])
