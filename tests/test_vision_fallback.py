"""Synthetic frames, fake inference and real runtime entry points. No network or device."""
from dataclasses import replace
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from battle.core.enums import CardColor, PrimitiveKind, Scene
from battle.core.models import BattlePlan, BattleState, CommandCard, Confidence, NpCard, PlannedCard, TurnPlan
from battle.core.decider import RuleDecider
from battle.core.policy import StrategyProfile
from battle.runtime import runtime
from battle.vision import VisionConfig, VisionOrchestrator
from battle.vision.fallback import Fallback, configured
from battle.vision.provider import FakeVisionProvider, OpenAICompatibleVisionProvider
from battle.vision.parser import parse_observation, VisionParseError


def hand():
    cards = tuple(CommandCard(i, CardColor.BUSTER if i>1 else CardColor.UNKNOWN,
                              2, Confidence(1 if i>1 else 0)) for i in range(1,6))
    return BattleState(Scene.COMMAND_SELECTION, Confidence(1), cards,
                       (NpCard(1, Confidence(1), available=False),), (), unknown_fields=("card[1]",))


def response(**changes):
    return json.dumps(dict({"schema_version":1,"scene":"command_selection","confidence":.99,
                            "cards":[{"ui_slot":1,"color":"A","confidence":.98}]}, **changes))


