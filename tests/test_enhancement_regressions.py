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
    def test_copy_inspection_uses_a_stationary_hold_without_selecting(self):
        ctx = self.action.context
        ctx.run_task = Mock(return_value=NS(status=NS(succeeded=True)))
        self.action.controller.info = {"type": "adb", "input_methods": 1}
        self.action.sx = self.action.sy = 1.
        info = servant_copy.CopyInfo(65, 65, 4, 10, 11)
        with patch.object(self.action, "_shot"), patch.object(servant_copy, "read_detail", return_value=info):
            self.assertEqual(servant_copy.inspect_at(self.action, (363, 285)), info)
        node = "羁绊补齐-打开从者详情"
        first = ctx.run_task.call_args_list[0]
        self.assertEqual(first.args, (node,))
        self.assertEqual(first.kwargs["pipeline_override"][node]["action"], {
            "type": "Swipe", "param": {"begin": [363, 285, 1, 1], "end": [363, 285, 1, 1], "duration": 3000}})
        self.action.controller.post_click.assert_not_called()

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
    def test_grey_star_highlights_are_not_ambiguous_or_blank(self):
        frame = np.full((720, 1280, 3), 50, np.uint8)
        self.assertIsNone(servant_copy._ascension(frame))
        for x in (789, 819, 849, 879):
            frame[288:291, x-3:x+3] = [154, 152, 154]
            frame[291:294, x-3:x+3] = [114, 115, 114]
        self.assertEqual(servant_copy._ascension(frame), 0)
        frame[288:294, 786:792] = [137, 222, 217]
        self.assertEqual(servant_copy._ascension(frame), 1)
        frame[288:294, 846:852] = [137, 222, 217]
        self.assertIsNone(servant_copy._ascension(frame))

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

    def test_duplicate_selection_requires_unique_detail_and_stable_page(self):
        a = Mock(sx=1., sy=1.)
        a.context.tasker.stopping = False
        rows = [(.991, (551, 285), "f_5044000.png"), (.977, (363, 285), "f_5044003.png")]
        target = servant_copy.CopyInfo(65, 65, 4, 10, 11)
        other = servant_copy.CopyInfo(40, 45, 2, 10, 11)
        full = servant_copy.CopyInfo(65, 65, 4, 10, 10)
        for infos, spec, expected in (
            ([target, other], (65, 4, None), (363, 285)),
            ([target, full], (65, None, None), None),
            ([target, target], (65, 4, "f_5044000.png"), (551, 285)),
            ([target, target, target], (65, 4, None), None),
            ([target, full], (65, 1, None), None),
        ):
            with patch.object(servant_copy, "inspect_at", side_effect=infos):
                if expected:
                    chosen, _ = servant_copy.choose(a, (), spec, Mock(return_value=rows), .88)
                    self.assertEqual(chosen, expected)
                else:
                    with self.assertRaises(ValueError):
                        servant_copy.choose(a, (), spec, Mock(return_value=rows), .88)
        with patch.object(servant_copy, "inspect_at", return_value=target):
            with self.assertRaisesRegex(ValueError, "发生变化"):
                servant_copy.choose(a, (), (65, 4, None), Mock(side_effect=[rows, rows, rows[:1]]), .88)
        a.controller.post_click.assert_not_called()

    def test_changed_level_or_conflicting_shared_bond_after_selection_is_rejected(self):
        a = f.AutoFormationFromChaldea()
        a.sx = a.sy = 1.
        a._selected_copies = {5: servant_copy.CopyInfo(65, 65, 4, 10, 11)}
        a._confirmed_now = Mock(return_value=True)
        for observed in (servant_copy.CopyInfo(1, 25, 0, 10, 11), servant_copy.CopyInfo(65, 65, 4, 10, 10)):
            with patch.object(servant_copy, "inspect_at", return_value=observed):
                with self.assertRaisesRegex(ValueError, "不一致"):
                    a._verify_selected_copy(5)

    def test_confirmed_copy_rechecks_its_slot_and_equipment(self):
        a = f.AutoFormationFromChaldea()
        a._selected_copies = {5: servant_copy.CopyInfo(65, 65, 4, 10, 11)}
        a.expected = [{}] * 5 + [{"copy_spec": (65, 4, "f_5044003.png"), "equip_id": 9403990}]
        a.auto_equip = True
        layout = [{}] * 5 + [{"template": "f_5044000.png"}]
        with self.assertRaisesRegex(ValueError, "头像"):
            a._verify_copy_layout(layout)
        layout[5]["template"] = "f_5044003.png"
        a._equip_matches_slot_stable = Mock(side_effect=[(False, None), (True, None)])
        with self.assertRaisesRegex(ValueError, "礼装"):
            a._verify_copy_layout(layout)
        a._verify_copy_layout(layout)
        a._equip_matches_slot_stable.assert_called_with(5, 9403990)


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
