"""Single-turn Grand Duel simulation boundaries. No network or account fixtures."""
from copy import deepcopy
import unittest

from agent.battle_editor.farm.grand_field import prepare_field, verify_field
from agent.modules.farm.replay import grand_restrictions


def opening(code, skill_id, *, timing=1, kind="upDamageSpecial", value=1000):
    fn = dict(funcType="addStateShort", funcTargetType="ptFull", functvals=[{"id": 101}],
              buffs=[dict(type=kind)], svals=[dict(Rate=5000, Value=value)])
    skill = dict(id=skill_id, functions=[fn])
    act = dict(type="skillId", skill=skill, skillId=skill_id, skillLv=1, target="random")
    return dict(id=code, timing=timing, probability=100, cond="none", aiAct=act)


class Public:
    def __init__(self):
        self.records = {}

    def get(self, kind, code):
        return self.records[kind, code]


class GrandFieldTests(unittest.TestCase):
    def setUp(self):
        self.public = Public()
        self.field = opening(10, 101, value=500)
        self.reaction = dict(opening(20, 201, kind="upAtk"), actNum="reactionWavestart")
        self.public.records.update({
            ("field_ai", 10): dict(mainAis=[self.field]),
            ("svt_ai", 20): dict(mainAis=[self.reaction]),
        })
        passive = opening(0, 301, kind="upSpecialdefence")["aiAct"]["skill"]
        self.enemy = dict(ai=dict(aiId=20), classPassive=dict(classPassive=[], addPassive=[passive]),
                          svt=dict(classId=3), originalEnemyScript=dict(isGrandSvt=1))
        self.wave = dict(fieldAis=[dict(id=10)], enemies=[self.enemy])
        self.quest = dict(stages=[self.wave])

    def add_field(self, row):
        self.wave["fieldAis"].append(dict(id=row["id"]))
        self.public.records["field_ai", row["id"]] = dict(mainAis=[row])

    def prepare(self):
        return dict(quest=self.quest, **prepare_field(self.public, self.quest))

    def test_native_traits_values_passives_and_pre_wave_hooks_remain_intact(self):
        self.add_field(opening(11, 102, timing=9, kind="treasureDeviceAfterFunctionMainOnly", value=94149806))
        self.add_field(opening(12, 103, timing=5))
        self.add_field(dict(opening(13, 104, timing=3), cond="turn", vals=[2]))
        before = deepcopy(self.quest)
        data = self.prepare()
        self.assertEqual(data["field_ais"], {str(i): self.public.records["field_ai", i] for i in (10, 11)})
        self.assertEqual(data["svt_ais"], {"20": self.public.records["svt_ai", 20]})
        self.assertEqual(self.quest, before)
        verify_field(data, dict(field_skills=[102, 101], svt_ai_skills=[201]))
        with self.assertRaisesRegex(ValueError, "记录"):
            verify_field(data, dict(field_skills=[101], svt_ai_skills=[201]))

    def test_required_trial_and_matching_scripts(self):
        self.wave["originalScript"] = dict(aiFieldIds=[dict(id=99)])
        with self.assertRaisesRegex(ValueError, "脚本"):
            self.prepare()
        self.wave["originalScript"] = {}
        self.wave["fieldAis"] = []
        with self.assertRaisesRegex(ValueError, "特殊威力"):
            self.prepare()

    def test_repeated_enemy_requires_both_casts(self):
        self.wave["enemies"].append(deepcopy(self.enemy))
        data = self.prepare()
        verify_field(data, dict(field_skills=[101], svt_ai_skills=[201, 201]))
        with self.assertRaisesRegex(ValueError, "记录"):
            verify_field(data, dict(field_skills=[101], svt_ai_skills=[201]))

    def test_unknown_random_or_conditional_openings_rejected(self):
        for update in (dict(probability=95), dict(timing=3), dict(cond="hpLower"),
                       dict(condNegative=True), dict(aiAct=dict(type="none"))):
            with self.subTest(update=update), self.assertRaises(ValueError):
                self.public.records["field_ai", 10]["mainAis"] = [dict(self.field, **update)]
                self.prepare()
        self.public.records["field_ai", 10]["mainAis"] = [self.field]
        self.reaction["actNum"] = "reactionPlayeractionstart"
        with self.assertRaisesRegex(ValueError, "反应"):
            self.prepare()

    def test_enemy_turn_skipped_but_random_passives_cannot_be_skipped(self):
        self.reaction["actNum"] = "reactionEnemyturnStart"
        self.assertEqual(self.prepare()["svt_ais"], {})
        self.enemy["classPassive"]["addPassive"][0]["functions"][0]["svals"][0]["Rate"] = 500
        with self.assertRaisesRegex(ValueError, "随机"):
            self.prepare()

    def test_assassin_first_action_is_after_snapshot_and_must_be_deterministic(self):
        self.quest["warId"] = 8405
        self.enemy["ai"]["aiId"] = 94150530
        row = dict(opening(94150530, 94150531, kind="addIndividuality"),
                   actNum="reactionPlayeractionstart", cond="checkSelfIndividuality")
        self.public.records["svt_ai", 94150530] = dict(mainAis=[row])
        data = self.prepare()
        self.assertIn("94150530", data["svt_ais"])
        verify_field(data, dict(field_skills=[101], svt_ai_skills=[]))
        row["probability"] = 50
        with self.assertRaisesRegex(ValueError, "暗匿者"):
            self.prepare()

    def test_assassin_owned_grand_rule_has_one_narrow_exception(self):
        rule = dict(id=94150500, type="myGrandSvt", rangeType="equal", targetVals=[105], targetVals2=[2])
        quest = dict(warId=8405, restrictions=[dict(restriction=rule)])
        self.assertEqual(grand_restrictions(quest, "assassin"), ["myGrandSvt"])
        with self.assertRaises(ValueError):
            grand_restrictions(dict(quest, warId=8407), "assassin")
        for change in (dict(id=94150501), dict(type="individuality"), dict(rangeType="notEqual"),
                       dict(targetVals=[105, 101]), dict(targetVals2=[1]), dict(targetVals2=[2.0])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                grand_restrictions(dict(quest, restrictions=[dict(restriction=dict(rule, **change))]), "assassin")

    def test_caster_can_only_skip_known_enemy_turn_marker(self):
        self.quest["warId"] = 8407
        self.enemy["ai"]["aiId"] = 94151297
        row = dict(opening(94151297, 94151624, kind="addIndividuality", value=9999),
                   actNum="unknown", actNumInt=-402)
        fn = row["aiAct"]["skill"]["functions"][0]
        fn["funcTargetType"] = "self"
        fn["buffs"][0]["vals"] = [dict(id=6031)]
        self.public.records["svt_ai", 94151297] = dict(mainAis=[row, dict(row, aiAct=dict(type="none"))])
        self.assertEqual(self.prepare()["svt_ais"], {})
        fn["buffs"][0]["type"] = "upDefence"
        with self.assertRaisesRegex(ValueError, "反应"):
            self.prepare()
