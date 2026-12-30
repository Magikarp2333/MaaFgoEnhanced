"""Offline regressions for the dual-instance issue list. No live controller or grants."""
from pathlib import Path
import sys
import tempfile
from threading import Event
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom"), str(ROOT / "tests")]
from formation_test_support import formation as f
import bond_rotation_inspect as detail
import fresh_frame
import servant_copy
from battle.core.decider import RuleDecider
from battle.core.enums import CardColor, PrimitiveKind, Scene
from battle.core.models import ActorBinding, BattlePlan, BattleState, CommandCard, Confidence, NpCard, PlannedCard, TurnPlan
from battle.core.policy import StrategyProfile
from battle.core.validator import validate_card_action
from battle.perception import battle_hud as hud
from battle_editor import instance_lock, run_history


def job(image, *, success=True):
    return NS(wait=lambda: NS(get=lambda: image, succeeded=success))


class FreshFrameTests(unittest.TestCase):
    def test_copy_selection_uses_only_two_list_images_without_inputs(self):
        a = self.action
        a.sx = a.sy = 1.
        a.context.run_task = Mock()
        a._shot = Mock(return_value=a.controller.cached_image)
        a._formation_ocr_line = Mock(side_effect=lambda image, roi: {
            (1060, 0): "从者选择", (367, 204): "65/65"}.get(roi[:2], ""))
        rows = [(.99, (363, 285), "f_5044003.png")]
        point, info = servant_copy.choose(a, (), (65, 4, None), Mock(return_value=rows), .88, allow_single=True)
        self.assertEqual((point, info.level), ((363, 285), 65))
        self.assertEqual(a._shot.call_count, 2)
        a.context.run_task.assert_not_called()
        a.controller.post_click.assert_not_called()
        a.controller.post_swipe.assert_not_called()

    def test_detail_press_is_stationary_only_for_adb_shell(self):
        point = [363, 285, 1, 1]
        for kind, methods in (("adb", 2), ("adb", 4), ("win32", 1), ("custom", 1)):
            ctrl = NS(info={"type": kind, "input_methods": methods})
            self.assertEqual(detail.detail_press(ctrl, point), {"type": "LongPress", "param": {"target": point}})
        ctrl = NS(info={"type": "adb", "input_methods": 1})
        self.assertEqual(detail.detail_press(ctrl, point), {"type": "Swipe", "param": {
            "begin": point, "end": point, "duration": 3000}})

    def setUp(self):
        self.action = f.AutoFormationFromChaldea()
        self.action.context = NS(tasker=NS(stopping=False))
        self.action.controller = Mock(cached_image=np.full((720, 1280, 3), 99, np.uint8))
        self.enterContext(patch.object(f.time, "sleep"))

    def test_cache_is_not_used_when_job_failed_or_no_new_frame(self):
        self.action.controller.post_screencap.side_effect = [
            OSError("transport"), job(self.action.controller.cached_image, success=False), job(None)]
        with self.assertRaisesRegex(fresh_frame.CaptureFailed, "formation_frame_unavailable"):
            self.action._shot()
        self.action.controller.post_click.assert_not_called()

    def test_retries_wait_for_completed_job_after_page_switch(self):
        image = np.full((720, 1280, 3), 8, np.uint8)
        self.action.controller.post_screencap.side_effect = [job(None), job(image)]
        np.testing.assert_array_equal(self.action._shot(), image)
        self.assertEqual(self.action.controller.post_screencap.call_count, 2)

    def test_timeout_never_returns_previous_page(self):
        gate = Event()
        self.addCleanup(gate.set)
        self.action.controller.post_screencap.return_value.wait.side_effect = lambda: gate.wait(2)
        with self.assertRaises(TimeoutError):
            fresh_frame.capture(self.action.controller, timeout=.03)

    def test_bond_failures_have_different_causes(self):
        ctx = self.action.context
        ctx.run_task = Mock(return_value=NS(status=NS(succeeded=True)))
        ctrl = self.action.controller
        ctrl.post_screencap.return_value = job(None)
        with self.assertRaisesRegex(RuntimeError, "bond_capture_failed"):
            detail._observe(ctx, ctrl, 1, confirm=True)
        self.assertEqual(ctrl.post_screencap.call_count, 3)
        ctrl.post_screencap.return_value = job(np.zeros((720, 1280, 3), np.uint8))
        for ready, code in [(False, "bond_detail_not_ready"), (True, "bond_ocr_unconfirmed")]:
            with patch.object(detail, "_step"), patch.object(detail, "_read_progress", return_value=(ready, None)):
                with self.assertRaisesRegex(RuntimeError, code):
                    detail._observe(ctx, ctrl, 1, confirm=True)

    def test_empty_detail_interrupts_pair_and_requires_two_fresh_observations(self):
        ctrl = self.action.controller
        image = np.full((720, 1280, 3), 20, np.uint8)
        ctrl.post_screencap.side_effect = [job(image), job(None), job(image), job(image)]
        with patch.object(detail, "_step"), patch.object(detail, "_read_progress", return_value=(True, (11, 11))):
            self.assertEqual(detail._observe(self.action.context, ctrl, 1, confirm=True), (11, 11))
        self.assertEqual(ctrl.post_screencap.call_count, 4)


