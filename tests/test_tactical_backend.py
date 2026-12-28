from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import hashlib
import json
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / x) for x in ("agent", "agent/custom", "tests")]
from test_battle_opening_hand import main, command, victory, runtime_for
from test_battle_extra_turn_runtime import replay, cards, skills
from battle.core.enums import PrimitiveKind as Kind
from battle.core.models import BattlePlan, TurnPlan, ServantSkillAction, CardPick, OrderChangeAction
from battle.core.grand import class_rows, outgoing_slot
from battle.core.tactics import candidates, choose, check_condition, validate_tactics
from battle.runtime.run_policy import load_policy, count_icons, RunPolicy
from battle.runtime.bond_stop_state import BondRotation
from battle.perception.formation_filters import matches_cells
from battle.execution.command_spell import cast
from battle.data.chaldea_converter import convert_chaldea_actions_to_battle_plan
from battle_editor.bbc_import import _converter
from battle_editor.validation import validate_battle


def fixture():
    return json.loads((ROOT / "tests/fixtures/bbc/爱尔奎特_光狐_光狐.json").read_text("utf-8-sig"))


def condition(**kw):
    default = dict(numbers={}, statuses={}, ready={}, pool=())
    return check_condition(kw.pop("cond"), **{**default, **kw})


def pool():
    return tuple(candidates(command(), (1, 2, 3, 4, 5, 6)))


