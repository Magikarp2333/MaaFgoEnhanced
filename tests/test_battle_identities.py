"""Offline instance tracking, including the bundled JP HUD and CN badge."""
from dataclasses import replace
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from battle.core.enums import CardColor, Scene
from battle.core.models import (ActorBinding, BattleAction, BattlePlan, BattleState, CommandCard,
                                Confidence, FormationSlot, InitialFormation, NpCard, OrderChangeAction,
                                RetireAction, ServantState, SkillState, TurnPlan)
from battle.core.policy import StrategyProfile
from battle.runtime.identity import IdentityConflict, support_badges
from battle.runtime.runtime import AutoBattleRuntime
from battle_editor.validation import validate_battle


PAIR = ("100100", "100100", "100300", "100400", "100500", "100600")
BENCH = ("100100", "100200", "100300", "100100", "100500", "100600")
MAIN = BattleState(Scene.MAIN_BATTLE, Confidence(1), (), (), ())
COMMAND = replace(MAIN, scene=Scene.COMMAND_SELECTION)
BLANK = np.zeros((720, 1280, 3), np.uint8)
DEPARTURE = RetireAction(1, ActorBinding(0, BENCH[0]))


def runtime(roster=PAIR, support=None, plan=None):
    formation = None
    if support is not None:
        slots = tuple(FormationSlot(i, "identified", sid, is_support=i == support)
                      for i, sid in enumerate(roster, 1))
        formation = InitialFormation(slots, 1, "test", 1, "test", 1, calibration_id="verified")
    ctx = NS(tasker=NS(stopping=False),
             get_node_data=lambda _node: {"attach": {"loaded_resource_package": "cn"}})
    rt = AutoBattleRuntime(ctx, Mock(), NS(plan=plan), StrategyProfile(),
                           roster_servant_ids=roster, initial_formation=formation)
    rt.executor = Mock()
    rt._observation_image = BLANK
    return rt


def badge(slot, main=False):
    frame = BLANK.copy()
    art = cv2.imdecode(np.fromfile(ROOT / "assets/resource/cn/image/battle/助战标记.png",
                                   dtype=np.uint8), cv2.IMREAD_COLOR)
    if main:
        x = 198 + 318 * (slot - 1)
        frame[390:414, x:x + 84] = art
    else:
        x = 436 + 230 * (slot - 1)
        frame[115:133, x:x + 63] = cv2.resize(art, (63, 18), interpolation=cv2.INTER_AREA)
    return frame


def observe(rt, frame, state=COMMAND):
    rt._observation_image = frame
    return rt._track_identities(state)


