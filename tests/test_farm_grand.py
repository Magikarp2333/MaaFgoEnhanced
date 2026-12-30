"""Grand presets are scoped to one quest. All test accounts and AI rows are synthetic."""
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from agent.battle_editor.farm import laplace, planner
from agent.battle_editor.farm.box import normalize_box
from agent.battle_editor.farm.grand import GrandQuest
from agent.battle_editor.storage import EditorError
from agent.modules.farm.search import _initial
from agent.modules.farm.team import bind_member, verify_identity


def ce(eid):
    return dict(id=eid, lv=80, limitBreak=True)


def member(sid, graph=None):
    row = dict(svtId=sid, lv=100, tdLv=2, skillLvs=[10]*3, appendLvs=[0]*5, atkFou=1000,
               hpFou=1000, limitCount=4)
    if graph:
        row["grand"] = dict(grandGraphId=graph, equip1=ce(10), equip2=ce(sid + 100), equip3=ce(30),
                            grandBondEquipSkillChange=False)
    return row


class Public:
    def __init__(self):
        self.details = [dict(baseClassId=i, grandClassId=10000+i, adjustAtk=1000, adjustHp=1000)
                        for i in (8, 9)]
        self.graphs = [dict(id=slot, details=self.details, condSvtLv=100, condSkillLv=10)
                       for slot in (10008, 10009)]
        self.reward = dict(collectionNo=1, skills=[dict(functions=[dict(funcType="servantFriendshipUp")])])
        charge = dict(funcType="gainNp", funcTargetType="self", svals=[dict(Value=0, CondParamRangeType=2,
                      CondParamRangeTargetId=[8, 9], CondParamRangeMaxValue=1000, CondParamRangeMaxCount=100)])
        self.boards = [dict(id=8, classes=[dict(classId=8), dict(classId=9)], squares=[dict(id=1), dict(id=2)]),
                       dict(id=10008, classes=[dict(classId=10008), dict(classId=10009)],
                            squares=[dict(id=6, targetSkill=dict(functions=[charge]))])]

    def get(self, kind, identity=None):
        if kind == "servant":
            return dict(classId=8 if identity == 1 else 9, bondEquip=identity+100)
        return {"equip": self.reward, "class_board": self.boards, "grand_graph": self.graphs}[kind]


