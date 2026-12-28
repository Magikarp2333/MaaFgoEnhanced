"""Synthetic checks for a non-executing ordinary skill planner."""
from dataclasses import replace
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from raid_skill_plan import (FEES, START_QP, STOP_QP, Owned, Observation, Quote,
                             SkillPlanner, Unverified, build_catalog)


def servant(sid, rarity):
    return {
        "id": sid, "rarity": rarity,
        "skills": [{"num": n, "svtId": sid} for n in (1, 2, 3)],
        "skillMaterials": {
            str(n): {"qp": FEES[rarity][n], "items": [{"itemId": 6001, "amount": 2},
                                                     {"itemId": 6501, "amount": 3}]}
            for n in range(1, 9)
        },
        "appendSkillMaterials": {"8": {"qp": 1, "items": [{"itemId": 6999, "amount": 1}]}},
    }


ITEMS = [{"id": i, "type": "skillLvUp"} for i in (6001, 6501, 6999, 50)]
CATALOG = build_catalog([servant(1, 5), servant(2, 4)], ITEMS)
FIVE = Owned("a", 1, 5, (9, 8, 10), (True, True, True))
FOUR = Owned("b", 2, 4, (8, 9, 9), (True, True, True))
INITIAL = Observation("main", "before1", START_QP, (FOUR, FIVE), {6001: 10, 6501: 14, 6999: 4}, True)
QUOTE = Quote("main", "quote1", "a", 1, 5, "normal", 2, 8, 9, True, START_QP, 12_000_000,
              {6001: 2, 6501: 3}, {6001: 10, 6501: 14}, True)
AFTER = Observation("main", "after1", START_QP-12_000_000, (FOUR, replace(FIVE, normal_levels=(9, 9, 10))),
                    {6001: 8, 6501: 11, 6999: 4}, True)


def pair(row):
    return row, replace(row, sample_id=row.sample_id + "_second")


def begin(state=INITIAL):
    planner = SkillPlanner("main", CATALOG)
    return planner, planner.plan(*pair(state))


