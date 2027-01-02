"""CN grand quest navigation with local metadata and synthetic OCR frames."""
from datetime import datetime
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, call, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from battle_editor.farm import routes
from farm_route_action import LogTour


def quest(**changes):
    return {
        "id": 94146831, "phase": 1, "warId": 8399, "name": "冠位钻研战〔枪兵〕 Ⅰ",
        "type": "event", "afterClear": "repeatLast", "recommendLv": "100",
        "extraDetail": {"isUseGrandBoard": 1}, "openedAt": 0, "closedAt": 4102444800,
        "consume": 40, "consumeType": "apAndItem",
        "consumeItem": [{"item": {"id": 49, "type": "stormpod"}, "amount": 1}], **changes,
    }


def word(text, y=125, x=790, width=240, score=.98):
    return dict(text=text, box=[x, y, width, 24], score=score)


TITLE = "冠位钻研战〔枪兵〕Ⅰ"
OTHER = "冠位钻研战〔枪兵〕Ⅱ"
CARD = [word(TITLE), word("AP ４０", 201, width=70)]
DIALOG = [word(TITLE, 165, 495)]


class GrandRoute(unittest.TestCase):
    def setUp(self):
        self.day = routes.cn_day()
        self.stage = routes.grand_stage(quest(), self.day)

    def test_same_class_and_rank_do_not_imply_same_fee(self):
        early = routes.grand_stage(quest(id=94146801, consumeType="ap", consumeItem=[]), self.day)
        self.assertEqual(early["name"], self.stage["name"])
        self.assertEqual((early["ap"], early["stormPods"]), (40, 0))
        self.assertEqual((self.stage["ap"], self.stage["stormPods"]), (40, 1))
        for change in (
            dict(id=94146800), dict(id=94148900), dict(id=94163702), dict(phase=2),
            dict(warId=8396), dict(name=TITLE + "I"), dict(recommendLv="100+"),
            dict(extraDetail={}), dict(afterClear="close"), dict(isNpcOnly=True),
            dict(consume=20), dict(consumeType="ap"), dict(consumeItem=[]),
            dict(consumeItem=[{"item": {"id": 50, "type": "stormpod"}, "amount": 1}]),
            dict(consumeItem=[{"item": {"id": 49, "type": "stormpod"}, "amount": 2}]),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                routes.grand_stage(quest(**change), self.day)

    def test_exact_beijing_open_and_close_times(self):
        with patch.object(routes, "datetime") as clock:
            now = datetime(2026, 12, 20, 15, tzinfo=routes.CN_ZONE)
            clock.now.return_value = now
            stamp = int(now.timestamp())
            day = now.date().isoformat()
            self.assertEqual(routes.grand_stage(quest(openedAt=stamp), day), self.stage)
            clock.now.assert_called_with(routes.CN_ZONE)
            for changed, date in ((dict(closedAt=stamp), day), (dict(openedAt=stamp + 1), day),
                                  ({}, "2026-12-21")):
                with self.assertRaises(ValueError):
                    routes.grand_stage(quest(**changed), date)

    def test_seven_classes_and_both_extra_groups_use_bounded_class_navigation(self):
        rows = [r for r in routes.common_team_catalog()["quests"] if r["label"].startswith("冠位研钻战 ")]
        self.assertEqual(len(rows), 77)
        for row in rows:
            with self.subTest(row=row["id"]):
                group = row["classId"]
                war, title, _ = routes.GRAND_WARS[group]
                name = f"冠位钻研战〔{title}〕 " + row["label"].split()[-1]
                q = quest(id=row["questIds"][0], warId=war, name=name, recommendLv=row["difficulty"])
                stage = routes.grand_stage(q, self.day)
                entry, (override,), target = routes.navigation(ROOT, stage)
                self.assertEqual(entry, "冠位戴冠战-开始")
                self.assertEqual(target, stage)
                self.assertEqual(override["冠位戴冠战-职介"]["template"], [f"grand/grand_{group}.png"])
                self.assertEqual(override["冠位戴冠战-进入副本"]["max_hit"], 1)
                self.assertEqual(override["戴冠战-先下滑到最下面"]["action"]["type"], "DoNothing")
                self.assertEqual(routes.grand_card([word(name), CARD[1]], target), (910, 137))
        for change in (dict(grandClass="saber"), dict(difficulty="100+"), dict(name=".*"),
                       dict(questId=94146832), dict(ap=1), dict(stormPods=False)):
            with self.assertRaises(ValueError):
                routes.navigation(ROOT, dict(self.stage, **change))

    def test_exact_title_and_ap_from_same_row_only(self):
        split = [word("冠位钻研战【枪兵】", width=200), word("Ｉ", x=1001, width=29),
                 word("AP", 201, width=34), word("40", 202, x=831)]
        self.assertEqual(routes.grand_card(split, self.stage), (910, 137))
        split[1].update(text="I", score=.49)
        self.assertEqual(routes.grand_card(split, self.stage, lambda _: [word("冠位钻研战〔枪兵〕Ι")]), (910, 137))
        one = [split[0], word("1", x=1018, width=12, score=.66), *split[2:]]
        self.assertIsNone(routes.grand_card(one, self.stage))
        self.assertEqual(routes.grand_card(one, self.stage, lambda _: [word(TITLE)]), (910, 137))
        for text in (TITLE + "I", TITLE.replace("Ⅰ", "ⅥI")):
            self.assertIsNone(routes.grand_card(split, self.stage, lambda _: [word(text)]))
        for words in ([word(OTHER), CARD[1]], [CARD[0], word("AP ４０", 350)],
                      [CARD[0], word("AP20", 201)], [CARD[0], word("AP40", 201, score=.65)]):
            self.assertEqual(routes.grand_card(words, self.stage), (-1, -1))
        for words in ([word("冠位钻研战〔剑士〕Ⅰ"), CARD[1]], [word(TITLE, score=.65), CARD[1]], []):
            self.assertIsNone(routes.grand_card(words, self.stage))
        with self.assertRaisesRegex(ValueError, "多个"):
            routes.grand_card([*CARD, word(TITLE, 300), word("AP40", 376)], self.stage)

    def test_missing_rank_needs_independent_confirmation_and_never_overrides_a_conflict(self):
        check = Mock(return_value=True)
        missing = word(TITLE[:-1], x=460)
        for items in ([word(OTHER, x=460)], [word("冠位钻研战〔骑兵〕", x=460)],
                      [missing, word("AP20", 301)], [missing, word("风暴罐×2", 301)]):
            self.assertFalse(routes.grand_dialog(items, self.stage, check_header=check))
        check.assert_not_called()
        self.assertFalse(routes.grand_dialog([missing], self.stage))
        self.assertTrue(routes.grand_dialog([missing], self.stage, check_header=check))
        check.assert_called_once_with()
        check.return_value = False
        self.assertFalse(routes.grand_dialog([missing], self.stage, check_header=check))

    def test_extra_group_element_and_rank_must_match_again_in_dialog(self):
        name = "冠位钻研战〔额外职阶Ⅰ〕 火Ⅰ"
        target = routes.grand_stage(quest(id=94148931, warId=8402, name=name), self.day)
        wrong_group = "冠位钻研战〔额外职阶Ⅱ〕 水Ⅰ"
        self.assertIsNone(routes.grand_card([word(wrong_group), CARD[1]], target))
        self.assertTrue(routes.grand_dialog([word(name, x=520)], target))
        for title in (wrong_group, name + "I", name.replace("火", "地"), name.replace("火", "")):
            self.assertFalse(routes.grand_dialog([word(title, x=520)], target))
        self.assertFalse(routes.grand_dialog([word(name, x=520), word("AP20", 301)], target))
        one = [word(name, x=520), word("风暴罐×1", 301)]
        self.assertTrue(routes.grand_dialog(one, target))
        self.assertFalse(routes.grand_dialog(one, dict(target, stormPods=0)))
        self.assertFalse(routes.grand_dialog([word(name, x=520), word("风暴罐×2", 301)], target))


class GrandScreen(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.scanner = scanner = Mock()
        scanner.context.get_hit_count.return_value = 1
        scanner.context.run_recognition.return_value = Mock(hit=True, box=[790, 506, 118, 28])
        scanner.context.run_recognition_direct.side_effect = lambda kind, options, im: (im, options.only_rec)
        scanner._marker.side_effect = lambda node, im: node == {
            "dialog": "戴冠战-确定弹窗有打开", "support": "冠位戴冠战-助战确认",
            "empty": "风暴罐不足", "ap": "戴冠战-体力不足",
        }.get(im)
        self.tour = LogTour(scanner, root.name, "identify")
        self.tour.tap = Mock()
        self.day = routes.cn_day()
        self.cache(quest())
        self.words = {"card": CARD, "dialog": DIALOG, "other": [word(OTHER), CARD[1]]}
        self.enterContext(patch("farm_route_action._ocr_items",
                                side_effect=lambda pair: self.words[pair[0]][:1 if pair[1] else None]))
        self.enterContext(patch("box_tour.time.sleep"))

    def cache(self, data):
        path = self.tour.root / "config/Farm/public/CN/quest" / f"{data['id']}_1.json"
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(json.dumps(data))
        self.stage = routes.grand_stage(data, self.day)

    def frames(self, *names):
        self.scanner._frame.side_effect = [n for n in names for _ in range(2)]

    def test_only_taps_stable_matching_card_and_confirm_button(self):
        self.frames("other", "card", "dialog", "support")
        self.assertEqual(self.tour.grand_select(self.stage, self.day), self.stage)
        self.scanner._move.assert_called_once()
        self.assertEqual(self.tour.tap.call_args_list, [call(910, 137), call(849, 520)])

    def test_missing_marker_or_changed_fee_stops_before_touching_list(self):
        self.scanner.context.get_hit_count.return_value = 2
        with self.assertRaisesRegex(ValueError, "入口"):
            self.tour.grand_select(self.stage, self.day)
        self.scanner.context.get_hit_count.return_value = 1
        with self.assertRaisesRegex(ValueError, "消耗"):
            self.tour.grand_select(dict(self.stage, stormPods=0), self.day)
        self.tour.tap.assert_not_called()
        self.scanner._move.assert_not_called()

    def test_no_ap_recovery_or_unconfirmed_pod_entry(self):
        for name in ("empty", "ap", "support"):
            self.tour.tap.reset_mock()
            self.frames("card", name)
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "风暴罐"):
                self.tour.grand_select(self.stage, self.day)
            self.tour.tap.assert_called_once_with(910, 137)

    def test_ap_only_edition_can_skip_dialog(self):
        self.cache(quest(id=94146801, consumeType="ap", consumeItem=[]))
        self.frames("card", "support", "support")
        self.assertEqual(self.tour.grand_select(self.stage, self.day), self.stage)
        self.tour.tap.assert_called_once_with(910, 137)
