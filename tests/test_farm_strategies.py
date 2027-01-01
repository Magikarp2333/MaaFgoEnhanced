"""Exercise automatic quest strategies against a synthetic local account."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "tools"), str(ROOT / "tests")]

from battle_editor.box_accounts import bind
from battle_editor.farm import planner, routes
from battle_editor.farm.box import normalize_box
from battle_editor.farm.laplace import Rejected
from battle_editor.storage import EditorError
from test_farm_flow import sample_box


class AutomaticStrategyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with TemporaryDirectory() as root, patch("battle_editor.catalog.program_root", return_value=ROOT):
            cls.catalog = planner.build_catalog(root)
        stages = routes.available(ROOT, "2026-12-29")
        cls.stage = next(s for s in stages.values() if s["warId"] == 102)

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        home, _ = bind(self.root, "123456789012")
        self.path = home / "config/Farm/CN/box.json"
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps(sample_box()), encoding="utf8")
        self.enterContext(patch("battle_editor.bond_optimizer.program_root", return_value=ROOT))
        self.enterContext(patch.object(planner, "build_catalog", return_value=self.catalog))
        self.engine = self.enterContext(patch.object(planner, "Laplace"))
        self.public = self.enterContext(patch.object(planner, "PublicData"))
        self.native = dict(mode="reserve", autoStrategy="native")

    def test_speed_prefers_no_swap_then_fewer_operations_then_bond(self):
        def candidate(label, actions, effective):
            return dict(label=label, turns=[dict(actions=[dict(kind=k) for k in actions])],
                        forecast=dict(summary=dict(effective=effective, overflow=0)), margin=10, cost=87)

        results = [candidate("换人", ["swap", "np"], 400),
                   candidate("多技能", ["skill", "master", "np"], 300),
                   candidate("少羁绊", ["skill", "np"], 100),
                   candidate("少技能", ["skill", "np"], 200)]
        ordered = sorted(results, key=lambda r: planner._rank(r, speed=True))
        self.assertEqual([r["label"] for r in ordered], ["少技能", "少羁绊", "多技能", "换人"])
        self.assertEqual(min(results, key=planner._rank)["label"], "换人")

    def test_strategy_only_reorders_teams_that_pass_both_replays(self):
        stage = self.stage
        self.public.return_value.quest.return_value = (
            dict(warId=stage["warId"], consumeType="ap", consume=stage["ap"], name=stage["name"], bond=50), "CN")
        engine = self.engine.return_value
        engine.verify.return_value = [dict(damage=[dict(damage=3000, hp=1000)])]
        team = [dict(svtId=2300500), dict(svtId=100100), dict(svtId=604200, supportType="friend")]

        def candidate(label, actions):
            return dict(team=team, label=label, mysticCodeId=210,
                        turns=[dict(turn=1, mode="replace", actions=actions + [dict(kind="np", actor=1)])])

        pool = [candidate("多羁绊", [dict(kind="skill", actor=1, skill=1, target=None, enemy=None)]),
                candidate("少操作", []), candidate("复验失败", [])]
        self.enterContext(patch("battle_editor.farm.search.candidates", return_value=pool))
        for strategy, expected in ((None, "多羁绊"), ("bond", "多羁绊"), ("speed", "少操作")):
            with self.subTest(strategy=strategy):
                rotation = dict(mode="reserve", stage=stage)
                if strategy:
                    rotation["autoStrategy"] = strategy
                engine.verify.reset_mock()
                engine.verify.side_effect = [engine.verify.return_value] * 5 + [Rejected("清场失败")]
                scores = [dict(summary=dict(effective=score, overflow=0), warnings=[]) for score in (500, 100)]
                with patch.object(planner, "_forecast", side_effect=scores):
                    result = planner.plan(self.root, "cn", stage["questId"], stage["phase"], {}, rotation=rotation)
                self.assertEqual(engine.verify.call_count, 6)
                self.assertEqual(result["stats"]["passed"], 2)
                self.assertEqual(result["label"], expected)
                self.assertEqual(result["pinned"]["label"], expected)

    def test_native_later_chapter_keeps_verified_roster_and_replans_caps(self):
        with self.assertRaisesRegex(Rejected, "原生周常"):
            planner.weekly_team(self.root, self.stage, {}, dict(mode="reserve"))
        result = planner.weekly_team(self.root, self.stage, {"attacker": 2300500}, self.native)
        data = result["data"]
        self.assertEqual(data["actions"], [])
        self.assertEqual(data["_maaWeekly"]["questId"], self.stage["questId"])
        self.assertNotIn("_maaFarm", data)
        self.assertEqual(result["pinned"]["team"][0]["svtId"], 2300500)
        pinned = dict(self.native, pinned=result["pinned"])
        with self.assertRaisesRegex(Rejected, "核心"):
            planner.weekly_team(self.root, self.stage, {"exclude": [2300500]}, pinned)
        changed = planner.weekly_team(self.root, self.stage, {"exclude": [2300500]}, dict(pinned, mode="replan"))
        team = changed["data"]["team"]
        owned = planner._owned_ids(team)
        self.assertEqual(len(owned), 5)
        self.assertNotIn(2300500, owned)
        self.engine.assert_not_called()
        self.public.assert_not_called()

    def test_native_daily_can_use_verified_in_memory_box_without_modifying_files(self):
        before = self.path.read_bytes()
        raw = sample_box()
        del raw["supports"]
        raw["servants"][0].update(bond_level=10, bond_limit=10)
        box = planner.with_default_supports(normalize_box(raw))
        stage = routes.daily_stages(ROOT, "2026-12-29")[94061640]
        with patch.object(planner, "_account", side_effect=AssertionError):
            data = planner.weekly_team(self.root, stage, {}, self.native, box=box)["data"]
        self.assertNotIn(2300500, planner._owned_ids(data["team"]))
        self.assertEqual(self.path.read_bytes(), before)
        self.engine.assert_not_called()
        self.public.assert_not_called()

    def test_native_rejects_grand_unknown_stages_and_invalid_rosters(self):
        for stage in (dict(self.stage, grandClass="rider"),
                      dict(self.stage, questId=94149831, phase=1), dict(self.stage, warId=8999)):
            with self.assertRaises(Rejected):
                planner.weekly_team(self.root, stage, {}, self.native)
        for options in (dict(costLimit=1), dict(exclude=[2300500, 604200, 100100, 200100]),
                        dict(mysticCodeId=1), dict(attacker=100100, exclude=[100100])):
            with self.subTest(options=options), self.assertRaises((Rejected, EditorError)):
                planner.weekly_team(self.root, self.stage, options, self.native)
