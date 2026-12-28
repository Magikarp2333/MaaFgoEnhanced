"""Issue 028: never substitute a face for an explicitly ordered NP."""
import copy
from dataclasses import replace
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from battle.core.decider import RuleDecider
from battle.core.enums import CardColor, PrimitiveKind, Scene
from battle.core.models import (BattleAction, BattlePlan, BattleState, CardPick, CommandCard,
                                Confidence, FormationSlot, InitialFormation, NpCard, PlannedCard, TurnPlan)
from battle.core.policy import StrategyProfile
from battle.data.chaldea_converter import convert_chaldea_actions_to_battle_plan
from battle.perception import perception
from battle.perception.composed_card import ComposedCardDetection
from battle.runtime.runtime import AutoBattleRuntime
from battle_editor.validation import validate_battle


ROSTER = ("504600", "704700", "3300200", "505200", "2800900", "1100100")
ATTACK = {"type": "attack", "attacks": [{"svt": i, "isTD": True, "card": -1} for i in (0, 1)]}
RETIRE = {"type": "retire", "svt": 0, "actor": {"initialSlot": 0, "svtId": 504600}}
NP, FACE = PrimitiveKind.SELECT_NP, PrimitiveKind.SELECT_CARD
CONF = Confidence(.94, "composed_card")


def share(actions, roster=ROSTER):
    members = [{"svtId": int(sid)} if sid else None for sid in roster]
    return {"team": {"onFieldSvts": members[:3], "backupSvts": members[3:]}, "actions": actions}


class PreflightTests(unittest.TestCase):
    def warnings(self, data):
        old = copy.deepcopy(data)
        report = validate_battle(data)
        self.assertTrue(report["valid"], report["issues"])
        self.assertEqual(data, old)
        return [row for row in report["issues"] if row["code"] == "missing_np_retirement"]

    def test_missing_marker_is_actionable_and_bound_to_initial_member_after_swap(self):
        roster = (ROSTER[3], *ROSTER[1:3], ROSTER[0], *ROSTER[4:])
        data = share([{"type": "skill", "skill": 2}, ATTACK, ATTACK], roster)
        data["team"]["mysticCode"] = {"mysticCodeId": 210}
        data["delegate"] = {"replaceMemberIndexes": [[0, 0]]}
        warning, = self.warnings(data)
        self.assertEqual((warning["path"], warning["severity"]), ("actions[1].attacks[0]", "warning"))
        for field in ("retire", "initialSlot=3", "svtId=504600", "svt=0"):
            self.assertIn(field, warning["message"])
        data["actions"].insert(2, {**RETIRE, "actor": {**RETIRE["actor"], "initialSlot": 3}})
        self.assertEqual(self.warnings(data), [])

    def test_no_warning_for_marker_final_turn_no_reserve_or_only_another_np(self):
        for data in (share([ATTACK, RETIRE, ATTACK]), share([ATTACK]),
                     share([ATTACK, ATTACK], (*ROSTER[:3], None, None, None)),
                     share([{"type": "attack", "attacks": ATTACK["attacks"][1:]}, ATTACK])):
            self.assertEqual(self.warnings(data), [])

    def test_declaration_after_first_skill_does_not_protect_that_skill(self):
        data = share([ATTACK, {"type": "skill", "svt": 0, "skill": 0}, RETIRE, ATTACK])
        self.assertEqual(len(self.warnings(data)), 1)

    def test_extra_turns_require_their_own_markers_and_leave_main_plan_intact(self):
        first = {**ATTACK, "maaExtraTurns": [{"actions": [ATTACK]}, {"actions": [ATTACK]}]}
        data = share([first, RETIRE, ATTACK])
        warnings = self.warnings(data)
        self.assertEqual(len(warnings), 2)
        self.assertTrue(all("额外回合" in w["message"] for w in warnings))
        first["maaExtraTurns"][0]["actions"].insert(0, RETIRE)
        self.assertEqual(self.warnings(data), [])

    def test_editor_import_and_mcp_preview_expose_warning_without_launch(self):
        import project_mcp as api
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "options").mkdir()
            shutil.copy2(ROOT / "assets/options/Chaldea导入手动输入.json", root / "options")
            runner = api.NativeRunner(root, "dummy", "memory")
            runner.launch = Mock()
            runner.status = Mock(return_value={"status": "idle"})
            backend = api.Backend(root, runner)
            backend._catalog = api.build_initial_catalog(ROOT)
            for middle in ([], [RETIRE]):
                data = share([ATTACK, *middle, ATTACK])
                record = backend.call("create_project", {"name": f"test{len(middle)}", "data": data})
                imported = backend.call("import_chaldea", {"source": record["name"]})
                self.assertEqual(imported["data"], data)
                preview = backend.call("preview_job", {"kind": "battle", "name": record["name"], "hash": record["hash"]})
                self.assertTrue(preview["canStart"])
                for result in (imported, preview):
                    warnings = [row for row in result["validation"]["issues"] if row["code"] == "missing_np_retirement"]
                    self.assertEqual(len(warnings), 0 if middle else 1)
            runner.launch.assert_not_called()

    def test_sacrifice_warning_accepts_another_member_retiring(self):
        roster = ("504400", *ROSTER[1:])
        data = share([ATTACK, ATTACK], roster)
        self.assertEqual(len(self.warnings(data)), 1)
        data["actions"].insert(1, {"type": "retire", "svt": 1, "actor": {"initialSlot": 1, "svtId": 704700}})
        self.assertEqual(self.warnings(data), [])


