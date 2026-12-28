"""CN player binding. All IDs in this file are synthetic and never sent to a device."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from battle_editor import box_accounts as accounts, box_scan
from battle_editor.ai_team.training import list_training, update_training
from battle_editor.bond_optimizer import read_inventory
from battle_editor.box_management import BoxManagement
from battle_editor.farm.box import load_box
from battle_editor.farm.session import FarmSearch
from battle_editor.storage import EditorError
from box_friend import FriendCheck, read_code

A, B = "123456788901", "900123458901"


class BindingTests(TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.one = self.base / "MuMu-0"
        self.two = self.base / "MuMu-1"
        for root in (self.one, self.two):
            (root / "config/Inventory").mkdir(parents=True)
        manifest = {"instances": [{"root": root.name, "layer": "cn"} for root in (self.one, self.two)]}
        (self.base / "enhanced-instances.json").write_text(json.dumps(manifest))
        self.seed(self.one, 100100)
        self.seed(self.two, 100200)

    def seed(self, root, sid):
        file = root / "config/Inventory/player_servants.json"
        file.write_text(json.dumps(dict(schema_version=1, scan_complete=True, kind="servants", count=1,
                                        servants=[dict(id=sid, name="test", level=70)])))
        return file

    def test_format(self):
        self.assertEqual(accounts.normalize_code("１２３，４５６，７８８，９０１"), A)
        for s in (None, "123,45,678,8901", "0"*12, "UID 123456788901", "12345678890I", "12345678890"):
            self.assertIsNone(accounts.normalize_code(s))
        frame = np.zeros((720,1280,3),np.uint8)
        self.assertEqual(read_code(frame, lambda _: A), A)
        self.assertIsNone(read_code(frame, lambda _, it=iter([A,B,A]): next(it)))
        self.assertIsNone(read_code(frame, lambda _, it=iter([None,None,A]): next(it)))

    def test_switch_and_shared_profile(self):
        folder, first = accounts.bind(self.one,A,adopt=True)
        self.assertEqual(first["legacyFiles"],1)
        self.assertNotIn(A, str(folder))
        self.assertNotIn(A, (self.one/accounts.POINTER).read_text())
        self.assertNotIn(A, (folder/"owner.json").read_text())
        self.assertEqual(accounts.data_root(self.two),self.two)
        fields = {"lv": 90, "cap": 90, "skillLvs": [8, 8, 8]}
        scan = box_scan.Observations("skills")
        scan.pair("servants",100100,fields,fields)
        scan.save(self.one, 1)
        update_training(self.one,100100,{"np":3})
        self.assertEqual(load_box(self.one)["servants"][100100]["tdLv"],3)
        old = (self.one/"config/Inventory/player_servants.json").read_bytes()
        other, changed = accounts.bind(self.one,B,adopt=True)
        self.assertNotEqual(folder,other)
        self.assertEqual(changed["legacyFiles"],0)
        self.assertEqual(list_training(self.one),[])
        self.assertEqual(read_inventory(self.one)["servants"][1],{})
        self.assertEqual(box_scan.load(self.one)["servants"],{})
        self.seed(other, 100300)
        self.assertIn(100300,load_box(self.one)["servants"])
        self.assertEqual(accounts.bind(self.two,A,adopt=True)[0],folder)
        shared = load_box(self.two)
        self.assertEqual(shared["servants"][100100]["lv"],90)
        self.assertEqual(shared["servants"][100100]["tdLv"],3)
        self.assertEqual(accounts.bind(self.one,A)[0],folder)
        self.assertEqual(load_box(self.one),shared)
        self.assertEqual((self.one/"config/Inventory/player_servants.json").read_bytes(),old)
        self.assertFalse((self.two/"config/Inventory/box_cn.json").exists())

    def test_stale_editor_and_search(self):
        accounts.bind(self.one,A,adopt=True)
        server = SimpleNamespace(root=self.one,catalog=lambda: {"servants":[{"id":100100}],
                                                           "equips":[],"mysticCodes":[]})
        mgr = BoxManagement(server)
        first = mgr.dispatch("GET","",None)
        search = FarmSearch(self.one,"cn",{"questId":123,"phase":1})
        profile,_ = accounts.bind(self.one,B)
        self.seed(profile,100100)
        second = mgr.dispatch("GET","",None)
        self.assertNotEqual(first["revision"],second["revision"])
        self.assertEqual(search.status()["status"],"cancelled")
        self.assertNotEqual(first["account"]["tag"], second["account"]["tag"])
        with self.assertRaises(EditorError):
            mgr.dispatch("POST","edit",dict(kind="servants", id=100100, fields={"lv":95}, revision=first["revision"]))
        self.assertFalse(mgr.path.exists())
        mgr.dispatch("POST","edit",dict(kind="servants", id=100100, fields={"lv":95}, revision=second["revision"]))
        self.assertEqual(load_box(self.one)["servants"][100100]["lv"],95)
        accounts.bind(self.one,A)
        self.assertEqual(load_box(self.one)["servants"][100100]["lv"],70)

    def test_reject_different_login(self):
        def export(code):
            return {"cache":{"replaced":{"userGame":[{"friendCode":code}]}}}
        home,_=accounts.bind(self.one,A)
        self.assertEqual(accounts.require_capture_owner(self.one,export(int(A))),home)
        for doc in (export(B),{},export(None)):
            with self.assertRaises(EditorError):
                accounts.require_capture_owner(self.one,doc)

    def test_bad_pointer_never_selects_legacy(self):
        accounts.bind(self.one,A)
        pointer=self.one/accounts.POINTER
        pointer.write_text('{"key":"../../MuMu-1"}')
        with self.assertRaises(EditorError):
            accounts.data_root(self.one)
        pointer.unlink()
        with self.assertRaises(EditorError):
            accounts.data_root(self.one)

    def test_ocr_failure_retains_previous_binding(self):
        accounts.bind(self.one,A)
        original=(self.one/accounts.POINTER).read_bytes()
        scanner=SimpleNamespace(_frame=lambda:np.zeros((720,1280,3), np.uint8), _check=lambda:None)
        check=FriendCheck(scanner,self.one,"identify")
        with patch.dict(sys.modules, box_scan_action=SimpleNamespace(_recognize=None)), \
                patch.object(check,'friends',return_value=True), patch.object(check,'own',return_value=True), \
                patch("box_friend.time.sleep"), patch("box_friend.read_code",side_effect=[A,B,A]):
            with self.assertRaises(RuntimeError):
                check.identify()
        self.assertEqual((self.one/accounts.POINTER).read_bytes(),original)

    def test_first_auto_binding_does_not_copy_unverified_inventory(self):
        home,info=accounts.bind(self.one,A)
        self.assertEqual(info["legacyFiles"],0)
        self.assertFalse((home/"config/Inventory/player_servants.json").exists())
        self.assertEqual(accounts.bind(self.one,A,adopt=True)[1]["created"],False)

    def test_standalone_and_registered_profiles_do_not_overlap(self):
        standalone = self.base/"unregistered"
        standalone.mkdir()
        path,_ = accounts.bind(standalone,A)
        self.assertTrue(path.is_relative_to(standalone))
        self.assertNotEqual(path,accounts.bind(self.two,A)[0])

    def test_non_cn_legacy_rejected_without_pointer(self):
        (self.one/"config/Inventory/player_equips.json").write_text('{"region":"JP"}')
        with self.assertRaises(EditorError):
            accounts.bind(self.one,A,adopt=True)
        self.assertEqual(accounts.data_root(self.one),self.one)
