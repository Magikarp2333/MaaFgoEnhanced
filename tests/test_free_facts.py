"""Check the runtime projection against the shipped catalog, without player data."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent"))
from battle.runtime import free_facts as facts
from battle_editor.ai_team import planner_data


class FreeFactsTests(unittest.TestCase):
    def setUp(self):
        facts.formula.cache_clear()
        facts.fighter.cache_clear()
        self.addCleanup(facts.formula.cache_clear)
        self.addCleanup(facts.fighter.cache_clear)

    def test_public_base_and_skill_minima(self):
        self.assertIs(facts.formula(), planner_data.battle_formula())
        david = facts.fighter("200600")
        self.assertIs(facts.fighter("200600"), david)
        self.assertEqual((david.atk, david.class_name, david.attribute), (7736, "archer", "sky"))
        self.assertEqual(david.skills, (facts.Boost(3, "party", attack=.09),))
        self.assertEqual(david.np, facts.Noble("B", False, 600))
        merlin = facts.fighter("500800")
        self.assertIsNone(merlin.np)
        self.assertEqual(merlin.skills, (
            facts.Boost(1, "party", attack=.1, charge=20, charge_levels=(20,) * 10),
            facts.Boost(3, "ally", color="B", card=.3),
        ))
        self.assertEqual(facts.fighter("100100").np, facts.Noble("B", True, 300))

    def test_ignore_trait_bonuses_and_known_castle_field_only(self):
        earth = facts.fighter("2300500")
        self.assertEqual(earth.np, facts.Noble("B", True, 300))
        self.assertEqual(earth.skills, (facts.Boost(
            2, "self", charge=50, charge_levels=(50, 55, 60, 65, 70, 75, 80, 85, 90, 100)),))
        variants = deepcopy(planner_data.servant_data(2300500)["npVariants"])
        variants[0]["id"] += 1
        self.assertIsNone(facts._noble(variants))
        variants[0]["id"] = 2300501
        variants[0]["effects"][0]["original_type"] = "forceInstantDeath"
        self.assertIsNone(facts._noble(variants))

    def test_no_suicide_mixed_np_card_color_or_conditional_skill(self):
        self.assertIsNone(facts.fighter("201300").np)
        self.assertIsNone(facts.fighter("200100").np)
        # The projection of 2048350 drops the gender condition on party attack.
        self.assertNotIn(1, [v.index for v in facts.fighter("304900").skills])
        # The newer version alone provides charge on Merlin's second skill.
        self.assertNotIn(2, [v.index for v in facts.fighter("500800").skills])
        variants = deepcopy(planner_data.servant_data(100100)["npVariants"])
        variants[1]["npType"] = "single"
        variants[1]["effects"][0]["target"] = "enemy"
        self.assertIsNone(facts._noble(variants))

    def test_every_skill_version_must_be_safe(self):
        original = planner_data.servant_data(504500)["skillVariants"][0]
        for change in ({"type": "cardReset"}, {"type": "lossHp"}, {"type": "unparsed"},
                       {"rate": 80}, {"option": 1}, {"hp_at_most": 50}, {"target": "ptOther"},
                       {"timing": "turn_end"}, {"value": -10}, {"value": {"skill_level": [100]}}):
            with self.subTest(change=change):
                other = deepcopy(original)
                other["effects"][0].update(change)
                self.assertEqual(tuple(facts._skills([original, other])), ())
        for change in ({"id": 9999999}, {"interaction": {"kind": "option"}}):
            self.assertEqual(tuple(facts._skills([original, original | change])), ())

    def test_trained_uses_only_confirmed_fields_and_never_mutates_cached_fighter(self):
        sid = "504500"
        base = facts.fighter(sid)
        row = {"svtId": int(sid), "lv": 75, "atkFou": 800, "skillLvs": [10, 6, 1]}
        trained = facts.trained(sid, row)
        growth = planner_data.planner_data()["servants"][sid]["atkGrowth"]
        self.assertEqual(trained.atk, growth[74] + 800)
        self.assertEqual([s.charge for s in trained.skills], [30, 15])
        self.assertEqual(trained.skills[0].attack, .1)
        self.assertEqual([s.charge for s in base.skills], [20, 10])
        self.assertEqual(facts.trained(sid, row | {"uncertain": ["atkFou"]}).atk, growth[74])
        self.assertEqual(facts.trained(sid, row | {"uncertain": ["lv", "skillLvs"]}), base)
        self.assertEqual(facts.trained(sid, row | {"svtId": 1}), base)
        self.assertEqual(facts.trained(sid, {}), base)
        self.assertEqual(facts.trained(sid, None), base)

    def test_charge_uses_level_only_for_unlocked_skills(self):
        row = {"svtId": 2300500, "lv": 90, "atkFou": 1000, "skillLvs": [1, 10, 1]}
        earth = facts.trained("2300500", row)
        self.assertEqual((earth.atk, earth.skills[0].charge), (12601, 100))
        for fields in ({"skillLvs": [1, 0, 1]}, {"limitCount": 0}):
            self.assertEqual(facts.trained("2300500", row | fields).skills, ())
        for fields in ({"skillLvs": [10]}, {"skillLvs": [1, 11, 1]}, {"uncertain": ["skillLvs"]}):
            self.assertEqual(facts.trained("2300500", row | fields).skills[0].charge, 50)

    def test_missing_or_invalid_public_data(self):
        for sid in ("", "bad", "0", "9999999", None):
            self.assertIsNone(facts.fighter(sid))
        for exc in (ModuleNotFoundError(), FileNotFoundError(), ValueError(), KeyError()):
            facts.formula.cache_clear()
            facts.fighter.cache_clear()
            with patch.object(facts, "_source", side_effect=exc):
                self.assertIsNone(facts.formula())
                self.assertIsNone(facts.fighter("504500"))
                self.assertIsNone(facts.trained("504500", {"svtId": 504500}))


if __name__ == "__main__":
    unittest.main()
