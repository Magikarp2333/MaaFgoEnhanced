import unittest

from agent.modules.farm.lottery import is_lottery_quest


class LotteryQuestTests(unittest.TestCase):
    def test_catalog_and_phase_agree(self):
        for event, war in ((80549, 8397), (80586, 8408), (80363, 8368), (80363, 8372)):
            with self.subTest(event=event, war=war):
                self.assertTrue(is_lottery_quest({"eventId": event, "warId": war}))
                self.assertTrue(is_lottery_quest({"warId": war}))
        self.assertTrue(is_lottery_quest({"eventId": 80016}))

    def test_mixed_pool_counts_but_limited_rerun_does_not(self):
        self.assertTrue(is_lottery_quest({"eventId": 80306, "warId": 8358}))
        self.assertFalse(is_lottery_quest({"eventId": 80409, "warId": 8380}))
        self.assertFalse(is_lottery_quest({"warId": 8380}))

    def test_grand_ordeal_and_unknown_events_keep_bond_priority(self):
        for quest in ({"warId": 8399, "type": "event"}, {"warId": 401},
                      {"eventId": 80558}, {"kind": "event", "name": "最终物资补给作战 Ⅰ"},
                      {"eventId": 80549, "warId": 8408}, {"eventId": 80586, "warId": 401},
                      {"warId": [8408]}, {"eventId": "80586"}, {}):
            with self.subTest(quest=quest):
                self.assertFalse(is_lottery_quest(quest))