class BattleIdentityTests(unittest.TestCase):
    def test_guest_front_requires_three_distinct_allies_and_three_live_badges(self):
        roster = ("305500", "1101900", "2301000", None, None, None)
        all_badges = badge(1, True) | badge(2, True) | badge(3, True)
        for from_party in (False, True):
            rt = runtime(roster)
            if from_party:
                slots = tuple(FormationSlot(i, "identified" if sid else "empty", sid, is_support=bool(sid))
                              for i, sid in enumerate(roster, 1))
                rt.initial_formation = InitialFormation(slots, 1, "test", 1, "test", 1, calibration_id="verified")
                rt._verified_frontline = True
            snapshot = rt.identity_snapshot(observe(rt, all_badges, MAIN))
            self.assertIsNone(snapshot["supportSlot"])
            self.assertEqual([m["isSupport"] for m in snapshot["members"][:3]], [True] * 3)
            observe(rt, badge(2) | badge(3))
            observe(rt, BLANK)
            with self.assertRaisesRegex(IdentityConflict, "card_role_conflict"):
                own = CommandCard(1, CardColor.ARTS, 2, Confidence(1), Confidence(.91),
                                  owner_servant_id=roster[1], owner_is_support=False)
                observe(rt, BLANK, replace(COMMAND, cards=(own,)))
        for rt in (runtime(roster, plan=BattlePlan((TurnPlan(),))), runtime(BENCH, support=2),
                   runtime(PAIR[:3] + (None,)*3), runtime(BENCH), runtime((None,)*6)):
            with self.assertRaises(IdentityConflict):
                observe(rt, all_badges, MAIN)
        rt = runtime(roster)
        observe(rt, all_badges, MAIN)
        rt.roster_servant_ids = ("100100",) + roster[1:]
        with self.assertRaisesRegex(IdentityConflict, "guest_front_changed"):
            observe(rt, all_badges, MAIN)

    def test_missing_guest_portrait_is_checked_again_in_battle(self):
        roster = (None, "304700", "403400", None, None, None)
        slots = (FormationSlot(1, "unknown", is_support=True, reason="identity_score_or_margin_insufficient"),
                 FormationSlot(2, "identified", roster[1], is_support=True),
                 FormationSlot(3, "identified", roster[2], is_support=True),
                 *(FormationSlot(i, "empty", is_support=False, reason="restricted_slot_locked") for i in (4,5,6)))
        hud = badge(1, True) | badge(2, True) | badge(3, True)
        for sid in (None, "300400"):
            rt = runtime(roster)
            rt.initial_formation = InitialFormation(slots, 1, "test", 1, "test", 1, calibration_id="verified")
            rt.roster_servant_ids = (sid,) + roster[1:]
            result = rt.identity_snapshot(observe(rt, hud, MAIN))
            self.assertTrue(rt._identities.guest_front)
            self.assertEqual(result["members"][0]["servantId"], sid)
            if not sid:
                self.assertIsNone(result["members"][0]["memberId"])
                self.assertEqual(result["members"][0]["status"], "unknown")
                rt.roster_servant_ids = ("300400",) + roster[1:]
                self.assertEqual(rt.identity_snapshot(observe(rt, hud, MAIN))["members"][0]["servantId"], "300400")
        with self.assertRaises(IdentityConflict):
            observe(runtime((None, None, "403400", None, None, None)), hud, MAIN)
        for occupied in ((1, 2, 3), (1, 2)):
            rt = runtime((None,) * 6)
            rt.ctx.run_recognition = Mock()
            with patch("battle.runtime.runtime.perception.occupied_frontline_slots", return_value=occupied):
                if len(occupied) == 3:
                    snapshot = rt.identity_snapshot(observe(rt, hud, MAIN))
                    self.assertTrue(all(m["memberId"] is None for m in snapshot["members"]))
                    self.assertIsNone(snapshot["supportSlot"])
                else:
                    with self.assertRaises(IdentityConflict):
                        observe(rt, hud, MAIN)

    def test_jp_hud_fixture_and_animation(self):
        for filename, expected in (("jp_support_hud", (2,)), ("jp_np_animation_no_hud", ())):
            frame = BLANK.copy()
            path = ROOT / "tests/fixtures/battle_frontline" / f"{filename}_20261031.png"
            frame[385:545, :954] = cv2.imread(str(path))
            self.assertEqual(support_badges(frame, "JP", MAIN.scene), expected)
            self.assertEqual(support_badges(frame, "JP", COMMAND.scene), ())

    def test_positive_hud_or_np_badge_survives_hidden_frames_and_is_battle_local(self):
        for state, source in ((MAIN, "hud_badge"), (COMMAND, "np_badge")):
            for slot in (1, 2):
                rt = runtime()
                self.assertIsNone(rt._duplicate_support_slot())
                observe(rt, badge(slot, main=state is MAIN), state)
                self.assertEqual(rt._duplicate_support_slot(), slot)
                before = rt.identity_snapshot(state)
                observe(rt, BLANK)
                self.assertEqual(rt._duplicate_support_slot(), slot)
                after = json.loads(json.dumps(rt.identity_snapshot(COMMAND)))
                self.assertEqual(before["members"], after["members"])
                support, own = after["members"][slot - 1], after["members"][2 - slot]
                self.assertNotEqual(own["memberId"], support["memberId"])
                self.assertEqual(support["roleSource"], source)
                self.assertIs(support["isSupport"], True)
                self.assertIs(own["isSupport"], False)
                fresh = runtime().identity_snapshot(COMMAND)
                self.assertNotEqual(fresh["battleId"], after["battleId"])
                self.assertIsNone(fresh["supportSlot"])
                self.assertIsNone(fresh["members"][slot - 1]["isSupport"])

    def test_same_frame_composer_retry_passes_only_explicit_np_badge(self):
        rt = runtime()
        uncertain = replace(COMMAND, cards=(CommandCard(1, CardColor.ARTS, None, Confidence(1)),))
        args = {"frontline_servant_ids": PAIR[:3]}
        frame = badge(2)
        with patch("battle.runtime.runtime.perception.build", return_value=COMMAND) as build:
            rt._confirm_fusion(BLANK, uncertain, args)
            build.assert_not_called()
            rt._confirm_fusion(frame, uncertain, args)
            build.assert_called_once_with(rt.ctx, frame, **args, support_slot=2)
            self.assertNotIn("support_slot", args)
            rt.controller.post_screencap.assert_not_called()

    def test_card_binding_requires_this_frame_owner_evidence(self):
        rt = runtime(support=1)
        own = CommandCard(1, CardColor.ARTS, 2, Confidence(1), Confidence(.91),
                          owner_servant_id=PAIR[1], owner_is_support=False)
        np_card = NpCard(1, Confidence(.98), owner_servant_id=PAIR[0], owner_confidence=Confidence(.9))
        state = replace(COMMAND, cards=(own, replace(own, ui_slot=2, owner_slot=None),
                                        replace(own, ui_slot=3, owner_confidence=Confidence(.2))),
                        np_cards=(np_card,))
        snapshot = rt.identity_snapshot(observe(rt, BLANK, state))
        self.assertEqual([row["memberId"] for row in snapshot["faceCards"]],
                         [snapshot["members"][1]["memberId"], None, None])
        self.assertEqual(snapshot["npCards"][0]["memberId"], snapshot["members"][0]["memberId"])
        self.assertEqual(rt.identity_snapshot(MAIN)["faceCards"], [])
        self.assertEqual(rt.identity_snapshot(MAIN)["npCards"], [])
        with self.assertRaises(IdentityConflict) as exc:
            observe(rt, BLANK, replace(state, cards=(replace(own, owner_is_support=True),)))
        conflict = exc.exception.state
        self.assertIn("identity:card_role_conflict", conflict.unknown_fields)
        self.assertIsNone(rt.identity_snapshot(conflict)["npCards"][0]["memberId"])

    def test_badge_without_a_member_is_current_frame_evidence_only(self):
        rt = runtime((None,) * 6)
        frame = observe(rt, badge(2))
        snapshot = rt.identity_snapshot(frame)
        self.assertEqual(snapshot["supportBadgeSlots"], [2])
        self.assertIsNone(snapshot["supportSlot"])
        rt.roster_servant_ids = PAIR
        observe(rt, BLANK, MAIN)
        self.assertIsNone(rt._duplicate_support_slot())
        self.assertEqual(rt.identity_snapshot(MAIN)["supportBadgeSlots"], [])

    def test_np_identity_disagreement_is_not_used_for_the_duplicate_pair(self):
        rt = runtime()
        np_card = NpCard(1, Confidence(.95), owner_servant_id=PAIR[2], owner_confidence=Confidence(.98))
        with self.assertRaisesRegex(IdentityConflict, "card_owner_conflict"):
            observe(rt, badge(1), replace(COMMAND, np_cards=(np_card,)))
        self.assertIsNone(rt._duplicate_support_slot())

    def test_unverified_unique_free_battle_keeps_hand_without_stale_identity(self):
        card = CommandCard(1, CardColor.ARTS, 1, Confidence(1), Confidence(.95), owner_servant_id="504500")
        hand = replace(COMMAND, cards=(card,))
        rt = runtime(BENCH)
        snapshot = rt.identity_snapshot(observe(rt, BLANK, hand))
        self.assertIsNone(snapshot["members"][0]["memberId"])
        self.assertIsNone(snapshot["faceCards"][0]["memberId"])
        for strict in (runtime(BENCH, support=4), runtime(BENCH, plan=BattlePlan((TurnPlan(),)))):
            with self.assertRaisesRegex(IdentityConflict, "card_owner_conflict"):
                observe(strict, BLANK, hand)

    def test_conflict_stops_execution_and_retains_reason(self):
        with self.assertRaisesRegex(IdentityConflict, "multiple_support_badges"):
            observe(runtime(), badge(1, main=True) | badge(2, main=True), MAIN)
        for frame, reason in ((badge(2), "support_slot_conflict"),
                              (badge(1) | badge(2), "multiple_support_badges")):
            rt = runtime(support=1)
            rt._observe = Mock(side_effect=lambda **_: observe(rt, frame))
            self.assertEqual(rt.run().reason, "identity:" + reason)
            self.assertEqual(rt.identity_snapshot(COMMAND)["conflict"], reason)
            self.assertFalse(rt._actor_matches(ActorBinding(1, PAIR[1]), 2))
            self.assertIsNone(rt._duplicate_support_slot())
            self.assertFalse(rt.executor.mock_calls)

    def test_fusion_conflict_waits_for_new_frames_then_stops_without_pausing(self):
        rt = runtime(support=1)
        rt.ctx.run_task = Mock()
        rt.ctx.run_task.return_value.status.succeeded = True
        rt.controller.post_screencap.return_value.wait.return_value.get.return_value = BLANK
        issue = replace(COMMAND, unknown_fields=("card_fusion:np_slot_conflict",))
        with (patch("battle.runtime.runtime.perception.build", return_value=issue),
              patch("battle.runtime.progress.observe") as sample):
            def pending(**_):
                image, state = rt._confirm_fusion(BLANK, issue, {"support_slot": 1})
                return observe(rt, image, state)
            rt._observe = pending
            self.assertEqual(rt.run().reason, "identity:card_fusion:np_slot_conflict")
            self.assertEqual(rt.controller.post_screencap.call_count, 2)
            self.assertIs(sample.call_args.kwargs["allow_pause"], False)
            self.assertFalse(rt.executor.mock_calls)

    def test_stop_during_sampling_prevents_all_following_actions(self):
        for paused in (False, True):
            rt = runtime()
            rt._observe = Mock(return_value=MAIN)
            def stop(*_):
                rt.ctx.tasker.stopping = True
                return paused
            with patch("battle.runtime.progress.observe", side_effect=stop):
                self.assertEqual(rt.run().reason, "stopped")
            rt._observe.assert_called_once()
            self.assertFalse(rt.executor.mock_calls)

    def test_replacement_without_a_marker_invalidates_badge_and_initial_id(self):
        rt = runtime()
        observe(rt, badge(1))
        old = rt.identity_snapshot(COMMAND)["members"][0]
        rt.roster_servant_ids = ("100400", *PAIR[1:])
        observe(rt, BLANK, MAIN)
        snapshot = rt.identity_snapshot(MAIN)
        self.assertIsNone(snapshot["supportSlot"])
        self.assertNotEqual(snapshot["members"][0]["memberId"], old["memberId"])
        self.assertIsNone(snapshot["members"][0]["initialSlot"])
        self.assertFalse(rt._actor_matches(ActorBinding(0, PAIR[0]), 1))

    def test_support_follows_instance_into_reserve_and_back_into_another_column(self):
        rt = runtime()
        observe(rt, badge(1))
        key = rt.identity_snapshot(COMMAND)["members"][0]["memberId"]
        rt._wait_until = rt._wait_order_change_settled = Mock(return_value=True)
        for front in (1, 3):
            swap = OrderChangeAction(front, 4)
            self.assertTrue(rt._execute_skills(BattleAction(None, (), order_change=swap)))
            observe(rt, BLANK, MAIN)
            snapshot = rt.identity_snapshot(MAIN)
            column = 4 if front == 1 else 3
            self.assertEqual(snapshot["members"][column - 1]["memberId"], key)
            self.assertEqual(snapshot["supportSlot"], None if front == 1 else 3)
        self.assertEqual(rt._duplicate_support_slot(), 3)

    def test_same_id_swap_requires_confirmed_incoming_badge(self):
        for support, frame, expected in ((1, BLANK, False), (4, BLANK, False), (4, badge(1, True), True)):
            rt = runtime(BENCH, support)
            rt._wait_until = rt._wait_order_change_settled = Mock(return_value=True)
            rt._confirm_planned_swap = Mock(return_value=True)
            rt._skill_frontline_observation = (None, frame)
            swap = OrderChangeAction(1, 4)
            self.assertEqual(rt._execute_skills(BattleAction(None, (), order_change=swap)), expected)
            self.assertEqual(rt._member_order[0], 3 if expected else 0)
            if support == 1:
                rt.executor.order_change.assert_not_called()

    def test_same_id_retirement_requires_verified_roles_and_fresh_portrait_and_badge(self):
        plan = BattlePlan((TurnPlan(skill_sequence=(DEPARTURE,)),))
        for support, score, positive, expected in ((None, 1, True, False), (1, 1, True, False),
                                                    (4, 1, False, False), (4, .1, True, False),
                                                    (4, .99, True, True)):
            rt = runtime(BENCH, support, plan)
            old = rt.identity_snapshot(MAIN)["members"][0]["memberId"]
            if support == 4:
                observe(rt, badge(1, True), MAIN)
                self.assertEqual(rt.identity_snapshot(MAIN)["pendingReplacement"], 1)
            rt._observation_image = badge(1, True) if positive else BLANK
            rt._wait_order_change_settled = Mock(side_effect=(True, False))
            servant = ServantState(1, (SkillState(True, Confidence(1)),) * 3, Confidence(score), BENCH[0])
            rt._observe = Mock(return_value=replace(MAIN, servants=(servant,)))
            self.assertEqual(rt._execute_retirement(DEPARTURE), expected)
            self.assertFalse(rt.executor.mock_calls)
            if expected:
                snapshot = rt.identity_snapshot(MAIN)
                self.assertEqual(snapshot["members"][0]["initialSlot"], 3)
                self.assertEqual(snapshot["members"][-1]["memberId"], old)
                self.assertEqual(snapshot["members"][-1]["status"], "retired")
                self.assertIsNone(snapshot["members"][-1]["currentSlot"])
                self.assertFalse(rt._actor_matches(DEPARTURE.actor, 1))
            else:
                self.assertEqual(rt._member_order, list(range(6)))

    def test_editor_only_accepts_explicit_own_to_friend_replacement(self):
        for support in (None, 0, 3):
            team = [{"svtId": int(sid), "supportType": "friend" if i == support else "none"}
                    for i, sid in enumerate(BENCH)]
            result = validate_battle({"team": {"onFieldSvts": team[:3], "backupSvts": team[3:]},
                                      "actions": [{"type": "retire", "svt": 0,
                                                   "actor": {"initialSlot": 0, "svtId": int(BENCH[0])}},
                                                  {"type": "attack"}]})
            codes = {item["code"] for item in result["issues"]}
            self.assertEqual(result["valid"], support == 3, result)
            self.assertIn("requires_support_badge" if support == 3 else "ambiguous_retirement_replacement", codes)


if __name__ == "__main__":
    unittest.main()