class VisionFallbackTests(unittest.TestCase):
    def setUp(self):
        self.pixels = np.full((90,160,3), 125, np.uint8)
        self.provider = FakeVisionProvider(response())
        self.config = VisionConfig(enabled=True, max_calls_per_battle=2, max_calls_per_turn=1)
        self.log = Mock()
        self.bridge = Fallback(VisionOrchestrator(self.provider, self.config), self.log)
        self.read = Mock(return_value=(hand(), self.pixels))

    def assist(self, state=None, turn=0, stopped=False):
        return self.bridge.cards(state or hand(), self.pixels, ("1","2","3"), turn, lambda: stopped, self.read)

    def test_no_default_or_implicit_remote_and_no_key_in_file(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "config/Vision/fallback.json"
            path.parent.mkdir(parents=True)
            self.assertIsNone(configured(self.log, root))
            cfg = dict(enabled=True, model="fake", endpoint="http://127.0.0.1:5678/v1/chat/completions")
            for override in ({"enabled":False}, {"enabled":1}, {"api_key":"secret"}, {"timeout_s":90},
                             {"endpoint":"https://example.org/v1"}, {"provider":"other"}, {"min_confidence":.1},
                             {"endpoint":"http://example.org/v1", "allow_remote":True}):
                path.write_text(json.dumps(dict(cfg, **override)), "utf8")
                self.assertIsNone(configured(self.log, root))
            path.write_text(json.dumps(cfg), "utf8")
            self.assertIsInstance(configured(self.log, root), Fallback)
            self.assertNotIn("secret",str(self.log.call_args_list))

    def test_unknown_color_only_with_fresh_matching_cards(self):
        output = self.assist()
        self.assertIs(output.cards[0].color, CardColor.ARTS)
        self.assertEqual(output.cards[0].confidence.source, "vision")
        self.assertEqual(output.unknown_fields, ())
        self.assertEqual(output.np_cards, hand().np_cards)
        self.assertEqual(self.read.call_count, 2)
        self.assertEqual(self.provider.calls,1)
        self.assist(output)
        self.assertEqual(self.provider.calls,1)

    def test_runtime_skips_unnecessary_card_lookup(self):
        ctx = SimpleNamespace(tasker=SimpleNamespace(stopping=False), run_recognition=Mock(return_value=None))
        runner = runtime.AutoBattleRuntime(ctx, Mock(), RuleDecider(), StrategyProfile())
        runner._observation_image = self.pixels
        runner._observe = Mock(side_effect=[hand(), BattleState(Scene.VICTORY, Confidence(1), (), (), ())])
        runner._wait_turn_settled = Mock(return_value=True)
        runner._post_attack_returned_to_map = False
        runner._execute_selection = Mock(return_value=True)
        with patch("battle.vision.fallback.configured", return_value=self.bridge):
            self.assertTrue(runner.run().ok)
        self.assertEqual(runner._observe.call_count, 2)
        self.assertEqual(self.provider.calls, 0)
        runner._turn_index = 0
        runner.decider.plan = BattlePlan((TurnPlan(np_order=(1, 2, 3)),))
        unknown = replace(hand(), cards=tuple(replace(c, color=CardColor.UNKNOWN) for c in hand().cards))
        self.assertFalse(runner._needs_card_fallback(unknown))

    def test_planned_faces_need_help_only_if_the_plan_is_unresolved(self):
        runner = runtime.AutoBattleRuntime(Mock(), Mock(), RuleDecider(), StrategyProfile())
        runner._turn_index = 0
        runner._opening_hand_pending = False
        runner._tactical = None
        any_red = PlannedCard(PrimitiveKind.SELECT_CARD, 0, CardColor.BUSTER)
        second_red = replace(any_red, servant_slot=2)
        state = hand()
        state = replace(state, cards=tuple(replace(c, owner_slot=1) if c.ui_slot > 2 else c
                                           for c in state.cards))
        runner.decider.plan = BattlePlan((TurnPlan(card_sequence=(any_red, second_red)),))
        self.assertFalse(runner._needs_card_fallback(state))
        runner.decider.plan = BattlePlan((TurnPlan(card_sequence=(second_red, second_red)),))
        self.assertTrue(runner._needs_card_fallback(state))
        runner.decider.plan = BattlePlan((TurnPlan(np_order=(1,)),))
        self.assertFalse(runner._needs_card_fallback(replace(state, cards=state.cards[:1])))

    def test_runtime_handoff_reobserves_before_decision(self):
        ctx = SimpleNamespace(tasker=SimpleNamespace(stopping=False), run_recognition=Mock(return_value=None))
        runner = runtime.AutoBattleRuntime(ctx, Mock(), RuleDecider(), StrategyProfile(),
                                           roster_servant_ids=("504600","704700","3300200",None,None,None))
        runner._observation_image = self.pixels
        partial = replace(hand(), cards=tuple(replace(c, can_attack=c.ui_slot <= 3) for c in hand().cards))
        runner._observe = Mock(side_effect=[partial, partial, partial, BattleState(Scene.VICTORY, Confidence(1), (), (), ())])
        runner._wait_turn_settled = Mock(return_value=True)
        runner._post_attack_returned_to_map = False
        runner._execute_selection = Mock(return_value=True)
        with patch("battle.vision.fallback.configured", return_value=self.bridge), patch.object(
                runner, "_decide", wraps=runner._decide) as decide:
            result = runner.run()
        self.assertTrue(result.ok, result.reason)
        self.assertEqual(runner._observe.call_count,4)
        for read in runner._observe.call_args_list[1:3]:
            self.assertTrue(read.kwargs["settled_cards"])
        self.assertEqual(decide.call_args.args[0].cards[0].confidence.source,"vision")
        self.assertEqual(self.provider.calls,1)

    def test_confirmation_appearing_on_card_reread_never_submits_the_hand(self):
        for checks, calls in (((False, True), 0), ((False, False, True), 1)):
            with self.subTest(checks=checks):
                provider = FakeVisionProvider(response())
                bridge = Fallback(VisionOrchestrator(provider, self.config), self.log)
                ctx = SimpleNamespace(tasker=SimpleNamespace(stopping=False))
                runner = runtime.AutoBattleRuntime(ctx, Mock(), RuleDecider(), StrategyProfile())
                runner._observation_image = self.pixels
                partial = replace(hand(), cards=tuple(replace(c, can_attack=c.ui_slot <= 3) for c in hand().cards))
                runner._observe = Mock(return_value=partial)
                runner._wait_until = Mock(return_value=False)
                runner._execute_selection = Mock()
                with patch("battle.vision.fallback.configured", return_value=bridge), \
                        patch.object(runtime, "confirmation_panel", side_effect=checks):
                    result = runner.run()
                self.assertFalse(result.ok)
                self.assertEqual(provider.calls, calls)
                runner._execute_selection.assert_not_called()
                runner._wait_until.assert_called_once()

    def test_http_contract_uses_only_image_and_requested_context(self):
        from io import BytesIO
        payload = json.dumps({"choices":[{"message":{"content":response()}}]}).encode()
        post = Mock(return_value=BytesIO(payload))
        provider = OpenAICompatibleVisionProvider("http://localhost:1234/v1/chat/completions", "unit-key", "mock", urlopen=post)
        self.bridge = Fallback(VisionOrchestrator(provider,self.config),self.log)
        self.assertIs(self.assist().cards[0].color,CardColor.ARTS)
        request = post.call_args.args[0]
        body = json.loads(request.data)
        self.assertEqual(request.get_method(),"POST")
        self.assertNotIn("unit-key", str(body))
        self.assertNotIn("BattleState", str(body))
        self.assertIn("card[1].color", str(body))
        self.assertTrue(body["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,"))

    def test_unknown_slot_must_be_independently_corroborated(self):
        state = hand()
        first = replace(state.cards[0], color=CardColor.ARTS, confidence=Confidence(1),
                        owner_slot=None, owner_servant_id="2")
        state = replace(state, cards=(first, *state.cards[1:]), unknown_fields=("card[1].owner_slot",))
        self.provider.response_text = response(cards=[dict(ui_slot=1, owner_slot=3, confidence=.99)])
        self.read.return_value = state,self.pixels
        self.assertIsNone(self.assist(state).cards[0].owner_slot)
        self.provider.response_text = response(cards=[dict(ui_slot=1, owner_slot=2, confidence=.99)])
        self.assertEqual(self.assist(state, turn=1).cards[0].owner_slot,2)
        duplicate = Fallback(VisionOrchestrator(self.provider, self.config),self.log)
        self.assertIs(duplicate.cards(state,self.pixels,("2","2","3"),0,lambda:False,self.read),state)
        self.assertEqual(duplicate.engine.total_calls,0)

    def test_low_confidence_terminal_conflict_and_malformed_are_ignored(self):
        for raw in ("invalid", response(confidence=.5), response(scene="victory"),
                    response(cards=[dict(ui_slot=1,color="A",confidence=.6)]),
                    response(cards=[dict(ui_slot=1,color="Q",confidence=.99),dict(ui_slot=2,color="A",confidence=.99)]),
                    response(cards=[dict(ui_slot=1,color="A",confidence=.99,is_np=True)])):
            with self.subTest(raw=raw):
                self.bridge = Fallback(VisionOrchestrator(FakeVisionProvider(raw),self.config), self.log)
                self.assertEqual(self.assist(), hand())

    def test_native_retry_resolves_gap_before_request(self):
        known = replace(hand().cards[0], color=CardColor.QUICK, confidence=Confidence(1))
        resolved = replace(hand(), cards=(known, *hand().cards[1:]), unknown_fields=())
        self.read.return_value = resolved, self.pixels
        self.assertIs(self.assist(), resolved)
        self.read.assert_called_once()
        self.assertEqual(self.provider.calls, 0)

    def test_only_persistent_gaps_are_sent(self):
        two = replace(hand(), cards=(hand().cards[0], replace(hand().cards[1], color=CardColor.UNKNOWN),
                                    *hand().cards[2:]))
        self.provider.analyze = Mock(wraps=self.provider.analyze)
        self.assist(two)
        self.assertEqual(self.provider.analyze.call_args.args[0].requested_fields, ("card[1].color",))

    def test_never_use_stale_frame_or_restart_on_stop(self):
        self.read.return_value = hand(), np.zeros_like(self.pixels)
        self.assertEqual(self.assist(),hand())
        changed = replace(hand(), scene=Scene.MAIN_BATTLE)
        self.read.return_value = changed, self.pixels
        self.assertIs(self.assist(turn=1),changed)
        self.assertEqual(self.assist(turn=2,stopped=True),hand())
        self.assertEqual(self.provider.calls,0)

    def test_recheck_after_request_rejects_changed_frame(self):
        self.read.side_effect = [(hand(), self.pixels), (hand(), np.zeros_like(self.pixels))]
        self.assertEqual(self.assist(), hand())
        self.assertEqual(self.provider.calls, 1)

    def test_same_gap_is_not_retried_on_animation(self):
        config = replace(self.config, max_calls_per_turn=2)
        self.bridge = Fallback(VisionOrchestrator(self.provider, config), self.log)
        self.assist()
        self.pixels += 1
        self.assist()
        self.assertEqual(self.provider.calls, 1)
        self.assertEqual(self.read.call_count, 2)

    def test_limits_and_fusion_conflict(self):
        self.assist(replace(hand(),unknown_fields=("card_fusion:retry",)))
        self.assertEqual(self.provider.calls,0)
        for t in (0,0,1,2):
            self.assist(turn=t)
        self.assertEqual(self.provider.calls,2)

    def test_delayed_provider_cannot_publish_or_block_future_frames(self):
        self.provider.analyze = Mock(side_effect=lambda req: time.sleep(.35))
        self.bridge = Fallback(VisionOrchestrator(self.provider,replace(self.config,timeout_s=.10)),self.log)
        self.assertEqual(self.assist(),hand())
        self.assertTrue(self.bridge.disabled)
        self.assertEqual(self.assist(turn=1),hand())
        self.provider.analyze.assert_called_once()

    def test_early_transport_failures_disable_remaining_battle(self):
        from urllib.error import HTTPError, URLError
        for error in (TimeoutError(), URLError(TimeoutError()), ConnectionError(),
                      HTTPError("https://example.org", 504, "timeout", {}, None)):
            with self.subTest(error=type(error)):
                post = Mock(side_effect=error)
                provider = OpenAICompatibleVisionProvider("https://example.org", "", "mock", urlopen=post)
                self.bridge = Fallback(VisionOrchestrator(provider, self.config), self.log)
                self.assertEqual(self.assist(), hand())
                self.assertTrue(self.bridge.disabled)
                self.assertEqual(self.assist(turn=1), hand())
                post.assert_called_once()

    def test_stable_scene_not_resent_for_tiny_pixel_changes(self):
        config = replace(self.config, max_calls_per_turn=2)
        self.bridge = Fallback(VisionOrchestrator(self.provider, config), self.log)
        for elapsed, delta in ((0, 0), (1, 0), (3, 0), (4, 1)):
            self.bridge.tracker._clock = lambda: elapsed
            self.bridge.unknown_scene(self.pixels + delta, 0, lambda: False, time.monotonic() + 10)
        self.assertEqual(self.provider.calls, 1)

    def test_stable_unknown_only_and_blocking_dialog(self):
        self.provider.response_text = response(scene="dialog",cards=[],dialogs=[
            dict(kind="notice",blocking=True,confidence=.99)])
        now=[0]
        self.bridge.tracker._clock=lambda:now[0]
        def observe():
            return self.bridge.unknown_scene(self.pixels,0,lambda:False,time.monotonic()+10)
        self.assertIsNone(observe())
        self.assertIsNone(observe())
        now[0]=3
        self.assertIs(observe(),Scene.DIALOG)
        self.assertEqual(self.provider.calls,1)

    def test_runtime_rechecks_scene_and_never_promotes_model_victory(self):
        runner = object.__new__(runtime.AutoBattleRuntime)
        runner.ctx=SimpleNamespace(tasker=SimpleNamespace(stopping=False))
        runner.controller=Mock()
        runner.controller.post_screencap.return_value.wait.return_value.get.return_value=self.pixels
        runner._vision=Mock()
        runner._vision.unknown_scene.return_value=Scene.MAIN_BATTLE
        with patch.object(runtime.perception,"detect_scene",side_effect=[Scene.UNKNOWN,Scene.MAIN_BATTLE]) as detect:
            self.assertTrue(runner._wait_until(runtime._KNOWN_SCENES, 10))
            self.assertEqual(detect.call_args.kwargs["only"],(Scene.MAIN_BATTLE,))
        runner._vision.unknown_scene.return_value=Scene.VICTORY
        with patch.object(runtime.perception,"detect_scene",side_effect=[Scene.UNKNOWN,Scene.MAIN_BATTLE]) as detect:
            self.assertTrue(runner._wait_until(runtime._KNOWN_SCENES, 10))
            self.assertEqual(detect.call_count,2)
            self.assertNotIn("only",detect.call_args.kwargs)

    def test_parser_rejects_duplicate_slots_and_boolean_scores(self):
        for raw in ("{}", response(confidence=True), response(cards=[{"ui_slot":True}]),
                    response(cards=[{"ui_slot":1},{"ui_slot":1}])):
            with self.assertRaises(VisionParseError):
                parse_observation(raw)