class GrandTests(unittest.TestCase):
    def setUp(self):
        self.public = Public()
        self.quest = dict(extraDetail=dict(isUseGrandBoard=1))
        self.box = normalize_box(dict(servants=[member(1, 10008), member(2, 10009), member(3)],
            equips=[ce(10), ce(30), ce(40)], supports=[member(1, 10008)], mysticCodes={"20": 10},
            classBoards={"8": dict(enhancedSquares=[1], unlockedSquares=[2]), "10008": dict(enhancedSquares=[6])},
            classStatistics=[dict(classId=i, type=2, typeVal=40) for i in (8, 9)]))
        self.grand = GrandQuest(self.public, self.box, self.quest)

    def variants(self, **opts):
        return list(self.grand.variations({"exclude": [], **opts}))

    def test_two_ex_grands_and_friend_are_independent(self):
        original = deepcopy(self.box)
        variants = self.variants(grandBondMode="auto")
        self.assertEqual([o["_grandId"] for b, o in variants], [1, 1, 2, 2])
        box, opts = variants[1]
        active = box["servants"][1]
        self.assertEqual(_initial(active, {}), 58)
        self.assertEqual(_initial(variants[0][0]["servants"][1], {}), 8)
        own = bind_member(box, {"svtId": 1, "equip3": ce(777)})
        self.assertEqual(own["equip3"]["id"], 30)
        other = bind_member(box, {"svtId": 2})
        friend = bind_member(box, dict(box["supports"][0], supportType="friend"))
        self.assertEqual([friend[f"equip{i}"]["lv"] for i in (1, 2, 3)], [1, 1, 1])
        self.assertEqual(own["equip2"]["lv"], 80)
        self.assertFalse(friend["classBoardData"]["grandBondEquipSkillChange"])
        self.assertNotIn("grandSvt", other)
        verify_identity([own, other, friend], opts)
        with self.assertRaisesRegex(laplace.Rejected, "本人冠位"):
            verify_identity([friend, other, bind_member(box, {"svtId": 3})], opts)
        with self.assertRaisesRegex(laplace.Rejected, "重复"):
            verify_identity([own, dict(other, equip1=ce(30)), friend], opts)
        self.assertEqual(self.box, original)
        self.assertNotIn("grandSvt", bind_member(self.box, {"svtId": 1, "grandSvt": True}))

    def test_grand_rotation_only_pins_registered_eligible_owner(self):
        def generate(box, quest, catalog, opts):
            yield {"team": [opts["_grandId"]]}

        opts = dict(exclude=[], _automatic=True)
        pinned = {"grandId": 1, "team": []}
        def choices(reserve):
            return list(self.grand.candidates(generate, self.quest, {}, opts, pinned=pinned, reserve=reserve))

        only, = choices(True)
        self.assertIs(only[-1], pinned)
        self.assertEqual(only[1]["_grandId"], 1)
        opts["exclude"] = [1]
        with self.assertRaisesRegex(laplace.Rejected, "只换后排"):
            choices(True)
        new, = choices(False)
        self.assertEqual(new[1]["_grandId"], 2)
        self.assertTrue(new[0]["servants"][2]["grandSvt"])
        self.assertNotIn("grandSvt", new[0]["servants"][1])
        del self.box["servants"][2]["grand"]["equip3"]
        with self.assertRaisesRegex(EditorError, "三槽"):
            choices(False)

    def test_board_and_secondary_ex_stats(self):
        box, opts = self.variants(exclude=[1])[0]
        self.assertEqual(opts["_grandId"], 2)
        row = bind_member(box, {"svtId": 2})
        board = self.grand.board(row, 9)
        self.assertEqual((board["classBoardSquares"], board["grandClassBoardSquares"]), ([1], [6]))
        self.assertEqual(sum(s["typeVal"] for s in board["classStatistics"] if s["type"] == 1), 1)
        self.assertEqual(self.grand.board(dict(row, supportType="friend"), 9), row["classBoardData"])
        player = dict(is_friend=False, atk_fou=1000, hp_fou=1000)
        self.grand.add_player(player, bind_member(box, {"svtId": 1}), {"classId": 8})
        self.assertEqual((player["atk_fou"], player["hp_fou"], player["grand_svt"]), (2000, 2000, False))
        with self.assertRaisesRegex(EditorError, "排除"):
            self.variants(exclude=[1, 2])

    def test_invalid_and_unknown_presets(self):
        preset = self.box["servants"][1]["grand"]
        for change, msg in ((dict(grandGraphId=10001), "冠位槽"), (dict(equip2=ce(999)), "羁绊"),
                            (dict(equip3=ce(10)), "重复")):
            with patch.dict(preset, change), self.assertRaisesRegex(EditorError, msg):
                self.variants()
        self.public.reward["skills"].append(dict(functions=[dict(funcType="gainNp")]))
        with self.assertRaisesRegex(EditorError, "奖励"):
            self.variants()
        self.public.reward["skills"].pop()
        del preset["grandBondEquipSkillChange"]
        with self.assertRaisesRegex(EditorError, "未登记"):
            self.variants()
        self.assertEqual(len(self.variants(grandBondMode="np50")), 2)
        del preset["equip2"]
        self.assertEqual(len(self.variants(grandBondMode="np50")), 1)
        self.assertEqual(_initial(self.variants()[0][0]["servants"][1], {}), 8)
        for options in ({"grandBondMode": "auto"}, {"grandBondMode": "bad"}):
            with self.assertRaises(EditorError):
                planner.settings("cn", 93000002, 3, options)

    def test_field_and_graph_cache_are_scoped_and_checked(self):
        with TemporaryDirectory() as folder:
            public = laplace.PublicData(folder)
            urls = []
            rows = [{"mainAis": [{"id": 55}]}, self.public.graphs, {"mainAis": [{"id": 1}]}]
            def fetch(url, timeout):
                urls.append(url)
                return io.BytesIO(json.dumps(rows.pop(0)).encode())
            with patch.object(laplace, "urlopen", side_effect=fetch):
                public.get("field_ai", 55)
                public.get("grand_graph")
                with self.assertRaises(laplace.Rejected):
                    public.get("svt_ai", 77)
            self.assertTrue(urls[0].endswith("/nice/CN/ai/field/55"))
            self.assertTrue(urls[1].endswith("/export/CN/nice_grand_graph.json"))
            cached = laplace.PublicData(folder, offline=True)
            self.assertEqual(cached.get("grand_graph"), self.public.graphs)
            with self.assertRaises(laplace.Rejected):
                cached.get("svt_ai", 77)

    def test_grand_engine_integrity(self):
        with TemporaryDirectory() as folder:
            farm = Path(folder) / "config/Farm"
            engine = farm / "grand-engine"
            (engine / "assets").mkdir(parents=True)
            tools = Path(folder) / "tools"
            tools.mkdir()
            info = dict(protocol=4, features=["grand_v1"], files={},
                        source_sha256="bff8cb5d1d7e13394a6d4e0d5780e973a598e18450c6f1f6fc586657eab9c573")
            for key, name in (("builder_sha256", "build_grand_laplace.py"), ("adapter_sha256", "grand_laplace.dart")):
                (tools / name).write_bytes(name.encode())
                info[key] = hashlib.sha256(name.encode()).hexdigest()
            for name in ("flutter_tester", "assets/kernel_blob.bin", "icudtl.dat"):
                (engine / name).write_bytes(name.encode())
                info["files"][name] = hashlib.sha256(name.encode()).hexdigest()
            (engine / "flutter_tester").chmod(0o700)
            (engine / "manifest.json").write_text(json.dumps(info))
            self.assertEqual(laplace.verify_grand_runtime(farm / "v1", mac=True), engine.resolve())
            (engine / "assets/kernel_blob.bin").write_bytes(b"bad")
            with self.assertRaisesRegex(ValueError, "校验失败"):
                laplace.verify_grand_runtime(farm / "v1", mac=True)
