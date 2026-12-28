"""No ADB, game process or real account data needed."""
import base64
import gzip
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from battle_editor import box_accounts, box_scan, data_import as module
from battle_editor.ai_team.training import update_training
from battle_editor.box_management import BoxManagement
from battle_editor.farm.box import load_box
from battle_editor.native_jobs import build_job
from battle_editor.storage import EditorError
from box_tour import Tour

CODE = "123456789012"


def login(code=CODE):
    data = {"userGame":[{"friendCode":code}],
            "userSvt":[{"id":523, "svtId":100100, "lv":90, "skillLv1":10,
                        "skillLv2":8, "skillLv3":10,"treasureDeviceLv1":2,
                        "adjustAtk":100,"adjustHp":100,"limitCount":4},
                       {"id":902,"svtId":9400340,"lv":60,"limitCount":4}],
            "userSvtCollection":[{"svtId":100100, "friendshipRank":9, "friendshipExceedCount":0}],
            "userSvtAppendPassiveSkill":[{"svtId":100100, "unlockNums":[101]}],
            "userSvtAppendPassiveSkillLv":[{"userSvtId":523, "appendPassiveSkillNums":[101],
                                            "appendPassiveSkillLvs":[10]}],
            "userEquip":[{"equipId":210,"lv":7}]}
    return {"response":[{"nid":"login","resCode":0,"usk":"fixture-session-private"}],
            "cache":{"replaced":data}}


def seed(home):
    path = home / "config/Inventory"
    path.mkdir(parents=True,exist_ok=True)
    for kind,sid in [("servants",100100), ("equips",9400340)]:
        (path/("player_"+kind+".json")).write_text(json.dumps({
            "schema_version":1,"source":"scan","kind":kind,"scan_complete":True,
            "count":1,kind:[{"id":sid,"name":"demo"}]}), encoding="utf8")


class DataImportTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.home, _ = box_accounts.bind(self.root,CODE)
        seed(self.home)
        catalog = {"servants":[{"id":100100,"name":"demo"}],
                   "equips":[{"id":9400340,"name":"sample"}],
                   "mysticCodes":[{"id":210,"name":"uniform"}]}
        self.panel = BoxManagement(SimpleNamespace(root=self.root,catalog=lambda:catalog))

    def preview(self,data):
        return self.panel.dispatch("POST","import-preview",json.dumps(data).encode())

    def apply(self,preview):
        return self.panel.dispatch("POST","import-confirm",{"previewId":preview["previewId"]})

    def test_import_preview_and_commit_only_missing(self):
        update_training(self.root,100100,{"np":5})
        preview=self.preview(login())
        self.assertEqual(preview["count"],3)
        self.assertNotIn("tdLv",preview["fields"])
        self.assertFalse((self.home / box_scan.FILE).exists())
        self.assertNotIn(CODE, json.dumps(preview))
        self.assertEqual(self.apply(preview)["written"],3)
        loaded=load_box(self.root)
        self.assertEqual(loaded["servants"][100100]["tdLv"],5)
        self.assertEqual(loaded["servants"][100100]["appendLvs"],[0,10,0,0,0])
        self.assertEqual(loaded["mysticCodes"],{210:7})
        self.assertTrue(loaded["equips"][9400340]["limitBreak"])
        output=(self.home/box_scan.FILE).read_text(encoding="utf8")
        for forbidden in (CODE,"fixture-session-private","userSvtId"):
            self.assertNotIn(forbidden,output)
        with self.assertRaises(EditorError):
            self.apply(preview)
        self.assertEqual(self.preview(login())["count"],0)

    def test_archived_login_still_requires_matching_friend_id(self):
        def archived(data):
            return self.panel.dispatch("POST", "import-preview", gzip.compress(json.dumps(data).encode()))
        self.assertEqual(archived(login())["count"], 3)
        with self.assertRaises(EditorError):
            archived(login("333456789012"))
        self.assertIsNone(self.panel.pending)

    def test_missing_append_table_and_duplicate_equip(self):
        data=login()
        tables=data["cache"]["replaced"]
        del tables["userSvtAppendPassiveSkillLv"]
        tables["userSvt"].append(dict(tables["userSvt"][1],id=903))
        preview=self.preview(data)
        self.assertNotIn("appendLvs",preview["fields"])
        self.assertNotIn("limitBreak",preview["fields"])
        self.assertEqual(preview["skipped"],1)

    def test_account_revision_expiry_and_owner_guards(self):
        with self.assertRaises(EditorError):
            self.preview(login("333456789012"))
        preview=self.preview(login())
        self.panel.pending.expires=0
        with self.assertRaises(EditorError):
            self.apply(preview)
        preview=self.preview(login())
        update_training(self.root,100100,{"np":3})
        with self.assertRaises(EditorError):
            self.apply(preview)
        preview=self.preview(login())
        new,_=box_accounts.bind(self.root,"333456789012")
        with self.assertRaises(EditorError):
            self.apply(preview)
        self.assertFalse((new/box_scan.FILE).exists())
        self.assertFalse((self.home/box_scan.FILE).exists())

    def test_every_import_option_roundtrips(self):
        document=json.loads((ROOT/"assets/options/数据导入.json").read_bytes())["option"][module.OPTION]
        self.assertEqual(document["default"],module.SCOPES["main"][0])
        self.assertEqual(len(document["cases"]),len(module.SCOPES))
        for scope,(label,steps) in module.SCOPES.items():
            job=build_job(SimpleNamespace(root=ROOT,layer="cn"),{"kind":"inventory","options":{"importScope":scope}})
            self.assertEqual(job.action,"scan_cn_box")
            case=next(c for c in document["cases"] if c["name"]==label)
            self.assertEqual(case["pipeline_override"],job.override)
            payload=module.share(ROOT,scope)["text"].rsplit("/",1)[-1]
            row=json.loads(zlib.decompress(base64.urlsafe_b64decode(payload+"==="),-15))["t"][0]
            self.assertEqual((row["tn"],row["ov"][module.OPTION]["c"]),(module.TASK,label))
        for layer,opts in (("jp",{"importScope":"main"}),("cn",{"importScope":"rank"}),
                           ("cn",{"importScope":"main","boxStage":"skills"})):
            with self.assertRaises(ValueError):
                build_job(SimpleNamespace(root=ROOT,layer=layer),{"kind":"inventory","options":opts})

    def test_append_only_and_legacy_checkpoint_isolation(self):
        state=self.home/"config/Inventory/box_run_cn.json"
        state.write_bytes(b'{"status":"interrupted","stage":"rank"}')
        s=SimpleNamespace(_check=lambda:None,_focus=lambda text:None)
        def page():
            v={"appendLvs":[0,10,0,0,0],"lv":90,"cap":90}
            s.obs.pair("servants",100100,v,v)
            s.pages+=1
        s._paged=page
        def enter(tour,stage):
            tour.empty=False
            self.assertEqual(stage,"append")
        with patch.object(Tour,"wait"),patch.object(Tour,"open_stage",enter),patch.object(Tour,"leave"):
            run=Tour(s,self.home,"import_append").run()
        self.assertEqual(run["done"],["append"])
        self.assertEqual(run["status"],"complete")
        self.assertEqual(json.loads(state.read_bytes())["stage"],"rank")
        self.assertEqual(module.summary(self.home)["last"]["steps"][0]["written"],1)
        self.assertNotIn("lv",box_scan.load(self.root)["servants"]["100100"])
        with self.assertRaises(ValueError):
            Tour(s,self.home,"import_resume")

    def test_main_and_resume_never_enter_retry_detail_or_quest(self):
        s=SimpleNamespace(_check=lambda:None,_focus=lambda text:None)
        visited=[]
        def enter(tour,stage):
            tour.empty=False
            visited.append(stage)
            if len(visited)==3:
                raise RuntimeError("interrupted")
        def read():
            fields={"lv":90,"skillLvs":[10]*3,"appendLvs":[0]*5}
            s.obs.pair("servants",100100,fields,fields)
        s._overview=s._paged=read
        with patch.object(Tour,"wait"),patch.object(Tour,"open_stage",enter),patch.object(Tour,"leave"),patch.object(Tour,"save_inventory"):
            with self.assertRaises(RuntimeError):
                Tour(s,self.home,"import_main").run()
            run=Tour(s,self.home,"import_resume").run()
        self.assertEqual(run["done"],list(module.FIRST_PASS))
        self.assertEqual(visited,list(module.FIRST_PASS[:3])+list(module.FIRST_PASS[2:]))
        self.assertTrue({"details","interlude","rank"}.isdisjoint(visited))
