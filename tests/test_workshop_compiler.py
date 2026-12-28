"""Round trips through the headless workshop, editor validator and native parser."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]

import project_mcp as api
from battle.data.chaldea_converter import convert_chaldea_actions_to_battle_plan
from battle_editor.ai_team.chat_tools import plan_schema
from battle_editor.ai_team.compiler import compile_workshop
from battle_editor.storage import EditorError

CATALOG = {
    "servants": [
        {"id": 11, "name": "甲", "cards": [1, 1, 2, 3, 3], "aliases": [111]},
        {"id": 22, "name": "乙", "skills": [{"num": 1, "target": "ally"}]},
        {"id": 33, "name": "丙"},
        {"id": 44, "name": "丁"},
        {"id": 1100900, "name": "太空伊什塔尔"},
        {"id": 2501100, "name": "库库尔坎"},
    ],
    "equips": [{"id": 101, "name": "礼装甲"}, {"id": 102, "name": "礼装乙"}],
    "mysticCodes": [{"id": 20, "name": "战斗服"}, {"id": 10, "name": "初始"}],
}


def member(slot, servant, **fields):
    return {"slot": slot, "servant": servant, "support": None, "level": None, "np": None, "ascension": None,
            "skills": None, "appends": None, "grand": None, "equips": None, **fields}


def ref(slot, name=None):
    return {"slot": slot, "name": name}


def skill(slot, number=1, **fields):
    return {"kind": "skill", "actor": ref(slot), "skill": number, "target": None, "enemy": None, **fields}


def np(slot):
    return {"kind": "np", "actor": ref(slot)}


def turn(*actions, mode="replace", number=1):
    return {"turn": number, "mode": mode, "actions": list(actions)}


class CompilerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.api = api.Backend(self.root, api.NativeRunner(self.root))
        with patch.object(api, "build_catalog", return_value=CATALOG):
            self.tools = self.api.workshop

    def write(self, *turns, team=(), code=None):
        return self.api.call("write_plan", {
            "questKey": None, "mysticCode": code, "team": list(team), "turns": list(turns),
        })

    def compile(self):
        return self.api.call("compile_workshop", {})

    def test_incremental_same_name_swap_targets_and_native_roundtrip(self):
        self.write(turn(skill(1, target=ref(2), enemy=2)), code="战斗服",
                   team=[member(1, 111), member(2, "甲", support=True), member(3, 33), member(4, 22)])
        self.write(turn({"kind": "swap", "out": ref(2), "in": ref(4)}, skill(4, target=ref(1)), mode="append"))
        self.write(turn({"kind": "master", "skill": 2, "target": ref(4)}, np(4), np(1), mode="append"))
        before = deepcopy(self.tools.preview)
        result = self.compile()
        self.assertTrue(result["validation"]["valid"])
        data = result["data"]
        self.assertEqual(data["delegate"]["replaceMemberIndexes"], [[1, 0]])
        self.assertEqual(data["actions"][0]["options"], {"playerTarget": 1, "enemyTarget": 1})
        self.assertEqual(data["actions"][2]["svt"], 1)
        self.assertEqual(data["actions"][3]["options"], {"playerTarget": 1})
        self.assertEqual(data["actions"][4]["attacks"], [{"isTD": True, "card": -1, "svt": 1},
                                                        {"isTD": True, "card": -1, "svt": 0}])
        self.assertEqual(self.tools.preview, before)
        self.assertEqual(self.compile(), result)
        self.assertFalse(list(self.root.rglob("*.json")))
        self.api.call("create_project", {"name": "test.json", "data": data})
        saved = self.api.call("read_project", {"name": "test.json"})["data"]
        self.assertEqual(data, saved)
        self.assertEqual(len(convert_chaldea_actions_to_battle_plan(
            saved["actions"], saved["delegate"], 20).turns), 1)

    def test_turn_gaps_empty_replace_and_cards(self):
        self.write(turn(np(1)), turn({"kind": "card", "actor": ref(1), "color": "arts"},
                                    {"kind": "card", "actor": ref(1), "color": "arts"},
                                    {"kind": "auto"}, number=3), team=[member(1, 11)])
        self.write(turn(), turn({"kind": "card", "actor": None, "color": "buster"}, number=4))
        rows = self.compile()["data"]["actions"]
        self.assertEqual(rows[:2], [{"type": "attack", "attacks": []}] * 2)
        self.assertEqual([card.get("card") for card in rows[2]["attacks"]], [0, 1, None])
        self.assertEqual(rows[2]["attacks"][2], {"isAuto": True})
        self.assertEqual(rows[3]["attacks"], [{"anyServant": True, "cardType": 2, "isTD": False}])
        self.assertEqual(len(convert_chaldea_actions_to_battle_plan(rows).turns), 4)

    def test_retirement_after_swap_keeps_actor_guards(self):
        self.write(turn({"kind": "swap", "out": ref(1), "in": ref(4)}, {"kind": "retire", "actor": ref(4)},
                        skill(1), np(1)), team=[member(1, 11), member(4, 33)])
        data = self.compile()["data"]
        native = convert_chaldea_actions_to_battle_plan(data["actions"], data["delegate"], 210).turns[0]
        self.assertEqual(native.servant_skills[0].actor.initial_slot, 0)
        self.assertEqual(native.card_sequence[0].actor.initial_slot, 0)
        self.write(turn(np(4), number=2))
        with self.assertRaisesRegex(EditorError, "退场"):
            self.compile()

    def test_special_choice_queues_include_previous_defaults(self):
        self.write(turn(skill(1, 2), skill(2), skill(2, 3, choice=1)),
                   turn(skill(1, 2, choice=3), number=2), team=[member(1, 1100900), member(2, 2501100)])
        result = self.compile()
        self.assertEqual(result["data"]["delegate"], {"tdTypeChanges": [1, 3], "skillActSelectSelections": [1, 0]})
        self.assertEqual([row["choice"] for row in result["skillChoices"]], [1, 2, 1, 3])
        self.assertEqual(result["skillChoices"][0]["options"][2], "Quick 宝具")
        self.write(turn(skill(2, 3, choice=3)))
        with self.assertRaisesRegex(EditorError, "选项无效"):
            self.compile()

    def test_members_candidates_and_bond_patch_are_isolated(self):
        equips = [{"equip": "礼装甲", "level": None, "limitBreak": False},
                  {"equip": 102, "level": 60, "limitBreak": True}]
        self.write(team=[member(1, 11, support=True, equips=equips, np=2, level=90, skills=[10, 9, 9],
                                grand=False, ascension=0, appends=[0, 1, 0]),
                         member(2, 22)])
        self.tools.preview["bond"] = {"warnings": ["库存待核对"], "patch": [
            {"slot": 2, "added": False, "svtId": 22, "member": None, "equips": {"equip1": {"id": 102}}},
            {"slot": 4, "added": True, "svtId": 44, "member": {"svtId": 44, "equip1": {"id": 101}}, "equips": {}}]}
        snapshot = deepcopy(self.tools.preview)
        out = self.compile()
        first, second, _ = out["data"]["team"]["onFieldSvts"]
        self.assertEqual((first["lv"], first["tdLv"], first["limitCount"], first["grandSvt"]), (90, 2, 0, False))
        self.assertEqual(first["equip1"], {"id": 101, "limitBreak": False, "candidates": [
            {"id": 102, "lv": 60, "limitBreak": True}]})
        self.assertEqual(second["equip1"], {"id": 102})
        self.assertIn("库存待核对", out["warnings"])
        out["data"]["team"]["backupSvts"][0]["equip1"].clear()
        first["skillLvs"].clear()
        self.assertEqual(self.tools.preview, snapshot)

    def test_unresolved_survives_unrelated_edits_until_turn_replaced(self):
        with self.assertRaisesRegex(EditorError, "没有预览"):
            self.compile()
        self.write(turn(skill(1), np(2)), team=[member(1, 11)])
        self.write(turn(np(1), number=2), team=[member(2, 22)])
        self.write(turn(np(2), mode="append"))
        with self.assertRaisesRegex(EditorError, "未确认") as err:
            self.compile()
        self.assertEqual(err.exception.details["unresolved"][0]["turn"], 1)
        self.write(turn(np(2)))
        self.assertEqual(self.compile()["validation"]["summary"]["noblePhantasms"], 2)
        self.write(team=[member(2, 33)])
        with self.assertRaisesRegex(EditorError, "未确认"):
            self.compile()
        self.write(turn(np(2)))
        self.assertTrue(self.compile()["validation"]["valid"])

    def test_failed_first_turn_is_not_forgotten_after_roster_write(self):
        result = self.write(turn(np(1)))
        self.assertEqual(result["status"], "clarification_needed")
        self.write(team=[member(1, 11)])
        with self.assertRaisesRegex(EditorError, "未确认"):
            self.compile()
        self.write(turn(np(1)))
        self.assertTrue(self.compile()["validation"]["valid"])

    def test_issue_requires_correction_in_the_affected_field_and_slot(self):
        missing = [{"equip": "不存在的礼装", "level": None, "limitBreak": None}]
        self.write(team=[member(1, 11, equips=missing, np=8), member(2, 22, equips=missing)])
        result = self.write(team=[member(1, None, np=1, level=80), member(2, None, equips=[])])
        issues = result["plan"]["unresolved"]
        self.assertEqual([(i["slots"], i["field"]) for i in issues], [([1], "equips")])
        with self.assertRaises(EditorError):
            self.compile()
        self.write(team=[member(1, None, equips=[])])
        self.assertTrue(self.compile()["validation"]["valid"])

    def test_headless_bond_replanning_tracks_changed_actors(self):
        def planner(data, options):
            data["team"]["onFieldSvts"][1] = {"svtId": substitute, "equip1": {"id": 101}}
            return {"data": data, "summary": {"beforeBond": 1, "afterBond": 2, "gain": 1, "beforeCost": 1,
                    "afterCost": 2, "costLimit": 117, "addedServants": 1, "method": "test", "reservedSupportSlot": 2},
                    "warnings": []}

        self.tools.bond_planner = planner
        substitute = 22
        args = dict(questKey=None, excludeServants=[], reservedSupportSlot=3, ownedServantsOnly=None,
                    ownedEquipsOnly=None, confirmedMlbOnly=None, modifyEquips=None, costLimit=117)
        self.write(team=[member(1, 11)])
        self.api.call("optimize_bond", args)
        self.write(turn(np(2)))
        self.assertEqual(self.compile()["data"]["team"]["onFieldSvts"][1]["svtId"], 22)
        substitute = 33
        self.assertTrue(self.api.call("optimize_bond", args)["unresolved"])
        with self.assertRaisesRegex(EditorError, "未确认"):
            self.compile()
        self.write(turn(np(2)), team=[member(2, None, level=100)])
        result = self.compile()
        self.assertEqual(result["data"]["team"]["onFieldSvts"][1]["lv"], 100)
        self.assertTrue(any("羁绊估算" in line for line in result["warnings"]))

    def test_quest_constraints_are_retained_and_rechecked(self):
        args = {"questKey": "q", "mysticCode": None, "team": [member(1, 11)], "turns": []}
        with patch.object(self.tools, "_quest", return_value={"name": "冠位", "key": "q", "kind": "grand"}), \
                patch("battle_editor.ai_team.chat_tools.grand_allowed_classes", return_value={"saber"}):
            self.assertTrue(self.api.call("write_plan", args)["teamIssues"])
            self.assertTrue(self.write(turn(np(1)))["teamIssues"])
        with self.assertRaisesRegex(EditorError, "未确认"):
            self.compile()
        with patch.object(self.tools, "_quest", return_value={"name": "自由", "key": "q2", "kind": "main"}):
            self.api.call("write_plan", {**args, "questKey": "q2", "team": []})
        self.assertTrue(self.compile()["validation"]["valid"])

    def test_validator_blocks_missing_targets_and_duplicate_np(self):
        for row, code in [(turn(skill(1)), "required_ally_target"), (turn(np(1), np(1)), "duplicate_np")]:
            self.write(row, team=[member(1, 22)])
            with self.assertRaises(EditorError) as err:
                self.compile()
            self.assertEqual(err.exception.code, "validation_failed")
            self.assertIn(code, [entry["code"] for entry in err.exception.details["issues"]])

    def test_invalid_schedules_do_not_silently_drop_actions(self):
        for row in [turn(np(1), skill(1)), turn(np(4)), turn({"kind": "swap", "out": ref(1), "in": ref(4)}),
                    turn({"kind": "card", "actor": ref(1), "color": "quick"}),
                    turn(*[{"kind": "auto"}] * 4), turn(skill(1, choice=1))]:
            with self.subTest(row=row):
                self.write(row, team=[member(1, 33), member(4, 44)], code=10)
                with self.assertRaises(EditorError):
                    self.compile()

    def test_schema_is_headless_only_and_rejects_unknown_fields(self):
        self.assertEqual(len(plan_schema()["properties"]["turns"]["items"]["properties"]["actions"]["items"]["anyOf"]), 4)
        with self.assertRaises(EditorError):
            self.write(turn({"kind": "auto", "svt": 1}))
        with self.assertRaises(EditorError):
            self.write(turn(skill(1, choice=0)))
        with self.assertRaises(EditorError):
            compile_workshop(self.root, {"team": [], "turns": []}, CATALOG)


if __name__ == "__main__":
    unittest.main()