class TacticsTests(unittest.TestCase):
    def test_exclusion_requires_positive_evidence_and_keeps_independent_rules(self):
        faces = [c for c in pool() if not c.np]
        partial = [replace(c, slot=n, member=n) for c, n in zip(faces, (None, 1, 1, 2, 2))]
        row = {"slots": [[{}], [{}], [{}]], "exclude": [{"member": 2}]}
        self.assertFalse(choose(partial, [row]))
        self.assertIsNone(condition(cond={"cards": [row], "invert": True}, pool=partial))
        self.assertTrue(choose(partial, [{"slots": row["slots"]}]))
        partial[-1] = replace(partial[-1], slot=3, member=3)
        self.assertNotIn(partial[0].pick, choose(partial, [row]))
        self.assertEqual(len(choose(partial, [row])), 3)

    def test_uncertain_np_never_becomes_an_inverted_success(self):
        faces = [c for c in pool() if not c.np]
        row = {"slots": [[{"kind": "np", "slot": 3}], [{}], [{}]]}
        for inverted in (False, True):
            cond = {"cards": [row], "invert": inverted}
            self.assertIsNone(condition(cond=cond, ready={(3, "card"): None}, pool=faces))
            self.assertEqual(condition(cond=cond, ready={(3, "card"): False}, pool=faces), inverted)
            self.assertEqual(condition(cond=cond, ready={(2, "card"): None}, pool=faces), inverted)
            third = replace(next(c for c in pool() if c.np), slot=3, member=3)
            self.assertEqual(condition(cond=cond, ready={(3, "card"): True}, pool=faces+[third]), not inverted)

    def test_preview_glare_blocks_both_branches_even_with_conflicting_np_candidate(self):
        from battle.runtime.tactical import TacticalRun
        hand = replace(command(), unknown_fields=("np[2].presence:glare",))
        row = {"slots": [[{"kind": "np", "slot": 2}], [{}], [{}]]}
        for invert in (True, False):
            runtime = Mock()
            runtime.ctx.tasker.stopping = False
            runtime._member_order = list(range(6))
            runtime._skill_frontline_observation = (None, None)
            runtime._observe.side_effect = [hand, main()]
            run = TacticalRun(runtime, {})
            with patch("battle.perception.tactical.enrich", return_value=hand), \
                 patch("battle.perception.tactical.main_evidence", return_value=({}, {})):
                with self.assertRaisesRegex(ValueError, "读数不确定"):
                    run._test(main(), {"cards": [row], "invert": invert})
            runtime.ctx.run_task.assert_called_once_with("战斗_选卡返回主界面")

    def test_restrictions_can_only_reduce_budgets_in_local_order(self):
        from battle.runtime.run_policy import restrict_policy
        local = {"refills": {"gold": 4, "silver": 2, "colorful": 1}}
        for requested in ({"colorful": 1, "gold": 2}, {"colorful": 0, "gold": 1}):
            effective = restrict_policy(local, {"refills": requested}, "unused")
            self.assertEqual(list(effective["refills"]), ["gold", "colorful"])
            self.assertEqual(effective["refills"], requested)
        self.assertEqual(restrict_policy(local, {"refills": {}}, "unused")["refills"], {})
        with self.assertRaises(ValueError):
            restrict_policy({"refills": {"gold": 1}}, {"refills": {"colorful": 1}}, "unused")

    def test_active_budget_only_grants_selected_slots_with_known_targets(self):
        policy = RunPolicy(flame_limits={2: 2, 3: 0})
        self.assertEqual(policy.allowed_flame_slots((1, 2, 3)), ())
        policy.flame_targets = {123: 12}
        self.assertEqual(policy.allowed_flame_slots((1, 2, 3)), (2,))
        self.assertEqual(policy.allowed_flame_slots((1, 3)), ())
        policy.flame_limits = {}
        self.assertEqual(policy.allowed_flame_slots((2,)), ())

    def test_wave_not_advanced_until_actual_clear_and_early_clear_skips_steps(self):
        turns = tuple(TurnPlan(servant_skills=(ServantSkillAction(i, 1),)) for i in (1, 2, 3))
        plan = BattlePlan(turns, tactics={"waves": [2, 1]})
        r, events = replay(plan, 4, [(1, 2)] * 3 + [(2, 2)])
        self.assertTrue(r.run().ok)
        self.assertEqual([[s.servant_slot for s in ss] for _, ss, _ in skills(events)], [[1], [2], [], [3]])
        r, events = replay(plan, 2, [(1, 2), (2, 2)])
        self.assertTrue(r.run().ok)
        self.assertEqual([s[1][0].servant_slot for s in skills(events)], [1, 3])

    def test_unknown_or_reversed_wave_stops_before_skills(self):
        for waves in ([None], [(2, 3), (1, 3)], [(1, 2), (1, 3)]):
            plan = BattlePlan((TurnPlan(), TurnPlan()), tactics={"waves": [1, 1]})
            r, events = replay(plan, len(waves), waves)
            self.assertFalse(r.run().ok)
            self.assertEqual(len(cards(events)), len(waves) - 1)

    def test_wave_skip_never_assumes_a_planned_swap_occurred(self):
        plan = BattlePlan((TurnPlan(), TurnPlan(order_change=OrderChangeAction(1, 4)), TurnPlan()),
                          tactics={"waves": [2, 1]})
        r, events = replay(plan, 2, [(1, 2), (2, 2)])
        self.assertIn("换人", r.run().reason)
        self.assertEqual(len(cards(events)), 1)

    def test_zero_cards_on_remaining_member_does_not_swap_protected_member(self):
        hand = tuple(replace(c, slot=1, member=1) for c in pool() if not c.np)
        self.assertEqual(outgoing_slot(hand, {"main": 4, "second": 1}, (1, 2, 3, 4, 5, 6)), 2)

    def test_guard_reads_numbers_before_cast_or_stops(self):
        rule = {"when": {"np": [[1, ">=", 60]]}, "steps": [{"skill": 4}]}
        plan = BattlePlan((TurnPlan(),), tactics={"turns": [{"blocks": [rule]}]})
        for evidence, cast_count, expected in (({1: 61}, 1, True), ({1: 59}, 0, True), ({}, 0, False)):
            frames = [main()] + [main()]*cast_count + [command(), victory()]
            r, events = runtime_for(frames, plan=plan, enabled=False)
            r._observation_image = object()
            with patch("battle.perception.tactical.main_evidence", return_value=(evidence, {})), \
                 patch("battle.perception.perception.read_skill_cooldowns", return_value=main()):
                self.assertEqual(r.run().ok, expected)
            self.assertEqual(sum(len(row) for _, row, _ in skills(events)), cast_count)

    def test_extra_skill_runs_only_on_same_wave_with_fresh_cd(self):
        plan = BattlePlan((TurnPlan(), TurnPlan()), tactics={"waves": [1, 1], "extra": [
            {"blocks": [{"steps": [{"skill": 4}]}]}]})
        r, events = runtime_for([main(), command(), main(), main(), command(), main(), command(), victory()],
                                plan=plan, enabled=False)
        r._observation_image = object()
        r._confirm_wave = Mock(side_effect=[(1, 2), (1, 2), (2, 2)])
        with patch("battle.perception.perception.read_skill_cooldowns", return_value=main()):
            self.assertTrue(r.run().ok)
        self.assertEqual([s for _, ss, _ in skills(events) for s in ss], [ServantSkillAction(2, 1)])

    def test_wait_for_cards_then_return_to_battle(self):
        when = {"cards": [{"slots": [[{"member": 2, "color": "B"}], [{}], [{}]]}]}
        plan = BattlePlan((TurnPlan(servant_skills=(ServantSkillAction(2, 1),)),),
                          tactics={"turns": [{"wait": {"when": when, "limit": 1}}]})
        frames = [main(), command(ready=False), main(), command(ready=False),
                  main(), command(), main(), command(), victory()]
        r, events = runtime_for(frames, plan=plan, enabled=False)
        self.assertTrue(r.run().ok)
        self.assertEqual([len(s[1]) for s in skills(events)], [0, 1])
        self.assertEqual(sum(e[0] == "pipeline" for e in events), 2)
        self.assertTrue(all(p.kind == Kind.SELECT_CARD for p in cards(events)[0]))

    def test_bbc_start_end_opposite_and_star_units(self):
        data = fixture()
        row = {"card1": {"type": 1, "cards": ["2B"], "criticalStar": 10},
               "card2": {"type": 0, "cards": [2]}, "card3": {"type": 2, "cards": []}}
        raw = ["np", [1, "≥", 75], [0, "≥", 0], [1, "≤", 100],
               "state", [0, "有", "sleep"], [1, "无", "sleep"], [0, "无", "sleep"]]
        data.update(round1_turn0_skill=[1, ["Start", 0, [1], raw], [4, 1], ["End"], 2],
                    round1_turn0_condition=[row])
        share, _ = _converter().convert_bbc_document(data, root=ROOT)
        plan = convert_chaldea_actions_to_battle_plan(share["actions"], share["delegate"],
                                                      share["team"]["mysticCode"]["mysticCodeId"])
        blocks = plan.tactics["turns"][0]["blocks"]
        self.assertEqual([b["steps"][0]["skill"] for b in blocks], [1, 4, 2])
        cond = blocks[1]["when"]
        self.assertEqual(cond["cards"][0]["slots"][0][0]["minCrit"], 100)
        context = dict(cond=cond, pool=tuple(replace(c, crit=100) for c in pool()),
                       numbers={1: 75, 3: 100}, statuses={(2, "sleep"): False})
        self.assertFalse(condition(**context))
        self.assertIsNone(condition(**{**context, "numbers": {}}))
        self.assertTrue(condition(**{**context, "statuses": {(2, "sleep"): True}}))
        data["round1_turn0_skill"] = data["round1_turn0_skill"][:3]
        with self.assertRaisesRegex(ValueError, "End"):
            _converter().convert_bbc_document(data, root=ROOT)

    def test_nested_guards_keep_order_short_circuit_and_bound_depth(self):
        from battle.runtime.tactical import TacticalRun
        data = fixture()
        guard = ["Start", 1, []]
        data["round1_turn0_skill"] = [guard, [13, 1], guard, [13, 2], ["End"], [13, 3], ["End"]]
        share, _ = _converter().convert_bbc_document(data, root=ROOT)
        turn = share["delegate"]["maaTactics"]["turns"][0]
        validate_tactics({"turns": [turn]}, 1, None)
        for verdicts, expected in (([False], []), ([True, False], [1, 3]), ([True, True], [1, 2, 3])):
            r = Mock()
            r.ctx.tasker.stopping = False
            run = TacticalRun(r, {})
            run.directive = turn
            run._test = Mock(side_effect=[(ok, main()) for ok in verdicts])
            run._main = main
            run.prepare(main())
            self.assertEqual([c.args[0] for c in r._ensure_enemy_target.call_args_list], expected)
            self.assertEqual(run._test.call_count, len(verdicts))
        data["round1_turn0_skill"] = [guard] * 9 + [["End"]] * 9
        with self.assertRaisesRegex(ValueError, "8"):
            _converter().convert_bbc_document(data, root=ROOT)

    def test_card_backtracking_crit_code_and_all_classes(self):
        available = list(pool())
        available[0] = replace(available[0], crit=90, codes=("star",))
        first = {"slots": [[{"slot": 2, "minCrit": 100}], [{}], [{}]]}
        second = {"slots": [[{"slot": 2}], [{"code": "star", "maxCrit": 90}], [{"kind": "np", "member": 2}]]}
        picks = choose(available, [first, second])
        self.assertEqual(picks, (CardPick(Kind.SELECT_CARD, 2), CardPick(Kind.SELECT_CARD, 1),
                                 CardPick(Kind.SELECT_NP, 2)))
        self.assertFalse(choose(available, [dict(second, different=[True, False])]))
        for cls in "saber archer lancer caster rider assassin berserker extra".split():
            grand = {"class": cls, "main": 2, "second": 3}
            picked = choose(available, class_rows(grand), grand)
            self.assertEqual(len(set(picked)), 3)
            self.assertIn(CardPick(Kind.SELECT_NP, 2), picked)
        self.assertEqual(outgoing_slot(available, {"main": 4, "second": 1}), 2)

    def test_three_readiness_modes_missing_and_false(self):
        for mode in ("card", "number", "gauge"):
            cond = {"ready": [[2, mode, False]]}
            self.assertIsNone(condition(cond=cond))
            self.assertTrue(condition(cond=cond, ready={(2, mode): False}))

    def test_untrusted_invalid_commands_rejected(self):
        for step in ({"swap": [1, 2]}, {"skill": True}, {"spell": "revive", "target": 2},
                     {"target": 3}, {"skill": 5, "member": 1}, {"master": 3}, {"skill": 2, "command": "x"}):
            with self.assertRaises(ValueError):
                validate_tactics({"turns": [{"blocks": [{"steps": [step]}]}]}, 1, 210)
        with self.assertRaisesRegex(ValueError, "令咒"):
            cast(SimpleNamespace(ctx=SimpleNamespace(get_task_job=lambda: SimpleNamespace(job_id=0))),
                 "np", 2, main())
        bad = {"team": {"onFieldSvts": [{"svtId": 1}, None, None], "backupSvts": [None]*3},
               "actions": [{"type": "attack", "attacks": []}], "delegate": {"maaTactics": {"waves": [2]}}}
        self.assertFalse(validate_battle(bad)["valid"])

    def test_whole_assignment_swap(self):
        anchors = ["a", "b"]
        rules = [([("X", "any")], "a"), ([("Y", "any")], "b")]
        match = lambda name, pos, sub: {"X": "b", "Y": "a"}[name] == pos
        self.assertTrue(matches_cells(rules, anchors, True, match))
        self.assertFalse(matches_cells(rules, anchors, False, match))
        self.assertFalse(matches_cells(rules, anchors, True, lambda name, pos, sub: pos == "b"))

    def test_budget_locality_and_caps(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "config/Battle/test.json"
            source.parent.mkdir(parents=True)
            source.write_bytes(b"{}")
            config = root / "config/Tactics/projects/test.json"
            config.parent.mkdir(parents=True)
            config.write_text(json.dumps({"sha256": hashlib.sha256(b"{}").hexdigest(), "seals": 1,
                                          "refills": {"silver": 2, "blue": 0}}))
            param = {"chaldea_import_source": "test"}
            budget = load_policy(param, root)
            self.assertEqual(list(budget.apples), ["silver", "blue"])
            self.assertIsNone(load_policy({"chaldea_share": {"seals": 1}}, root))
            budget.reserve("seal", budget.seals)
            with self.assertRaises(ValueError):
                budget.reserve("seal", budget.seals)
            source.write_bytes(b'{"updated":true}')
            with self.assertRaisesRegex(ValueError, "周回期间"):
                budget.reserve("silver", 2)
            self.assertEqual(budget.spent["silver"], 0)
            with self.assertRaises(ValueError):
                load_policy(param, root)
        rotation = BondRotation({}, flame_slots=(2,), flame_goals={123: 12}, flame_limits={2: 1})
        self.assertTrue(rotation.can_feed(2, 123, 11))
        self.assertFalse(rotation.can_feed(2, 123, 12))
        self.assertFalse(rotation.can_feed(2, 456, 10))
        rotation.flame_used[2] = 1
        self.assertFalse(rotation.can_feed(2, 123, 10))

    def test_drop_count_once_per_battle_not_once_per_frame(self):
        image = np.zeros((720, 1280, 3), np.uint8)
        icon = np.random.default_rng(2).integers(0, 256, (36, 36, 3), dtype=np.uint8)
        for x in (300, 500):
            image[250:286, x:x+36] = icon
        count = count_icons(image, {"goal": icon})
        self.assertEqual(count, {"goal": 2})
        policy = RunPolicy(drop_goals={"goal": 3})
        policy.observe(count)
        policy.observe(count)
        self.assertFalse(policy.reached)
        policy.battle += 1
        policy.observe(count)
        self.assertTrue(policy.reached)
