"""固定三助战例外仅限本场，绝不放宽其他限制或执行编队操作。"""
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in ("tests", "agent", "agent/custom")]
from formation_test_support import formation
from battle.runtime.bond_stop_state import bond_stops
from battle.runtime.formation_session import sessions, session_override
import story_bond as party


def rows():
    front = [NS(slot=i, status="identified", servant_id=str(sid), is_support=True, reason="")
             for i, sid in enumerate((305500, 1101900, 2301000), 1)]
    return front + [NS(slot=i, status="empty", servant_id=None, is_support=False,
                       reason="restricted_slot_locked") for i in (4, 5, 6)]


class StoryFixedSupports(unittest.TestCase):
    def setUp(self):
        self.root = 372068
        sid = sessions.begin(self.root)
        bond_stops.begin(self.root)
        bond_stops.battle_started(self.root, 1)
        self.addCleanup(sessions.finish, self.root)
        self.addCleanup(bond_stops.finish, self.root)
        self.nodes = session_override(sid)
        self.nodes["资源包配置"] = {"attach": {"loaded_resource_package": "cn"}}
        self.nodes["进本-编队处理"] = {"next": ["进本-点击队伍确认"]}
        ctx = Mock(tasker=NS(stopping=False))
        ctx.get_task_job.return_value = NS(job_id=self.root)
        ctx.get_node_data.side_effect = lambda key: self.nodes.get(key, {})
        self.ocr = ctx.run_recognition_direct
        self.ocr.return_value = NS(hit=True, best_result=NS(text="出击成员固定", score=.99))
        self.first, self.second = [np.zeros((720, 1280, 3), np.uint8) for _ in range(2)]
        self.markers = {"进本-队伍确认", "进本-限制编队确认开始", "主线限制-单骑出击", "主线限制-多个助战"}
        self.other = self.markers.copy()
        self.runner = NS(ctx=ctx, mode="native", current_restricted=False, rank_up=False,
                         frame=Mock(side_effect=[self.first, self.second]),
                         reco=lambda node, im: node in (self.markers if im is self.first else self.other))
        self.enterContext(patch.object(party, "_PartyEdit", side_effect=AssertionError("不得进入换人")))
        self.enterContext(patch.object(party, "AutoFormationFromChaldea"))
        self.reader = self.enterContext(patch.object(formation.FormationIdentityReader, "acquire")).return_value
        self.reader.read_frame.return_value = rows()

    def test_confirmed_supports_only_skip_one_battle_without_inputs(self):
        party.check_party(self.runner, "box")
        self.assertTrue(bond_stops.check_skipped(self.root))
        self.assertEqual(self.runner.frame.call_count, 2)
        self.assertEqual(self.ocr.call_count, 6)
        self.assertEqual(self.reader.read_frame.call_count, 2)
        self.runner.ctx.run_task.assert_not_called()
        self.runner.ctx.run_action.assert_not_called()
        self.runner.ctx.override_pipeline.assert_not_called()
        bond_stops.battle_started(self.root, 2)
        self.assertFalse(bond_stops.check_skipped(self.root))

    def test_ambiguous_or_changed_second_frame_never_skips(self):
        for index, update in ((0, dict(is_support=False)), (1, dict(status="unknown")),
                              (2, dict(servant_id="1101900")), (2, dict(servant_id="504500")),
                              (3, dict(reason="existing_empty_slot_heuristic")),
                              (4, dict(status="identified", servant_id="500800")),
                              (5, dict(is_support=None))):
            with self.subTest(index=index, update=update):
                changed = rows()
                vars(changed[index]).update(update)
                self.runner.frame.side_effect = [self.first, self.second]
                self.reader.read_frame.side_effect = [rows(), changed]
                with self.assertRaises(ValueError):
                    party.check_party(self.runner, "box")
                self.assertFalse(bond_stops.check_skipped(self.root))

    def test_unknown_costume_is_still_a_locked_support_not_an_identified_servant(self):
        guest = rows()
        guest[0] = NS(slot=1, status="unknown", servant_id=None, is_support=True,
                      reason="identity_score_or_margin_insufficient", best_candidate_id="403700")
        self.reader.read_frame.return_value = guest
        party.check_party(self.runner, "box")
        self.assertTrue(bond_stops.check_skipped(self.root))
        self.assertFalse(bond_stops.formation(self.root))
        self.runner.frame.side_effect = [self.first, self.second]
        guest[0].is_support = None
        with self.assertRaises(ValueError):
            party.check_party(self.runner, "box")

    def test_conflicting_restrictions_or_lost_start_are_blocking(self):
        for marker in ("主线限制-固定成员", "主线限制-空槽", "主线限制-未知从者", "进本-灰色变更配置",
                       "主线限制-单骑出击", "主线限制-多个助战", "进本-限制编队确认开始"):
            with self.subTest(marker=marker):
                self.runner.frame.side_effect = [self.first, self.second]
                self.other = self.markers ^ {marker}
                with self.assertRaises(ValueError):
                    party.check_party(self.runner, "check")
                self.assertFalse(bond_stops.check_skipped(self.root))

    def test_require_each_banner_even_when_all_six_identities_agree(self):
        for text, score in (("出击成员固定", .91), ("编队限制", .99)):
            self.ocr.side_effect = [self.ocr.return_value] * 5 + [NS(hit=True, best_result=NS(text=text, score=score))]
            self.runner.frame.side_effect = [self.first, self.second]
            with self.assertRaises(ValueError):
                party.check_party(self.runner, "reserve")
            self.assertFalse(bond_stops.check_skipped(self.root))

    def test_rank_and_fixed_plans_remain_restricted(self):
        self.runner.rank_up = True
        with self.assertRaises(ValueError):
            party.check_party(self.runner, "box")
        self.runner.rank_up = False
        self.nodes["原生自动战斗入口"] = {"action": {"param": {"custom_action_param": {"plan": {"turns": [1]}}}}}
        with self.assertRaisesRegex(ValueError, "固定作业"):
            party.check_party(self.runner, "box")
        self.assertFalse(bond_stops.check_skipped(self.root))
        self.ocr.assert_not_called()
