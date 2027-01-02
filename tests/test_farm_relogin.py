"""Synthetic CN support-error recovery. No game, storage or connected controller."""
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import Mock, call, patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "agent")]
from custom import farm_relogin as login


TIP = {"markers": ["开始游戏"], "words": {"请点击游戏界面": (638, 669), "从者": (640, 44)}}
TITLE = {"words": {"点击屏幕": (639, 540), "清除缓存": (117, 579)}}
FRIEND = {"words": {"友情点数": (638, 38), "持有友情点数:0点": (640, 560), "关闭": (271, 626),
                    "支援编队": (510, 620), "友情点召唤": (1008, 620)}}
NEWS = {"markers": ["关闭公告"], "words": {"游戏公告": (640, 32)}}
RETRY = {"markers": ["进本-断网重连按钮模板"], "box": (753, 538, 185, 50)}
HOME = {"home": True}


def words(image, roi, pattern):
    x, y, w, h = roi
    for text, point in image.get("words", {}).items():
        if re.fullmatch(pattern, text) and x <= point[0] < x+w and y <= point[1] < y+h:
            return point


class ReloginTests(unittest.TestCase):
    def setUp(self):
        tour = self.tour = Mock()
        tour.words.side_effect = words
        tour.at_home.side_effect = lambda im: im.get("home")
        tour.s._marker.side_effect = lambda name, im: name in im.get("markers", ())
        tour.s._text.side_effect = lambda im, roi: [im.get("body", "")]
        tour.s.context.run_recognition.side_effect = lambda name, im: Mock(
            hit=name == "进本-断网重连" and "box" in im, box=im.get("box"))
        self.enterContext(patch.object(login, "wait_if_paused", return_value=False))
        self.clock = self.enterContext(patch.object(login, "time"))
        self.clock.monotonic.side_effect = range(1000)

    def play(self, *frames, timeout=120):
        self.tour.s._frame.side_effect = frames
        login.recover_terminal(self.tour, timeout=timeout)
        self.tour.s.context.run_task.assert_not_called()

    def test_existing_error_already_exited_then_loading_title_points_and_terminal(self):
        stale = {"markers": ["全局-支援不存在"]}
        connecting = dict(TITLE, body="正在连接")
        self.play(stale, stale, TIP, TIP, {}, TITLE, TITLE, connecting, connecting,
                  FRIEND, FRIEND, HOME, {}, HOME, HOME)
        self.assertEqual(self.tour.tap.call_args_list, [call(638, 669), call(639, 540), call(271, 626)])
        self.assertEqual(self.tour.s._frame.call_count, 15)

    def test_retries_only_verified_login_connection_once_and_closes_announcement(self):
        self.play(TITLE, TITLE, RETRY, RETRY, RETRY, RETRY, NEWS, NEWS, HOME, HOME)
        self.assertEqual(self.tour.tap.call_args_list, [call(639, 540), call(845, 563), call(1245, 37)])

    def test_does_not_retry_quest_or_unverified_dialog(self):
        with self.assertRaisesRegex(RuntimeError, "禁止重试"):
            self.play(RETRY)
        self.tour.tap.assert_not_called()
        button_only = {"markers": RETRY["markers"]}
        self.play(TITLE, TITLE, button_only, button_only, HOME, HOME)
        self.tour.tap.assert_called_once_with(639, 540)
        with self.assertRaisesRegex(RuntimeError, "按钮位置异常"):
            self.play(TITLE, TITLE, dict(RETRY, box=(0, 0, 15, 15)))

    def test_unknown_or_unstable_prompts_do_not_authorize_taps(self):
        for image in ({"markers": ["开始游戏"], "words": {"请点击游戏界面": (638, 669)}},
                      {"words": {"点击屏幕": (639, 540)}}, {"markers": ["关闭公告"]},
                      {"words": {"关闭": (271, 626), "友情点数": (638, 38)}},
                      {"words": dict(FRIEND["words"], 关闭=(1008, 620))}):
            with self.subTest(image=image):
                self.play(image, image, TIP, {}, TITLE, FRIEND, HOME, HOME)
        self.tour.tap.assert_not_called()

    def test_account_battle_reentry_and_purchase_prompts_always_stop(self):
        for body in ("切换账号", "请输入验证码", "是否继续战斗", "战斗中断", "续关", "任务完成", "兑换", "消耗AP"):
            with self.subTest(body=body), self.assertRaises(RuntimeError):
                self.play(TITLE, dict(TITLE, body=body))
        for marker in login._BATTLE:
            with self.subTest(marker=marker), self.assertRaisesRegex(RuntimeError, "战斗或结算"):
                self.play(TITLE, dict(TITLE, markers=[marker]))
        self.tour.tap.assert_not_called()

    def test_stuck_or_stopped_login_never_repeats_the_title_tap(self):
        with self.assertRaisesRegex(RuntimeError, "超时"):
            self.play(*[TITLE]*10, timeout=12)
        self.tour.tap.assert_called_once_with(639, 540)
        self.tour.s._check.side_effect = [None, RuntimeError("已停止")]
        with self.assertRaisesRegex(RuntimeError, "已停止"):
            self.play(TITLE, TITLE)
        self.tour.tap.assert_called_once_with(639, 540)
