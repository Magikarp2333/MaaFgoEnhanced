"""Generate and compile routes without a game connection or a Laplace process."""
import copy
import os
from pathlib import Path
import unittest

from agent.battle_editor.ai_team.compiler import compile_workshop
from agent.battle_editor.catalog import build_initial_catalog
from agent.battle_editor.farm.box import normalize_box
from agent.battle_editor.farm.search import candidates


ROOT = Path(__file__).resolve().parents[1]
ARC, MORGAN, FOX, OBERON, CASTORIA, IBUKI = 2300500, 704000, 604200, 2800100, 504500, 704300
TONELICO, RULER_SKADI, KUKULKAN = 505300, 901400, 2501100
KALEIDOSCOPE, PAINTING, GRAIL = 9400340, 9403340, 9400480


def member(sid):
    return {"svtId": sid, "lv": 90, "tdLv": 2, "skillLvs": [10] * 3, "appendLvs": [0] * 5,
            "limitCount": 4, "atkFou": 1000, "hpFou": 1000}


def roster(owned=(ARC, FOX), support=FOX, ce=KALEIDOSCOPE):
    return normalize_box({
        "servants": [member(i) for i in owned], "supports": [member(support)],
        "equips": [{"id": ce, "lv": 100, "limitBreak": True}] if ce else [],
        "mysticCodes": {"210": 10},
    })


def waves(count=3):
    return {"stages": [{"enemies": [{"hp": 30000 + i * 1000, "svt": {"className": "berserker"}}] * 3}
                       for i in range(count)]}


class FarmSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = build_initial_catalog(ROOT)

    def routes(self, box, count=3, **options):
        return list(candidates(box, waves(count), self.catalog, options))

    def test_same_name_support_zero_based_game_translation(self):
        box = roster()
        original = copy.deepcopy(box)
        plan = self.routes(box, attacker=ARC, maxTrials=1)[0]
        self.assertEqual(box, original)
        self.assertEqual([(s["svtId"], s["supportType"]) for s in plan["team"]],
                         [(ARC, "none"), (FOX, "none"), (FOX, "friend")])
        self.assertEqual(plan["team"][0]["equip1"]["id"], KALEIDOSCOPE)
        for t, row in enumerate(plan["turns"], 1):
            self.assertEqual(row["turn"], t)
            self.assertEqual(row["actions"][-1], {"actor": 1, "kind": "np"})
        last = plan["turns"][-1]["actions"]
        self.assertEqual([(a["actor"], a["target"]) for a in last if a["kind"] == "skill"], [(2, 1), (3, 1)])

    def test_cooldown_reset_and_order_change_compile(self):
        box = roster((MORGAN, FOX, OBERON), ce=PAINTING)
        plan = self.routes(box, attacker=MORGAN)[0]
        self.assertEqual(plan["team"][3]["svtId"], OBERON)
        actions = [t["actions"] for t in plan["turns"]]
        self.assertEqual(actions[-1][0], {"kind": "swap", "out": 3, "in": 4})
        self.assertFalse(any(a.get("actor") == 3 for a in actions[2]))
        self.assertTrue(all(any(a.get("actor") == 1 and a.get("skill") == 1 for a in actions[t]) for t in (0, 2)))
        preview = dict(plan, team=[dict(s, slot=i, support=s["supportType"] == "friend",
                                        equipId=(s.get("equip1") or {}).get("id"))
                                   for i, s in enumerate(plan["team"], 1)])
        compiled = compile_workshop(ROOT, preview, self.catalog)
        self.assertTrue(compiled["validation"]["valid"])
        self.assertEqual(compiled["data"]["delegate"]["replaceMemberIndexes"], [[2, 0]])
        self.assertEqual(compiled["validation"]["summary"]["noblePhantasms"], 3)

    def test_cost_exclusion_and_fixed_attacker_are_hard_filters(self):
        box = roster()
        self.assertFalse(self.routes(box, attacker=MORGAN))
        self.assertFalse(self.routes(box, exclude=[FOX]))
        self.assertFalse(self.routes(box, mysticCodeId=20))
        self.assertFalse(self.routes(box, costLimit=31))
        self.assertFalse(self.routes(box, count=4))
        self.assertFalse(self.routes(box, count=0))
        self.assertFalse(self.routes(box, maxTrials=0))
        self.assertFalse(self.routes({**box, "supports": []}))
        self.assertFalse(self.routes({**box, "mysticCodes": {}}))
        self.assertFalse(self.routes(roster((201300, FOX)), count=1, attacker=201300))

    def test_arts_and_gear_variants(self):
        box = roster((IBUKI, CASTORIA), CASTORIA, GRAIL)
        routes = self.routes(box, attacker=IBUKI)
        self.assertTrue(routes)
        self.assertIsNone(routes[0]["team"][0].get("equip1"))
        self.assertTrue(any(s["team"][0].get("equip1", {}).get("id") == GRAIL for s in routes))

    def test_grand_caster_filters_support_and_swap_before_trial_budget(self):
        box = roster((TONELICO, CASTORIA, ARC, OBERON), CASTORIA)
        box["supports"].append(member(FOX))
        original = copy.deepcopy(box)
        for quest, options in (
            (waves(1), {"grandClass": "caster"}),
            (dict(waves(1), id=94151247, phase=1), {}),
            (dict(waves(1), id=94151207, phase=1), {}),
        ):
            with self.subTest(quest=quest.get("id")):
                options["attacker"] = TONELICO
                plans = list(candidates(box, quest, self.catalog, options))
                self.assertTrue(plans)
                for plan in plans:
                    self.assertCountEqual([(m["svtId"], m["supportType"]) for m in plan["team"]],
                                          [(TONELICO, "none"), (CASTORIA, "none"), (CASTORIA, "friend")])
                limited = list(candidates(box, quest, self.catalog, dict(options, maxTrials=1)))
                self.assertEqual(limited, plans[:1])
        self.assertEqual(box, original)

    def test_grand_class_never_relaxes_missing_attacker_or_support(self):
        for box, attacker in (
            (roster((TONELICO, CASTORIA, ARC), CASTORIA), ARC),
            (roster((TONELICO, CASTORIA), FOX), TONELICO),
        ):
            with self.subTest(attacker=attacker):
                self.assertTrue(self.routes(box, count=1, attacker=attacker))
                self.assertFalse(self.routes(box, count=1, attacker=attacker, grandClass="caster"))

    def test_manual_class_cannot_override_known_grand_quest(self):
        box = roster((ARC, RULER_SKADI), RULER_SKADI)
        quest = dict(waves(1), id=94151247, phase=1)
        self.assertFalse(list(candidates(box, quest, self.catalog, {"grandClass": "ex1"})))

    def test_grand_extra_groups_and_combined_extra(self):
        for attacker, helper, allowed in (
            (ARC, RULER_SKADI, {"ex1", "extra"}),
            (KUKULKAN, OBERON, {"ex2", "extra"}),
            (ARC, OBERON, {"extra"}),
            (TONELICO, CASTORIA, set()),
        ):
            box = roster((attacker, helper), helper)
            for group in ("ex1", "ex2", "extra"):
                with self.subTest(attacker=attacker, helper=helper, group=group):
                    plans = self.routes(box, count=1, attacker=attacker, grandClass=group)
                    self.assertEqual(bool(plans), group in allowed)

    def test_partial_two_wave_and_distinct_outputs(self):
        box = roster((ARC, FOX, MORGAN))
        for n in (1, 2, 3):
            plans = self.routes(box, n, maxTrials=8, attacker=ARC)
            self.assertTrue(plans)
            self.assertLessEqual(len(plans), 8)
            self.assertEqual(len(plans), len({str(p) for p in plans}))
            self.assertEqual(plans, self.routes(box, n, maxTrials=8, attacker=ARC))
            if n > 1:
                self.assertTrue(any(p["label"].startswith("多核") for p in plans))
            for plan in plans:
                team = plan["team"]
                self.assertEqual(len(plan["turns"]), n)
                self.assertEqual(sum(s["supportType"] == "friend" for s in team), 1)
                own = [s for s in team if s["supportType"] != "friend"]
                self.assertEqual(len(own), len({s["svtId"] for s in own}))
                self.assertLessEqual(sum("equip1" in s for s in own), 1)
                self.assertIn(ARC, [team[t["actions"][-1]["actor"] - 1]["svtId"] for t in plan["turns"]])

    def test_support_attacker_has_own_gear_and_profile(self):
        box = roster((FOX, OBERON), support=ARC)
        box["supports"][0]["equip1"] = {"id": KALEIDOSCOPE, "lv": 80, "limitBreak": True}
        plan = self.routes(box, count=2, attacker=ARC, exclude=[ARC])[0]
        self.assertEqual(plan["team"][0]["supportType"], "friend")
        self.assertEqual(plan["team"][0]["equip1"]["lv"], 80)

    @unittest.skipUnless(os.environ.get("MAAFGO_TEST_LAPLACE") == "1", "opt-in local Laplace runner")
    def test_offline_three_wave_buster_and_arts_replays(self):
        """No account, network, in-game action or private inventory needed."""
        from agent.battle_editor.farm.laplace import Laplace, PublicData
        public = PublicData(ROOT, offline=True)
        engine = Laplace(public)
        quest, source = public.quest(93000003, 3, "1_0701_8171ad3")
        self.assertEqual(source, "JP")
        for hero, helper in ((ARC, FOX), (IBUKI, CASTORIA)):
            with self.subTest(hero=hero):
                box = roster((hero, helper), helper)
                box["mysticCodes"] = {20: 10}  # Present in the bundled offline data.
                plan = next(candidates(box, quest, self.catalog, {"attacker": hero}))
                party = [*plan["team"], member(MORGAN), member(200100), member(300100)]
                trace = engine.verify(quest, party, plan["turns"], plan["mysticCodeId"], 10)
                self.assertEqual([step["wave"] for step in trace], [1, 2, 3])
                self.assertTrue(all(step["npBefore"][0]["np"] >= 100 for step in trace))
                self.assertTrue(all(step["damage"] for step in trace))
