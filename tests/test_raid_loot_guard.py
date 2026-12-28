"""No devices. Only mock controllers and optional local MaaFramework memory replay."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import numpy as np
from maa.agent.agent_server import AgentServer

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
with patch.object(AgentServer, "custom_action", lambda *_: lambda cls: cls):
    import raid_loot_guard as guard


BOX = (1043, 611, 127, 58)


def pair():
    first = np.zeros((720, 1280, 3), dtype=np.uint8)
    second = first.copy()
    second[0, 0, 0] = 1
    return first, second


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(guard, "ROOT", self.root))
        self.enterContext(patch.object(guard.time, "sleep"))
        self.enterContext(patch.object(guard.mfaalog, "error"))
        self.enterContext(patch.object(guard.mfaalog, "info"))
        self.progress = self.enterContext(patch.object(guard, "publish"))
        self.ctx = Mock()
        self.ctx.tasker.stopping = False
        self.ctx.get_node_data.return_value = {"attach": {"resource_package": "cn"}}
        self.ctx.get_task_job.return_value.job_id = 45
        self.ctrl = self.ctx.tasker.controller
        self.frames = self.ctrl.post_screencap.return_value.wait.return_value.get
        self.frames.side_effect = pair()
        self.ctrl.post_click.return_value.wait.return_value.succeeded = True
        self.action = guard.RaidLootGuard()
        self.arg = NS(node_name=guard.NODES[0], box=BOX)
        self.values = [(9_799_999_999, 1234567)] * 2
        self.gain_scores = [.999] * 3
        self.balance_scores = [.999] * 3
        self.ctx.run_recognition_direct.side_effect = self.recognize
        self.enterContext(patch.dict(guard.run_policy.ACTIVE, {}, clear=True))
        self.enterContext(patch.dict(guard._STOPS, {}, clear=True))

    def recognize(self, kind, params, image):
        def hit(text, x, y):
            return NS(text=text, box=(x, y, 110, 30), score=.999)
        if kind == "TemplateMatch":
            self.assertEqual(params.template, ["battle/下一步.png"])
            self.assertEqual(params.roi, guard.ROI)
            return NS(hit=True, filtered_results=[NS()], box=BOX)
        self.assertEqual(kind, "OCR")
        index = int(image[0, 0, 0])
        held, gain = self.values[index]
        balance_text = hit(f"{held:,}", 360, 552)
        gain_text = hit(f"+{gain:,}", 410, 506)
        balance_text.score = self.balance_scores[index]
        gain_text.score = self.gain_scores[index]
        if not params.only_rec:
            return NS(all_results=[hit("持有量子", 150, 551), hit("获得量子合计", 101, 505),
                                   balance_text, gain_text])
        return NS(all_results=[balance_text if params.roi[1] > 530 else gain_text])

    def check_blocked(self, reason="raid_qp_unconfirmed"):
        self.assertFalse(self.action.run(self.ctx, self.arg).success)
        self.assertEqual(self.progress.call_args.kwargs["stopReason"], reason)
        self.ctrl.post_click.assert_not_called()
        self.ctx.tasker.post_stop.assert_called_once_with()
        self.ctx.run_task.assert_not_called()
        self.assertIsNone(guard.pop_stop(46))
        self.assertEqual(guard.pop_stop(45), self.progress.call_args.kwargs)
        self.assertIsNone(guard.pop_stop(45))

    def test_both_nodes_replace_click_without_rewriting_success_routes(self):
        override = guard.overrides()
        self.assertEqual(set(override), {"作战成功_结束战斗", "作战成功_结束战斗_继续"})
        for row in override.values():
            self.assertEqual(row["action"]["type"], "Custom")
            self.assertEqual(row["action"]["param"]["custom_action"], "raid_loot_guard")
            self.assertEqual(row["repeat"], 1)
            self.assertEqual(row["on_error"], [])
            self.assertNotIn("next", row)

    def test_success_clicks_exactly_once_and_no_duplicate_on_same_balance(self):
        self.arg.node_name = guard.NODES[1]
        self.assertTrue(self.action.run(self.ctx, self.arg).success)
        self.assertEqual(self.frames.call_count, 2)
        self.assertEqual(len(list((self.root / "debug/raid-loot").glob("*.png"))), 2)
        self.ctrl.post_click.assert_called_once_with(1106, 640)
        self.ctx.tasker.post_stop.assert_not_called()
        self.assertIsNone(guard.pop_stop(45))
        self.assertEqual(self.progress.call_args.kwargs["raidQP"], 9_799_999_999)
        self.frames.side_effect = pair()
        self.assertFalse(self.action.run(self.ctx, self.arg).success)
        self.ctrl.post_click.assert_called_once()

    def test_explicit_overflow_keeps_receipts_at_cap(self):
        self.ctx.get_node_data.return_value["attach"].update(raid_qp_guard=True, raid_qp_overflow=True)
        self.values = [(9_999_999_999, 10000)] * 2
        for _ in range(2):
            self.frames.side_effect = pair()
            self.assertTrue(self.action.run(self.ctx, self.arg).success)
            self.assertEqual(self.progress.call_args.kwargs["raidQP"], 9_999_999_999)
        self.assertEqual(self.ctrl.post_click.call_count, 2)

    def test_invalid_overflow_cannot_bypass_limit(self):
        self.ctx.get_node_data.return_value["attach"].update(raid_qp_guard=True, raid_qp_overflow="true")
        self.values = [(guard.LIMIT, 8000)] * 2
        self.check_blocked("raid_qp_limit")

    def test_equal_and_above_limit_stop_with_both_images(self):
        self.assertEqual(guard.LIMIT, 9_800_000_000)
        for n in (guard.LIMIT, 9_999_999_999):
            self.ctx.tasker.post_stop.reset_mock()
            self.frames.side_effect = pair()
            self.values = [(n, 8_000_001)] * 2
            self.check_blocked("raid_qp_limit")
            self.assertEqual(self.progress.call_args.kwargs["raidQP"], n)
        self.assertEqual(len(list(self.root.rglob("*.png"))), 4)

    def test_one_weak_gain_needs_a_distinct_matching_high_confidence_frame(self):
        a, b = pair()
        c = b.copy()
        c[0, 0, 0] = 2
        value = (9_721_334_762, 8_769_187)
        for scores, image, last, ok in (
                ([.95257, .99923, .99927], c, value, True),
                ([.99923, .95257, .97], c, value, True),
                ([.95, .999, .96], c, value, False),
                ([.95, .999, .999], b, value, False),
                ([.95, .999, .999], a, value, False),
                ([.95, .999, .999], None, value, False),
                ([.95, .999, .999], c, (value[0], 1), False),
                ([.95, .999, .999], c, (value[0] + 1, value[1]), False)):
            with self.subTest(scores=scores, last=last):
                self.frames.reset_mock()
                self.frames.side_effect = [a, b, image]
                self.ctrl.post_click.reset_mock()
                self.gain_scores = scores
                self.values = [value, value, last]
                result = guard.RaidLootGuard().run(self.ctx, self.arg)
                self.assertEqual(result.success, ok)
                self.assertEqual(self.frames.call_count, 3)
                self.assertEqual(self.ctrl.post_click.call_count, int(ok))

    def test_no_retry_on_conflict_two_weak_frames_failed_job_or_low_balance_score(self):
        for gains, held, delta in (([.95, .96], .999, 0), ([.93, .999], .999, 0),
                                   ([.95, .999], .999, 1), ([.999, .999], .96, 0)):
            self.action = guard.RaidLootGuard()
            self.gain_scores = gains
            self.balance_scores = [held, .999]
            self.values = [(9000, 8000), (9000, 8000 + delta)]
            self.frames.reset_mock()
            self.frames.side_effect = pair()
            self.ctx.tasker.post_stop.reset_mock()
            self.check_blocked()
            self.assertEqual(self.frames.call_count, 2)
        self.ctrl.post_screencap.return_value.wait.return_value.succeeded = False
        self.frames.reset_mock()
        self.ctx.tasker.post_stop.reset_mock()
        self.check_blocked()
        self.frames.assert_not_called()

    def test_native_guard_returns_failure_to_owner_before_disconnect(self):
        guard.run_policy.ACTIVE[45] = guard.run_policy.RunPolicy()
        self.values = [(guard.LIMIT, 1000)] * 2
        with patch.dict(os.environ, MAAFGO_PROGRESS_DIR=str(self.root)):
            self.assertFalse(self.action.run(self.ctx, self.arg).success)
        self.assertEqual(guard.pop_stop(45)["stopReason"], "raid_qp_limit")
        self.ctx.tasker.post_stop.assert_not_called()
        self.ctrl.post_click.assert_not_called()

    def test_recheck_retains_balance_limit_and_stale_frame_guards(self):
        a, b = pair()
        c = b.copy()
        c[0, 0, 0] = 2
        self.gain_scores = [.95, .999, .999]
        self.values = [(guard.LIMIT, 8000)] * 3
        self.frames.side_effect = [a, b, c]
        self.check_blocked("raid_qp_limit")
        self.action = guard.RaidLootGuard()
        self.ctx.tasker.post_stop.reset_mock()
        self.values = [(guard.LIMIT - 1, 8000)] * 3
        self.frames.side_effect = [a, b, c]
        with patch.object(guard.time, "monotonic", side_effect=[1, 2, 8]):
            self.check_blocked()
        self.assertEqual(self.progress.call_args.kwargs["raidQP"], guard.LIMIT - 1)

    def test_different_gain_or_balance_and_unreasonable_totals(self):
        for values in ([(9000, 8000), (9000, 8001)], [(9000, 8000), (9001, 8000)],
                       [(999, 1000)]*2, [(9_799_999_999, 0)]*2):
            self.ctx.tasker.post_stop.reset_mock()
            self.action = guard.RaidLootGuard()
            self.frames.side_effect = pair()
            self.values = values
            self.check_blocked()

    def test_wrong_screen_or_missing_second_read_cannot_advance(self):
        for method in (None, NS(hit=False), NS(hit=True, box=BOX, filtered_results=[1, 2])):
            self.ctx.tasker.post_stop.reset_mock()
            self.action = guard.RaidLootGuard()
            self.frames.side_effect = pair()
            self.ctx.run_recognition_direct.side_effect = None
            self.ctx.run_recognition_direct.return_value = method
            self.check_blocked()
        self.ctx.tasker.post_stop.reset_mock()
        self.frames.side_effect = (pair()[0], None)
        self.check_blocked()

    def test_wrong_layer_invalid_box_and_duplicate_images(self):
        image = pair()[0]
        self.frames.side_effect = [image, image]
        self.check_blocked()
        self.ctx.tasker.post_stop.reset_mock()
        self.arg.box = (50, 10, 50, 48)
        self.check_blocked()
        self.arg.box = BOX
        self.ctx.tasker.post_stop.reset_mock()
        self.ctx.get_node_data.return_value = {"attach": {"resource_package": "base"}}
        self.check_blocked()
        self.assertEqual(self.frames.call_count, 2)

    def test_failed_evidence_write_is_fatal(self):
        with patch.object(guard.cv2, "imencode", side_effect=OSError("disk full")):
            self.check_blocked()

    def test_no_ack_never_retries_and_stop_does_not_require_wait(self):
        self.ctrl.post_click.return_value.wait.return_value.succeeded = False
        self.assertFalse(self.action.run(self.ctx, self.arg).success)
        self.assertEqual(self.progress.call_args.kwargs["stopReason"], "raid_qp_click_unconfirmed")
        self.ctx.tasker.post_stop.return_value.wait.assert_not_called()
        self.frames.side_effect = pair()
        self.values = [(9_700_000_000, 2200)]*2
        self.assertFalse(self.action.run(self.ctx, self.arg).success)
        self.ctrl.post_click.assert_called_once()

    def test_drop_goal_remains_a_stop_condition(self):
        policy = guard.run_policy.RunPolicy(drop_goals={"icon": 1})
        guard.run_policy.ACTIVE[45] = policy
        with patch("battle.perception.tactical.template", return_value=object()), \
             patch.object(guard.run_policy, "count_icons", return_value={"icon": 1}):
            self.check_blocked("drop_goal")
        self.assertTrue(policy.reached)

    def test_distinct_root_receipts_survive_framework_stop_failure(self):
        self.values = [(guard.LIMIT, 1000)] * 2
        self.ctx.tasker.post_stop.side_effect = RuntimeError("no acknowledgement")
        self.assertFalse(self.action.run(self.ctx, self.arg).success)
        self.ctx.get_task_job.return_value.job_id = 46
        self.frames.side_effect = [None]
        self.assertFalse(self.action.run(self.ctx, self.arg).success)
        self.assertEqual(guard.pop_stop(46)["stopReason"], "raid_qp_unconfirmed")
        result = guard.pop_stop(45)
        self.assertEqual(set(result), {"stopReason", "raidQP", "raidQPGain", "raidQPEvidence"})
        self.assertEqual(result["raidQP"], guard.LIMIT)
        self.assertEqual(result["raidQPGain"], 1000)
        self.assertEqual(result["stopReason"], "raid_qp_limit")
        self.assertTrue(result["raidQPEvidence"].startswith("raid_qp_"))
        self.assertIsNone(guard.pop_stop(45))
        self.ctrl.post_click.assert_not_called()

    @unittest.skipUnless(os.getenv("MAAFGO_RAID_FIXTURES"), "Optional local CN screen captures")
    def test_real_maaframework_two_settlement_routes(self):
        # Isolate Maa's global option setters from the rest of the test process.
        p = subprocess.run([sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), "--replay"],
                           cwd=ROOT, capture_output=True, timeout=90, encoding="utf8")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


def replay():
    """Real recognitions, synthetic controller. Any click is recorded in RAM only."""
    import cv2
    from maa.controller import CustomController
    from maa.custom_action import CustomAction
    from maa.define import LoggingLevelEnum
    from maa.library import Library
    from maa.resource import Resource
    from maa.tasker import Tasker
    import maa
    binary = Path(os.environ.get("MAAFW_BINARY_PATH", Path(maa.__file__).parent / "bin"))
    Library.open(binary)
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    folder = Path(os.environ["MAAFGO_RAID_FIXTURES"])

    def load(name):
        return cv2.imdecode(np.fromfile(folder / name, np.uint8), cv2.IMREAD_COLOR)
    first = load("end1_21_041.jpg")
    second = load("end1_21_042.jpg")
    other = load("result101b.jpg")

    class Memory(CustomController):
        def __init__(self, frames):
            super().__init__()
            self.frames = [frames[0], *frames]
            self.clicks = []

        def connect(self): return True
        def request_uuid(self): return "offline-raid-guard"
        def get_features(self): return 0
        def screencap(self): return self.frames.pop(0) if self.frames else first.copy()

        def click(self, x, y):
            self.clicks.append((x, y))
            return True

        def reject(self, *args):
            raise AssertionError("unexpected input")

        start_app = stop_app = touch_down = touch_move = touch_up = reject
        swipe = input_text = click_key = key_up = key_down = reject

    class Marker(CustomAction):
        def run(self, ctx, arg):
            reached.append(arg.node_name)
            return True

    class Outer(CustomAction):
        def run(self, ctx, arg):
            root = ctx.get_task_job().job_id
            with patch.dict(guard.run_policy.ACTIVE, {root: guard.run_policy.RunPolicy()}), \
                 patch.dict(os.environ, MAAFGO_PROGRESS_DIR=tmp):
                detail = ctx.run_task(target)
            receipts.append(guard.pop_stop(root))
            return not receipts[-1] and bool(detail and detail.status.succeeded)

    resource = Resource()
    resource.use_cpu()
    for layer in ("base", "cn"):
        assert resource.post_bundle(ROOT / "assets/resource" / layer).wait().succeeded
    assert resource.register_custom_action("record_next", Marker())
    assert resource.register_custom_action("outer_check", Outer())
    assert resource.register_custom_action(guard.ACTION, guard.RaidLootGuard())
    # Frames, threshold, managed by repeat, expected refusal.
    cases = [
        ((first, second), guard.LIMIT, False, None),
        ((first, second), 9_719_329_707, False, "raid_qp_limit"),
        ((first, other), guard.LIMIT, False, "raid_qp_unconfirmed"),
        ((first, first), guard.LIMIT, False, "raid_qp_unconfirmed"),
        ((first, second), guard.LIMIT, True, None),
        ((first, second), 9_719_329_707, True, "raid_qp_limit"),
    ]
    # Optional original CN frames kept outside Git. The third image was captured later on the same page.
    if os.getenv("MAAFGO_RAID_RECHECK_FIXTURES"):
        directory = Path(os.environ["MAAFGO_RAID_RECHECK_FIXTURES"])
        weak, strong, extra = (load(directory / f"{n}.png") for n in (1, 2, 3))
        cases.extend([((weak, strong, extra), guard.LIMIT, True, None),
                      ((weak, strong, second), guard.LIMIT, True, "raid_qp_unconfirmed")])
    # Original two-frame stops. No post-stop image or previous balance is
    # available to the guard. Keep player captures out of the repository.
    recovered = {}
    if os.getenv("MAAFGO_RAID_GAIN_FIXTURES"):
        directory = Path(os.environ["MAAFGO_RAID_GAIN_FIXTURES"])
        for name, expected in (("147", (9_716_899_526, 8_978_187)), ("176", (9_157_471_444, 9_928_187))):
            images = tuple(load(directory / f"{name}_{n}.png") for n in (1, 2))
            recovered[len(cases)] = expected
            cases.append((images, guard.LIMIT, True, None))
    for i, (frames, threshold, managed, reason) in enumerate(cases):
        allowed = reason is None
        tasker, controller, reached = Tasker(), Memory(frames), []
        receipts = []
        assert controller.post_connection().wait().succeeded and tasker.bind(resource, controller)
        target = guard.NODES[i % 2]
        override = guard.overrides()
        override[target].update(next=["Marker"], pre_delay=0, post_delay=0, post_wait_freezes=0)
        override["Marker"] = {"action": {"type": "Custom", "param": {"custom_action": "record_next"}},
                              "next": [], "post_delay": 0, "pre_delay": 0}
        override["资源包配置"] = {"attach": {"resource_package": "cn"}}
        override["Outer"] = {"action": {"type": "Custom", "param": {"custom_action": "outer_check"}},
                             "next": [], "on_error": [], "post_delay": 0, "pre_delay": 0}
        try:
            with TemporaryDirectory() as tmp, patch.object(guard, "ROOT", Path(tmp).resolve()), \
                 patch.object(guard, "LIMIT", threshold), patch.object(guard.mfaalog, "error"), \
                 patch.object(guard.mfaalog, "info"), patch.object(guard, "publish") as progress:
                succeeded = tasker.post_task("Outer" if managed else target, override).wait().succeeded
                assert succeeded == allowed
                if managed:
                    assert receipts == ([None] if allowed else [progress.call_args.kwargs])
                assert progress.call_args.kwargs.get("stopReason") == reason
                assert controller.clicks == ([(1106, 640)] if allowed else [])
                assert reached == (["Marker"] if allowed else [])
                assert len(list(Path(tmp).rglob("*.png"))) == len(frames)
                if i in recovered:
                    assert (progress.call_args.kwargs["raidQP"], progress.call_args.kwargs["raidQPGain"]) == recovered[i]
                elif len(frames) == 2 and (allowed or reason == "raid_qp_limit"):
                    assert progress.call_args.kwargs["raidQP"] == 9_719_329_707
                if len(frames) == 3 and allowed:
                    assert progress.call_args.kwargs["raidQP"] == 9_721_334_762
                    assert progress.call_args.kwargs["raidQPGain"] == 8_769_187
        finally:
            tasker.post_stop().wait()


if __name__ == "__main__":
    if sys.argv[1:] == ["--replay"]:
        replay()
    else:
        unittest.main()