class ExactSelectionTests(unittest.TestCase):
    def test_ascension_boundary_requires_evidence_of_visible_cap(self):
        from battle.perception.formation_training import level_proves_ascension
        limits = [dict(limitCount=i, lvMax=25+10*i) for i in range(5)]
        self.assertFalse(level_proves_ascension(limits, 55, 4))
        self.assertFalse(level_proves_ascension(limits, 55, 3))
        self.assertTrue(level_proves_ascension(limits, 55, 3, 55))
        self.assertTrue(level_proves_ascension(limits, 55, 4, 65))
        self.assertTrue(level_proves_ascension(limits, 1, 0))
        self.assertFalse(level_proves_ascension(limits, 1, 4, 65))
        self.assertFalse(level_proves_ascension(limits, 65, 3, 55))

    def test_bound_plan_never_replaces_unknown_card_by_generic_fallback(self):
        score = Confidence(.99, "composed_card")
        cards = tuple(CommandCard(i, CardColor(c), owner, score, owner_servant_id="704700",
                     owner_reason="identified" if owner else "duplicate_owner_badge_unconfirmed")
                      for i, (c, owner) in enumerate(zip("AQBAA", (None, 2, None, None, 2)), 1))
        state = BattleState(Scene.COMMAND_SELECTION, score, cards, (NpCard(1, score), NpCard(2, score)), ())
        for actor in (None, ActorBinding(0, "704700")):
            turn = TurnPlan(card_sequence=(PlannedCard(PrimitiveKind.SELECT_NP, 1),
                            PlannedCard(PrimitiveKind.SELECT_NP, 2),
                            PlannedCard(PrimitiveKind.SELECT_CARD, 1, CardColor.BUSTER, actor=actor)))
            result = RuleDecider(plan=BattlePlan((turn,))).decide(state, turn_index=0)
            self.assertFalse(result.picks)
            verdict = validate_card_action(result, state, StrategyProfile())
            self.assertFalse(verdict.ok)
            self.assertTrue(verdict.fatal)

    @patch.object(servant_copy.time, "sleep")
    def test_duplicate_selection_requires_unique_visible_candidate_and_stable_page(self, _sleep):
        a = Mock(sx=1., sy=1.)
        a.context.tasker.stopping = False
        a._shot.return_value = np.zeros((720, 1280, 3), np.uint8)
        rows = [(.991, (551, 285), "f_5044000.png"), (.977, (363, 285), "f_5044003.png")]
        for right, spec, expected in (
            ("40/45", (65, 4, None), (363, 285)),
            ("", (65, None, None), None),
            ("65/65", (65, 4, "f_5044000.png"), (551, 285)),
            ("65/65", (65, 4, None), None),
            ("65/65", (1, 0, None), None),
        ):
            a._formation_ocr_line.side_effect = lambda image, roi: {
                (1060, 0): "从者选择", (367, 204): "65/65", (555, 204): right}.get(roi[:2], "")
            if expected:
                chosen, _ = servant_copy.choose(a, (), spec, Mock(return_value=rows), .88)
                self.assertEqual(chosen, expected)
            else:
                with self.assertRaises(ValueError):
                    servant_copy.choose(a, (), spec, Mock(return_value=rows), .88)
        with self.assertRaisesRegex(ValueError, "不稳定"):
            servant_copy.choose(a, (), (65, 4, None), Mock(side_effect=[rows, rows[:1]]), .88)
        a.controller.post_click.assert_not_called()
        a.context.run_task.assert_not_called()

    def test_changed_level_after_selection_is_rejected(self):
        a = f.AutoFormationFromChaldea()
        a.expected = [{}]*5 + [dict(slot=5, copy_spec=(65, None, None))]
        a._selected_copies = {5: servant_copy.SelectedCopy(40, 45, "f_5044003.png")}
        with self.assertRaisesRegex(ValueError, "冲突"):
            a._verify_selected_copy(5)

    def test_confirmed_copy_rechecks_its_slot_and_equipment(self):
        a = f.AutoFormationFromChaldea()
        a._overview_members = {5: "f_5044003.png"}
        a.expected = [{}]*5 + [dict(kind="LOCAL", svt_id=504400, equip_id=9403990)]
        a._shot = Mock()
        layout = [{}]*5 + [dict(kind="LOCAL", svt_id=504400, template="f_5044000.png")]
        with self.assertRaisesRegex(ValueError, "头像"):
            a._verify_copy_layout(layout)
        layout[5]["template"] = "f_5044003.png"
        a._farm_equip_matches = Mock(side_effect=[False, True])
        with self.assertRaisesRegex(ValueError, "礼装"):
            a._verify_copy_layout(layout)
        a._verify_copy_layout(layout)
        a._farm_equip_matches.assert_called_with(a._shot.return_value, 5, check_star=False)