class FixedOrderTests(unittest.TestCase):
    def setUp(self):
        self.first, self.second = (NpCard(i, CONF, owner_servant_id=sid, owner_confidence=CONF)
                                   for i, sid in enumerate(ROSTER[:2], 1))
        self.plan = convert_chaldea_actions_to_battle_plan([ATTACK])
        self.frame = object()
        self.faces = tuple(CommandCard(i, CardColor.BUSTER, 2, CONF) for i in range(1, 6))

    def execute(self, cards, *, plan=None, faces=None, action=None, formation=None):
        ctx = NS(tasker=NS(stopping=False), run_recognition=Mock(return_value=NS(hit=False)))
        runtime = AutoBattleRuntime(ctx, Mock(), RuleDecider(plan=plan or self.plan),
                                    StrategyProfile(), roster_servant_ids=ROSTER, initial_formation=formation)
        hand = BattleState(Scene.COMMAND_SELECTION, Confidence(1), faces or self.faces, cards, ())
        runtime._observation_image = self.frame
        runtime._observe = Mock(side_effect=[hand, BattleState(Scene.VICTORY, Confidence(1), (), (), ())])
        runtime._wait_turn_settled = Mock(return_value=True)
        runtime._post_attack_returned_to_map = False
        runtime._execute_selection = Mock(return_value=True)
        if action:
            runtime._decide = Mock(return_value=action)
        result = runtime.run()
        if not result.ok:
            runtime._execute_selection.assert_not_called()
            runtime._wait_turn_settled.assert_not_called()
        return result, runtime

    def test_crane_stale_roster_expands_only_missing_slot_without_claiming_replacement(self):
        reader = Mock()
        reader.detect_np.return_value = (
            ComposedCardDetection(1, 1, "505200", score=.936, visual_present=True),
            ComposedCardDetection(2, 2, "704700", score=.91, visual_present=True),
        )
        faces = (replace(self.faces[0], confidence=Confidence(.1)), *self.faces[1:])
        with patch.object(perception.ComposedCardRecognizer, "for_context", return_value=reader):
            result, runtime = self.execute((self.second,), faces=faces)
        self.assertEqual(result.reason, "planned_np_identity_mismatch")
        reader.detect_np.assert_called_once_with(self.frame, (None, *ROSTER[1:3]), candidate_servant_ids=ROSTER)
        runtime.ctx.run_recognition.assert_called_once_with("战斗_宝具卡1_封印", self.frame)
        self.assertEqual(runtime.roster_servant_ids, ROSTER)

    def test_missing_sealed_uncertain_or_unidentified_np_stops_both_plan_formats(self):
        for plan in (self.plan, BattlePlan((TurnPlan(np_order=(1, 2)),))):
            for first in (None, replace(self.first, available=False), replace(self.first, confidence=Confidence(.79)),
                          replace(self.first, owner_confidence=Confidence(.70, "composed_card")),
                          replace(self.first, owner_servant_id=None)):
                with self.subTest(first=first), patch.object(perception, "recheck_np_owners", return_value=()):
                    result, _ = self.execute((first, self.second) if first else (self.second,), plan=plan)
                    self.assertEqual(result.reason, "planned_np_unconfirmed")

    def test_low_score_rechecks_latest_whole_frame_including_second_np_seal(self):
        run = AutoBattleRuntime(NS(tasker=NS(stopping=False)), Mock(), RuleDecider(plan=self.plan),
                                StrategyProfile(), roster_servant_ids=ROSTER)
        hand = BattleState(Scene.COMMAND_SELECTION, Confidence(1), self.faces,
                           (replace(self.first, confidence=Confidence(.79)), self.second), ())
        latest = replace(hand, np_cards=(self.first, replace(self.second, available=False)))
        with patch.object(perception, "build", return_value=latest), patch("battle.runtime.runtime.time.sleep"), \
                patch("battle.runtime.runtime.time.monotonic", side_effect=[0, 1]):
            _, result = run._wait_planned_np(self.frame, hand, {}, {1, 2}, 1)
        self.assertIs(result, latest)
        run.controller.post_screencap.assert_called_once()
        with patch.object(perception, "recheck_np_owners", return_value=()):
            self.assertEqual(self.execute(result.np_cards)[0].reason, "planned_np_unconfirmed")

    def test_confirmed_np_order_including_face_placeholder_and_unrelated_weak_face(self):
        turn = TurnPlan(card_sequence=(PlannedCard(NP, 2), PlannedCard(FACE, 0), PlannedCard(NP, 1)))
        faces = (replace(self.faces[0], confidence=Confidence(.1)), *self.faces[1:])
        result, run = self.execute((self.first, self.second), plan=BattlePlan((turn,)), faces=faces)
        self.assertTrue(result.ok)
        picks = run._execute_selection.call_args.args[0].picks
        self.assertEqual((picks[0], picks[2]), (CardPick(NP, 2), CardPick(NP, 1)))

    def test_order_mismatch_stops_even_when_both_nps_are_present(self):
        action = BattleAction(None, (CardPick(NP, 2), CardPick(NP, 1), CardPick(FACE, 1)))
        result, _ = self.execute((self.first, self.second), action=action)
        self.assertEqual(result.reason, "planned_np_order_mismatch")

    def test_legacy_auto_fill_requires_confirmed_unavailability_not_absence(self):
        automatic = PlannedCard(FACE, 0)
        single = PlannedCard(NP, 1)
        sealed = replace(self.first, available=False, blocked_reason="sealed_or_cannot_act")
        mixed = BattlePlan((TurnPlan(card_sequence=(automatic, single)),))
        with patch.object(perception, "recheck_np_owners", return_value=()):
            self.assertTrue(self.execute((sealed,), plan=mixed)[0].ok)
            wrong = replace(sealed, owner_servant_id="505200")
            self.assertEqual(self.execute((wrong,), plan=mixed)[0].reason, "planned_np_identity_mismatch")
            unknown = replace(sealed, owner_servant_id=None)
            self.assertEqual(self.execute((unknown,), plan=mixed)[0].reason, "planned_np_unconfirmed")
            self.assertEqual(self.execute((), plan=mixed)[0].reason, "planned_np_unconfirmed")
            self.assertEqual(self.execute((sealed,), plan=BattlePlan((TurnPlan(np_order=(1,)),)))[0].reason,
                             "planned_np_unconfirmed")

    def test_auto_fill_reviews_only_the_confirmed_owned_np_after_face_replacement(self):
        plan = convert_chaldea_actions_to_battle_plan([{
            "type": "attack", "attacks": [{"isAuto": True}, ATTACK["attacks"][0]],
        }])
        slots = tuple(FormationSlot(i, "identified", sid, is_support=i == 2)
                      for i, sid in enumerate(ROSTER, 1))
        own = InitialFormation(slots, 1, "test", 1, "now", 1, calibration_id="verified")
        support = replace(own, slots=tuple(replace(s, is_support=s.slot == 1) for s in slots))
        sealed = replace(self.first, available=False, blocked_reason="sealed_or_cannot_act")
        for member, card, expected in ((own, sealed, {int(ROSTER[0])}), (own, self.first, set()),
                                       (support, sealed, set()), (None, sealed, set())):
            with self.subTest(support=member is support, snapshot=member is not None, available=card.available):
                result, run = self.execute((card,), plan=plan, formation=member)
                self.assertTrue(result.ok, result.reason)
                picks = run._execute_selection.call_args.args[0].picks
                self.assertEqual([pick.kind for pick in picks], [FACE, NP if card.available else FACE, FACE])
                self.assertEqual(run.formation_review_ids, expected)

        bound = convert_chaldea_actions_to_battle_plan([{
            "type": "attack", "attacks": [{"isAuto": True}, {**ATTACK["attacks"][0], "actor": RETIRE["actor"]}],
        }])
        with patch.object(perception, "recheck_np_owners", return_value=()):
            for request, cards, reason in (
                (plan, (), "planned_np_unconfirmed"),
                (plan, (replace(sealed, owner_confidence=Confidence(.70, "composed_card")),), "planned_np_unconfirmed"),
                (plan, (replace(sealed, owner_servant_id=ROSTER[1]),), "planned_np_identity_mismatch"),
                (bound, (sealed,), "planned_np_unconfirmed"),
                (self.plan, (sealed, self.second), "planned_np_unconfirmed"),
            ):
                result, run = self.execute(cards, plan=request, formation=own)
                self.assertEqual(result.reason, reason)
                self.assertFalse(run.formation_review_ids)

    def test_wildcard_and_tactical_override_keep_their_own_fill_policy(self):
        wildcard = TurnPlan(card_sequence=(PlannedCard(NP, 0),))
        result, run = self.execute((), plan=BattlePlan((wildcard,)))
        self.assertTrue(result.ok)
        self.assertTrue(all(p.kind is FACE for p in run._execute_selection.call_args.args[0].picks))
        run.decider = RuleDecider(plan=self.plan)
        run._turn_index = 0
        run._tactical = NS(directive={"cards": [{"slots": []}]}, override=False)
        self.assertEqual(run._fixed_np_positions(), {})


if __name__ == "__main__":
    unittest.main()
