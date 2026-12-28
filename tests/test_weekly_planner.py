"""Real offline weekly data and small, independently checkable ILP fixtures."""
from datetime import date
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from agent.battle_editor.box_management import BoxManagement
from agent.mission_solver.data_loader import weekly_entry
from agent.mission_solver.models import Mission, MissionCond, QuestPhase
from agent.mission_solver.solver import solve
from agent.mission_solver.weekly import plan_week
from tools.update_quest_data import weekly_schedule


class WeeklyTests(unittest.TestCase):
    def test_known_week_includes_unestimated_drops(self):
        plan = plan_week({"date": "2026-12-28"})
        self.assertEqual((plan["weekId"], plan["start"], plan["end"]), (100493, "2026-12-28", "2027-01-03"))
        self.assertEqual(plan["status"], "partial")
        self.assertEqual(plan["totalAP"], 27)
        self.assertEqual(plan["totalRuns"], sum(r["runs"] for r in plan["route"]))
        self.assertEqual([g["status"] for g in plan["goals"]].count("manual"), 2)
        for goal in plan["goals"]:
            predicted = sum(r["contribution"].get(goal["id"], 0) for r in plan["route"])
            if goal["status"] == "planned":
                self.assertGreaterEqual(predicted, goal["remaining"])
            else:
                self.assertEqual(predicted, 0)
        self.assertEqual(weekly_entry("CN", date(2026,12,27))[1]["id"],100492)

    def test_workshop_remaining_limits_and_handoff(self):
        args = dict(date="2026-12-28", remaining={"2003431":0, "2003432":7, "2003433":0,
                                                 "2003434":0, "2003435":0, "2003436":0},
                    questIds=[93000003], maxWarId=100)
        plan = BoxManagement.dispatch(SimpleNamespace(), "POST", "weekly", args)
        self.assertEqual(plan["status"], "planned")
        self.assertEqual((plan["totalRuns"], plan["totalAP"]), (1,4))
        self.assertEqual(plan["route"][0]["phase"], 3)
        self.assertEqual(plan["route"][0]["questId"], 93000003)
        args["remaining"]["2003432"] = 0
        self.assertEqual(plan_week(args)["status"], "done")
        args["remaining"]["2003431"] = 1
        self.assertEqual(plan_week(args)["status"], "unavailable")

    def test_reject_stale_or_malformed_progress(self):
        for values in ({"remaining":{"42":0}}, {"remaining":{"2003431":False}}, {"maxWarId":True},
                       {"remaining":{"2003431":16}}, {"questIds":[]}, {"questIds":[True]}, {"date":"2037-12-31"}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                plan_week({"date":"2026-12-28", **values})
        with self.assertRaises(ValueError):
            plan_week(region="jp")

    def test_no_event_substitute_or_ignored_constraints(self):
        with patch("agent.mission_solver.data_loader.load_master_missions_schedule",
                   return_value=[dict(id=200001,startedAt="2026-12-20",endedAt="2027-01-02")]):
            self.assertIsNone(weekly_entry("CN", date(2026,12,28))[1])
        quests = [QuestPhase(1, "A", 3, 100)]
        missions = [Mission(1,[MissionCond("quest",[q])]) for q in (1,2)]
        self.assertFalse(solve(quests, missions).plan)
        self.assertEqual(solve(quests, [Mission(2, [MissionCond("anyQuest",[0])])]).total_ap,6)

    def test_export_uses_china_midnight_and_ignores_placeholder(self):
        mission = dict(id=3, name="通关", conds=[dict(missionProgressType="clear",
            condType="missionConditionDetail",targetNum=2,details=[dict(missionCondType=31,targetIds=[0])])])
        week = dict(id=100493, startedAt=1798387200, endedAt=1798991999, missions=[mission])
        rows = weekly_schedule([week,dict(week,startedAt=2145888000,endedAt=2145888000)],"CN")
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["startedAt"],"2026-12-28")
        self.assertEqual(rows[0]["missions"][0]["conds"][0]["type"],"anyQuest")
