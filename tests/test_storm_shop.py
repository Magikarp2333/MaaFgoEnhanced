"""Replay bounded CN shop interactions with synthetic text, no screenshots or ADB."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, call, patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]

from battle_editor.farm.routes import cn_day
from storm_shop import Offer, PodShop, Row, BUTTONS, number


class ShopTests(unittest.TestCase):
    def setUp(self):
        self.tour = Mock()
        self.shop = PodShop(self.tour)
        self.offer = Offer(40, 510)
        self.shop.row = Row(286, self.offer, 0)
        self.frame = np.zeros((720, 1280, 3), np.uint8)
        self.frame[620:677, 180:244, 1] = 225
        self.frame[361:421, 1025:1087, 1] = 225
        self.frame[199:259, 771:831, 1] = 225
        self.frame[580:613, 360:940] = 220
        self.shop._title = Mock(return_value=True)
        self.shop._words = Mock(return_value=[("风暴罐", 731, 266, 101, 40)])
        self.tour.s._marker.return_value = False
        self.words = {
            (33, 570): "所持数", (245, 637): "510", (253, 639): "510",
            (571, 385): "持有0", (681, 385): "0", (730, 318): "兑换【执行关卡道具】",
            (898, 378): "40次", (1094, 378): "10",
            (350, 566): "取消", (695, 570): "交换", (447, 100): "风暴罐",
            (315, 223): "持有0", (425, 223): "0", (474, 156): "兑换【执行关卡道具】",
            (644, 216): "40次", (839, 216): "10", (983, 309): "9", (979, 265): "最大",
            (324, 382): "需要魔力棱镜", (844, 382): "90个", (324, 460): "交换风暴罐", (844, 460): "9个",
        }
        self.shop._line = lambda image, roi: self.words.get(roi[:2], "")
        self.enterContext(patch("storm_shop._matches", return_value=True))
        self.shop.name = None
        self.enterContext(patch("storm_shop.time.sleep"))

    def test_sold_out_must_be_explicit_price_and_currency_verified(self):
        read = lambda: self.shop._row(self.frame)
        self.assertEqual(read(), self.shop.row)
        with patch.dict(self.words, {(898, 378): "售罄"}):
            self.assertEqual(read().offer.remaining, 0)
        for key, text in (((898, 378), ""), ((898, 378), "30日"), ((1094, 378), "100"),
                          ((245, 637), "511"), ((571, 385), "持有1"), ((730, 318), "兑换【牵绊提升道具】")):
            with self.subTest(key=key, text=text), patch.dict(self.words, {key: text}):
                self.assertIsNone(read())
        self.frame[361:421, 1025:1087] = (40, 200, 230)
        self.assertIsNone(read())
        self.assertEqual(number("6,051"), 6051)
        for bad in ("10个", "001", "-1", "1.0", "1,2", "O", ""):
            self.assertIsNone(number(bad))

    def test_missing_duplicate_or_rare_prism_is_not_a_target(self):
        self.shop._words.return_value = [("稀有魔力棱镜交换", 889, 470, 216, 32)]
        self.assertIsNone(self.shop._prisms(self.frame))
        self.assertIs(self.shop._row(self.frame), False)
        self.shop._words.return_value = [("风暴罐", 731, 266, 100, 40), ("风暴罐", 731, 427, 100, 40)]
        with self.assertRaises(ValueError):
            self.shop._row(self.frame)

    def test_wrong_item_amount_currency_balance_or_maximum_rejected(self):
        self.tour.s._marker.side_effect = lambda key, im: key == BUTTONS[1]
        read = lambda: self.shop._dialog(self.frame, self.offer, 9)
        self.assertEqual(read(), 597)
        for key, text in (((447, 100), "占星茶壶"), ((324, 382), "需要稀有魔力棱镜"),
                          ((324, 460), "交换占星茶壶"), ((844, 382), "900个"),
                          ((844, 460), "8个"), ((644, 216), "30次"), ((839, 216), "1"),
                          ((315, 223), "持有1"), ((983, 309), "8"), ((695, 570), "购买")):
            with self.subTest(key=key, text=text), patch.dict(self.words, {key: text}):
                self.assertIsNone(read())
        self.frame[580:613, 698:940] = 102
        self.assertIsNone(read())
        self.tour.tap.assert_not_called()

    def test_prepare_nine_checks_each_increment_and_confirm_is_one_shot(self):
        self.tour.s._frame.return_value = self.frame
        self.shop._dialog = Mock(return_value=597)
        self.shop.prepare(self.offer, 9)
        self.assertEqual([c.args[2] for c in self.shop._dialog.call_args_list],
                         [n for n in range(1, 10) for _ in range(2)])
        self.assertEqual(self.tour.tap.call_args_list, [call(859, 334)] + [call(909, 328, .35)] * 8)
        self.tour.s._marker.return_value = True
        self.shop._words.return_value = [("风暴罐交换完成", 530, 300, 220, 40)]
        self.shop._locate = Mock(return_value=Row(286, Offer(31, 420), 9))
        check = Mock()
        self.assertEqual(self.shop.confirm(self.offer, 9, cn_day(), check), Offer(31, 420))
        check.assert_called_once()
        with self.assertRaises(ValueError):
            self.shop.confirm(self.offer, 9, cn_day(), check)
        self.assertEqual(self.tour.tap.call_args_list[-2:], [call(811, 597), call(640, 560)])

    def test_stale_grant_or_unstable_reads_never_pay(self):
        self.tour.s._frame.return_value = self.frame
        self.shop.selected = (self.offer, 9, 597)
        self.shop._dialog = Mock(return_value=597)
        with self.assertRaises(ValueError):
            self.shop.confirm(self.offer, 9, "2001-01-01", Mock())
        with self.assertRaises(ValueError):
            self.shop.confirm(self.offer, 9, cn_day(), Mock(side_effect=ValueError("账号变更")))
        self.shop._dialog.side_effect = [597, None, 488]
        with patch("storm_shop.time.monotonic", side_effect=[0, 1, 2, 3, 9]), self.assertRaises(RuntimeError):
            self.shop.confirm(self.offer, 9, cn_day(), Mock())
        self.tour.tap.assert_not_called()