class ReportingTests(unittest.TestCase):
    def test_same_frame_np_retry_agrees_or_remains_unknown(self):
        image = np.random.default_rng(43).integers(0, 255, (720, 1280, 3), dtype=np.uint8)
        for reads, expected in (([None, 110, 110], (110, None)),
                                ([None, 0, 20], (None, "ocr_disagreement")),
                                ([None, None], (None, "ocr_unconfirmed"))):
            with patch.object(hud, "_number", side_effect=reads):
                self.assertEqual(hud._np_reading(None, image, (860, 654, 69, 28)), expected)
        with patch.object(hud, "_number", return_value=None):
            self.assertEqual(hud._np_reading(None, np.zeros_like(image), (860, 654, 69, 28)),
                             (None, "not_visible"))

    def test_hidden_and_skipped_skills_do_not_report_ready(self):
        screen = np.zeros((720, 1280, 3), np.uint8)
        for templates, why in (((), "not_sampled"), ((1,), "not_visible")):
            reasons = {}
            row, = hud._skills(screen, [(100, 580)], templates, reasons, "servants[3].skills", "not_sampled")
            self.assertIsNone(row["available"])
            self.assertIsNone(row["cooldown"])
            self.assertEqual(reasons["servants[3].skills[1].available"], why)

    def test_lock_distinguishes_reentry_and_unreadable_directory(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(tempfile, "tempdir", tmp):
            root = Path(tmp)
            with instance_lock.acquire(root, "a", None):
                with self.assertRaisesRegex(instance_lock.LeaseError, "nested_lock"):
                    instance_lock.acquire(root, "b", None)
            with patch.object(Path, "open", side_effect=PermissionError("not allowed")):
                with self.assertRaisesRegex(instance_lock.LeaseError, "lock_unavailable"):
                    instance_lock.acquire(root, "b", None)
            with instance_lock.acquire(root, "b", None):
                self.assertTrue(instance_lock.occupancy(root, "b", None)["externalBusy"])

    def test_stale_parent_does_not_undo_settled_victory_on_reconnect(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = NS(root=Path(tmp), configured=False, layer="cn")
            info = dict(runId="r", kind="battle", project="a.json", hash="abc", requested=5, startedAt=1)
            run_history.begin(runner, NS(fusion={}, recovery_from=None, battle_options={}, policy={}), info)
            run_history.checkpoint(runner.root, "r", dict(completed=3, stopReason="bond_max", battleResult="victory"))
            run_history.finish(runner.root, dict(info, progress={"completed": 2}, status="stopped", endedAt=2))
            saved = run_history.read(runner, "r")["progress"]
            self.assertEqual((saved["completed"], saved["stopReason"]), (3, "bond_max"))

    def test_single_action_uses_bound_device_and_releases_partial_lease(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(tempfile, "tempdir", tmp):
            root = Path(tmp).resolve()
            proj, other = root / "one", root / "two"
            proj.mkdir()
            other.mkdir()
            (root / "enhanced-instances.json").write_text("{}", encoding="utf8")
            profile = NS(root=proj, device="localhost:13001", window=None)
            with patch("battle_editor.instances.load_instances", return_value=({"one": profile}, 1)):
                binding = instance_lock.standalone_binding(proj, "legacy")
                with self.assertRaisesRegex(instance_lock.LeaseError, "lock_unavailable"):
                    instance_lock.standalone_binding(other, "legacy")
            with instance_lock.acquire(other, "127.0.0.1:13001", None):
                with self.assertRaisesRegex(instance_lock.LeaseError, "device"):
                    instance_lock.acquire(proj, *binding)
                self.assertEqual(instance_lock.occupancy(proj, None, None), {})
            with instance_lock.acquire(proj, *binding):
                self.assertTrue(instance_lock.occupancy(proj, *binding)["externalBusy"])


if __name__ == "__main__":
    unittest.main()