class SkillPlannerTests(unittest.TestCase):
    def test_trigger_and_locked_priority_and_exact_cost(self):
        planner, step = begin(replace(INITIAL, qp=START_QP-1))
        self.assertIsNone(step)
        self.assertEqual(planner.stage, "below_trigger")
        planner, step = begin()
        self.assertEqual((step.servant_id, step.slot, step.level, step.target), (1, 2, 8, 9))
        self.assertEqual(step.cost.qp, 12_000_000)
        self.assertEqual(planner.review(*pair(QUOTE)), step)
        with self.assertRaises(Unverified):
            planner.review(*pair(QUOTE))
        self.assertEqual(planner.verify(*pair(AFTER)), "verified")
        # Still in this verified reduction phase, so falling below 9.8B is expected.
        next_step = planner.plan(*pair(replace(AFTER, sample_id="refreshed")))
        self.assertEqual((next_step.native_rarity, next_step.slot, next_step.target), (4, 1, 9))
        self.assertEqual(INITIAL.inventory[6001], 10)

    def test_do_not_consume_last_material_or_jump_to_four_stars(self):
        for stock in (1, 2):
            with self.assertRaisesRegex(Unverified, "5星"):
                begin(replace(INITIAL, inventory={6001: stock, 6501: 4}))
        _, step = begin(replace(INITIAL, inventory={6001: 3, 6501: 4}))
        self.assertEqual(step.native_rarity, 5)
        locked = replace(FIVE, normal_levels=(10, 1, 9), unlocked=(True, False, True))
        with self.assertRaisesRegex(Unverified, "5星"):
            begin(replace(INITIAL, roster=(FOUR, locked)))
        # Another individual of the same servant may be eligible in its own right.
        _, step = begin(replace(INITIAL, roster=(locked, FOUR, replace(FIVE, copy_id="other"))))
        self.assertEqual(step.copy_id, "other")

    def test_no_lores_coins_special_items_alternate_or_incomplete_recipes(self):
        for bad in (6999, 50, 10010001, 6504, 0, True, 6001):
            row = servant(1, 5)
            row["skillMaterials"]["8"]["items"][1]["itemId"] = bad
            self.assertNotIn(1, build_catalog([row], ITEMS))
        for key, value in (("type", "heroine"), ("type", "enemyCollectionDetail"),
                           ("rarity", 3), ("skillMaterials", {}), ("skills", [])):
            self.assertNotIn(1, build_catalog([{**servant(1, 5), key: value}], ITEMS))
        row = servant(1, 5)
        row["skillMaterials"]["8"]["qp"] = 1
        self.assertNotIn(1, build_catalog([row], ITEMS))
        items = [{"id": 6001, "type": "svtCoin"}, ITEMS[1]]
        self.assertNotIn(1, build_catalog([servant(1, 5)], items))
        with self.assertRaises(Unverified):
            build_catalog([servant(1, 5), servant(1, 5)], ITEMS)

    def test_unconfirmed_roster_identity_inventory_or_unlock_state_blocks(self):
        for fields in (dict(complete=False), dict(complete=1), dict(qp=True), dict(qp=10_000_000_000),
                       dict(account="other"), dict(inventory={6001: 10}), dict(inventory={6001: True, 6501: 9}),
                       dict(roster=()), dict(roster=(FIVE, FIVE)), dict(roster=(replace(FIVE, native_rarity=4),)),
                       dict(roster=(replace(FIVE, normal_levels=(9, None, 9)),)),
                       dict(roster=(replace(FIVE, unlocked=(True, None, True)),)),
                       dict(roster=(replace(FIVE, unlocked=(True, False, True)),))):
            with self.subTest(fields=fields), self.assertRaises(Unverified):
                begin(replace(INITIAL, **fields))
        for other in (INITIAL, replace(INITIAL, sample_id="second", qp=START_QP+1)):
            with self.assertRaises(Unverified):
                SkillPlanner("main", CATALOG).plan(INITIAL, other)

    def test_precheck_rejects_every_target_fee_and_inventory_mismatch(self):
        for fields in (dict(copy_id="b"), dict(servant_id=2), dict(native_rarity=4), dict(complete=False),
                       dict(kind="append"), dict(kind="exchange"), dict(slot=3), dict(target=10), dict(level=7),
                       dict(unlocked=False), dict(qp=START_QP-1), dict(fee=1), dict(account="other"),
                       dict(sample_id=INITIAL.sample_id), dict(available={6001: 10, 6501: 13}),
                       dict(required={6001: 2}), dict(required={6001: 2, 6501: 3, 6999: 1})):
            planner, _ = begin()
            with self.subTest(fields=fields), self.assertRaises(Unverified):
                planner.review(*pair(replace(QUOTE, **fields)))
            self.assertEqual(planner.stage, "blocked")
            with self.assertRaises(Unverified):
                planner.review(*pair(QUOTE))

    def test_postcheck_must_match_exact_single_upgrade_and_can_never_retry(self):
        for fields in (dict(qp=INITIAL.qp), dict(inventory=INITIAL.inventory), dict(roster=INITIAL.roster),
                       dict(account="alt"), dict(complete=False), dict(sample_id=QUOTE.sample_id),
                       dict(inventory={6001: 8, 6501: 11, 6999: 3}),
                       dict(roster=(replace(FOUR, normal_levels=(9, 9, 9)), AFTER.roster[1]))):
            planner, _ = begin()
            planner.review(*pair(QUOTE))
            with self.subTest(fields=fields), self.assertRaises(Unverified):
                planner.verify(*pair(replace(AFTER, **fields)))
            self.assertEqual(planner.stage, "blocked")
            with self.assertRaises(Unverified):
                planner.plan(*pair(INITIAL))

    def test_intervening_inventory_change_stops_next_plan(self):
        planner, _ = begin()
        planner.review(*pair(QUOTE))
        planner.verify(*pair(AFTER))
        with self.assertRaises(Unverified):
            planner.plan(*pair(replace(AFTER, sample_id="new", qp=START_QP)))

    def test_all_skills_done_and_crossing_stop_threshold(self):
        complete = replace(INITIAL, roster=(AFTER.roster[1],))
        planner, step = begin(complete)
        self.assertIsNone(step)
        self.assertEqual(planner.stage, "all_complete")
        for start in (START_QP, START_QP+4_000_000):
            roster = tuple(replace(FIVE, copy_id=f"copy{i}") for i in range(68))
            inv = {6001: 1000, 6501: 1000}
            planner = SkillPlanner("main", CATALOG)
            qp = start
            for index in range(67):
                before = Observation("main", f"b{index}", qp, roster, inv, True)
                step = planner.plan(*pair(before))
                self.assertGreater(qp, STOP_QP)
                planner.review(*pair(replace(QUOTE, sample_id=f"q{index}", copy_id=f"copy{index}",
                                              qp=qp, available=inv)))
                qp -= step.cost.qp
                inv = {6001: inv[6001]-2, 6501: inv[6501]-3}
                roster = tuple(replace(row, normal_levels=(9, 9, 10)) if j == index else row
                               for j, row in enumerate(roster))
                after = Observation("main", f"a{index}", qp, roster, inv, True)
                planner.verify(*pair(after))
            self.assertLessEqual(qp, STOP_QP)
            self.assertEqual(planner.stage, "target_reached")
            with self.assertRaises(Unverified):
                planner.plan(*pair(replace(after, sample_id="resume")))


if __name__ == "__main__":
    unittest.main()
