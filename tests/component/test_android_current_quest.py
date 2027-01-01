"""Android current-quest action with real MaaFramework and an input-rejecting controller."""
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import maa
import numpy as np
from maa.define import LoggingLevelEnum
from maa.library import Library
from maa.resource import Resource
from maa.tasker import Tasker

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(Path(__file__).parent), str(ROOT / "agent/custom"), str(ROOT / "agent"), str(ROOT / "tools")]
from test_formation_framework import MemoryController
import current_quest_action as lookup
from modules.farm import quest_catalog, quest_match
from prepare_android import QUEST_LOOKUP, QUEST_LOOKUP_PIPELINE, write_json


class AndroidQuestTests(unittest.TestCase):
    def setUp(self):
        self.action = lookup.InspectCurrentQuest()
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(lookup, "instance_root", return_value=self.root))
        self.progress = self.enterContext(patch.object(lookup.mfaalog, "progress"))
        self.enterContext(patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network call")))
        self.enterContext(patch("urllib.request.build_opener", side_effect=AssertionError("unexpected network call")))
        self.controller = Mock(spec=["post_screencap"])
        self.job = self.controller.post_screencap.return_value.wait.return_value
        self.job.succeeded = True
        self.context = SimpleNamespace(
            get_node_data=lambda _: {"attach": {"resource_package": "cn", "loaded_resource_package": "cn"}},
            tasker=SimpleNamespace(controller=self.controller, stopping=False),
        )

    def test_real_card_list_and_battle_are_read_only(self):
        Library.open(Path(os.environ.get("MAAFW_BINARY_PATH", Path(maa.__file__).parent / "bin")))
        Tasker.set_log_dir("")
        Tasker.set_stdout_level(LoggingLevelEnum.Off)
        resources = Resource()
        resources.use_cpu()
        for layer in ("base", "cn"):
            self.assertTrue(resources.post_bundle(ROOT / "assets/resource" / layer).wait().succeeded)
        overlay = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write_json(overlay / "pipeline/识别当前关卡.json", QUEST_LOOKUP_PIPELINE)
        self.assertTrue(resources.post_bundle(overlay).wait().succeeded)
        resources.register_custom_action("inspect_current_quest", self.action)
        controller = MemoryController(np.zeros((720, 1280, 3), np.uint8))
        self.assertTrue(controller.post_connection().wait().succeeded)
        tasker = Tasker()
        self.assertTrue(tasker.bind(resources, controller))
        self.addCleanup(lambda: tasker.post_stop().wait())
        self.enterContext(patch.object(lookup, "instance_root", return_value=ROOT / "assets"))
        for page, matched, expected in (
            ("interlude/cn_map_free_only_live", True, ["自由本", "黑森林", "15 AP", "93000211", "第 3 小节"]),
            ("interlude/cn_map_interlude", False, ["唯一", "任务开始"]),
            ("battle_preset_fallback_cn/main_after_cancel", False, ["战斗", "直接运行", "普通周回"]),
            ("strengthening/cn_list", False, ["关卡详情"]),
        ):
            with self.subTest(page=page):
                self.progress.reset_mock()
                controller.image = cv2.imdecode(np.fromfile(ROOT / f"tests/fixtures/{page}.png", np.uint8), 1)
                job = tasker.post_task(QUEST_LOOKUP, {"资源包配置": {"attach": {"resource_package": "cn"}}}).wait()
                self.progress.assert_called_once()
                message = self.progress.call_args.args[0]
                self.assertEqual(job.succeeded, matched, message)
                self.assertEqual(controller.inputs, 0)
                for text in expected:
                    self.assertIn(text, message)
                if not matched:
                    self.assertNotIn("关卡 ID", message)

    def test_confirmation_uses_bundled_event_only_while_open(self):
        frame = {"screen": "confirm", "lines": ["最终物资补给作战 III", "AP40"]}
        self.enterContext(patch.object(lookup, "inspect_quest_frame", return_value=frame))
        for moment, available in ((1796277599, False), (1796277600, True), (1796882400, False)):
            with self.subTest(at=moment), patch.object(quest_match, "time", SimpleNamespace(time=lambda: moment)):
                self.assertEqual(self.action.run(self.context, None).success, available)
                message = self.progress.call_args.args[0]
                if available:
                    for field in ("活动本", "最终物资补给作战", "40 AP", "94151103", "第 1 小节"):
                        self.assertIn(field, message)
                else:
                    self.assertNotIn("关卡 ID", message)

    def test_confirmation_shows_resources_and_formation_retains_only_its_own_cost(self):
        confirm = dict(screen="confirm", lines=["赏金猎人数光年", "AP40", "风暴罐"],
                       screenLimits=dict(apCurrent=150, apMax=150, podsCost=1, podsCurrent=7))
        formation = dict(screen="formation", lines=[], screenLimits=dict(costUsed=91, costMax=113))
        with patch.object(lookup, "inspect_quest_frame", side_effect=[confirm, formation]):
            self.assertTrue(self.action.run(self.context, None).success)
            for text in ("94137201", "阿拉伯半岛", "当前 AP 150/150", "可刷 3 场", "持有 7 个"):
                self.assertIn(text, self.progress.call_args.args[0])
            self.assertFalse(self.action.run(self.context, None).success)
            self.assertIn("队伍 COST 91/113，上限 113", self.progress.call_args.args[0])
            self.assertNotIn("关卡 ID", self.progress.call_args.args[0])

    def test_support_or_formation_never_guesses_the_quest(self):
        with patch.object(lookup, "resolve_current_quest") as match:
            for screen in ("support", "formation"):
                frame = {"screen": screen, "lines": []}
                with patch.object(lookup, "inspect_quest_frame", return_value=frame):
                    self.assertFalse(self.action.run(self.context, None).success)
                    self.assertIn("直接运行", self.progress.call_args.args[0])
            match.assert_not_called()

    def test_only_explicit_refresh_precedes_one_fresh_capture_and_offline_lookup(self):
        frame = {"screen": "detail", "lines": ["黑森林", "AP15", "永续疯狂帝国七丘之城"]}
        self.enterContext(patch.object(lookup, "inspect_quest_frame", return_value=frame))
        for enabled in (False, "true", 1, True):
            with self.subTest(enabled=enabled), patch.object(lookup, "refresh_quest_index") as refresh, \
                    patch.object(lookup, "resolve_current_quest", wraps=lookup.resolve_current_quest) as resolve:
                def node(name):
                    return {"attach": {"resource_package": "cn"} if name == "资源包配置"
                            else {"refresh_quest_index": enabled}}

                self.context.get_node_data = node
                self.controller.reset_mock()
                calls = Mock()
                calls.attach_mock(refresh, "refresh")
                calls.attach_mock(self.controller.post_screencap, "capture")
                self.assertTrue(self.action.run(self.context, None).success)
                self.controller.post_screencap.assert_called_once()
                if enabled is True:
                    refresh.assert_called_once_with(project_root=self.root, force=True)
                    self.assertEqual(calls.mock_calls[0][0], "refresh")
                else:
                    refresh.assert_not_called()
                resolve.assert_called_once_with(frame["lines"], project_root=self.root, offline=True)

    def test_new_event_lookup_saves_only_public_directory_and_works_after_network_error(self):
        self.context.get_node_data = lambda _: {"attach": {"resource_package": "cn", "refresh_quest_index": True}}
        now = quest_match.read_index(quest_match.BUNDLED)["updated"] + 3600
        clock = SimpleNamespace(time=lambda: now)
        self.enterContext(patch.object(quest_catalog, "time", clock))
        self.enterContext(patch.object(quest_match, "time", clock))
        responses = {
            quest_catalog._WARS: [{"id": 7654, "eventName": "海滨祭", "eventId": 120345}],
            quest_catalog._PHASES: [{
                "id": 98765432, "name": "前往海滨祭", "warId": 7654, "phase": 2,
                "type": "event", "afterClear": "repeatLast", "consumeType": "ap", "consume": 35,
                "openedAt": now - 3600, "closedAt": now + 3600,
            }],
        }
        frame = {"screen": "confirm", "lines": ["前往海滨祭", "AP35"]}
        self.enterContext(patch.object(lookup, "inspect_quest_frame", return_value=frame))
        with patch.object(quest_catalog, "_fetch", side_effect=responses.__getitem__) as fetch:
            self.assertTrue(self.action.run(self.context, None).success)
            self.assertCountEqual([call.args[0] for call in fetch.call_args_list], list(responses))
            self.assertIn("98765432", self.progress.call_args.args[0])
            # A correction during the 15-minute window must be visible immediately.
            now += 1
            responses[quest_catalog._PHASES][0]["id"] = 98765433
            self.assertTrue(self.action.run(self.context, None).success)
            self.assertEqual(fetch.call_count, 4)
            self.assertIn("98765433", self.progress.call_args.args[0])
        cache = quest_catalog._cache(self.root)
        self.assertEqual([p for p in self.root.rglob("*") if p.is_file()], [cache])
        snapshot = cache.read_bytes()
        now += 1
        with patch.object(quest_catalog, "_fetch", side_effect=OSError("offline")):
            self.assertTrue(self.action.run(self.context, None).success)
            self.assertIn("继续查询本机目录", self.progress.call_args_list[-2].args[0])
            self.assertIn("98765433", self.progress.call_args.args[0])
            self.assertEqual(snapshot, cache.read_bytes())

    def test_cancel_during_refresh_does_not_capture(self):
        self.context.get_node_data = lambda _: {"attach": {"resource_package": "cn", "refresh_quest_index": True}}
        with patch.object(lookup, "refresh_quest_index", side_effect=lambda **_: setattr(self.context.tasker, "stopping", True)):
            self.assertFalse(self.action.run(self.context, None).success)
            self.controller.post_screencap.assert_not_called()

    def test_stopped_wrong_server_or_failed_capture_never_reads_old_pixels(self):
        self.context.tasker.stopping = True
        self.assertFalse(self.action.run(self.context, None).success)
        self.context.tasker.stopping = False
        with patch.object(self.context, "get_node_data", return_value={"attach": {"loaded_resource_package": "base"}}):
            self.assertFalse(self.action.run(self.context, None).success)
            self.assertIn("仅支持国服", self.progress.call_args.args[0])
        self.controller.post_screencap.assert_not_called()
        self.job.succeeded = False
        self.assertFalse(self.action.run(self.context, None).success)
        self.controller.post_screencap.assert_called_once()
        self.job.get.assert_not_called()
