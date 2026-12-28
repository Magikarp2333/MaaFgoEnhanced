"""HUD uncertainty, sparse slots and read-only skill extraction."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from battle.core.enums import Scene
from battle.core.models import BattleState, Confidence, EnemyState, SkillState, ServantState
from battle.perception import battle_hud as hud


FRAME = np.zeros((720, 1280, 3), np.uint8)
PLANNED = (SkillState(True, Confidence(1., "plan:skip_cd")),) * 3


def state(scene=Scene.MAIN_BATTLE):
    return BattleState(scene, Confidence(1.), (), (), (),
                       (ServantState(1, PLANNED, Confidence(1.)),), PLANNED)


class BattleHudTests(unittest.TestCase):
    def test_known_seal_vetoes_readiness_without_inventing_cooldown_or_unhiding_controls(self):
        skills = [dict(available=True, cooldown=0), dict(available=False, cooldown=3),
                  dict(available=None, cooldown=None)]
        sample = {"servants": [{"slot": 2, "skills": skills}]}
        icon = dict(source="status_template", score=.94, name="技能封印")
        hud.apply_skill_seals(sample, {"servants": [{"slot": 1, "statuses": [icon]}]})
        self.assertTrue(skills[0]["available"])
        hud.apply_skill_seals(sample, {"servants": [{"slot": 2, "statuses": [icon]}]})
        self.assertEqual(skills[0], dict(available=False, cooldown=0, blockedReason="skill_seal"))
        self.assertEqual(skills[1:], [dict(available=False, cooldown=3), dict(available=None, cooldown=None)])

    def test_non_battle_or_bad_frame_or_stop_never_reads_hud(self):
        ctx = NS(tasker=NS(stopping=False), run_recognition=Mock())
        for scene, image in ((Scene.VICTORY, FRAME), (Scene.UNKNOWN, FRAME),
                             (Scene.MAIN_BATTLE, np.zeros((600, 800, 3), np.uint8)),
                             (Scene.MAIN_BATTLE, None)):
            sample = hud.read_hud(ctx, image, state(scene))
            self.assertFalse(sample["available"])
            self.assertIsNone(sample["wave"])
        ctx.tasker.stopping = True
        self.assertFalse(hud.read_hud(ctx, FRAME, state())["available"])
        ctx.run_recognition.assert_not_called()

    def test_numeric_grammar_range_and_recheck(self):
        for pattern, text, expected in (
            (hud._HP, ["1,204,400"], 1204400), (hud._HP, ["0"], 0),
            (hud._HP, ["11,23"], None), (hud._HP, ["9,9999"], None),
            (hud._HP, ["1.5,385", "15,385"], 15385), (hud._HP, ["1.5,385", "15,383"], None),
            (hud._NP, ["300%"], 300), (hud._NP, ["301%"], None),
            (hud._NP, ["-2%"], None), (hud._NP, ["60"], None),
            (hud._NP, ["0%"], 0), (hud._NP, ["6.0%", "60%"], 60),
            (hud._NP, ["6.0%", "80%"], None),
        ):
            with self.subTest(text=text), patch.object(hud, "_line", side_effect=text):
                self.assertEqual(hud._number(None, FRAME, (0, 20, 100, 20), pattern), expected)

    def test_empty_buttons_and_planned_skills_never_create_ready_values(self):
        ctx = NS(tasker=NS(stopping=False), run_recognition=Mock(return_value=NS(hit=False)),
                 get_node_data=lambda _: {"attach": {"loaded_resource_package": "cn"}})
        for scene in (Scene.MAIN_BATTLE, Scene.COMMAND_SELECTION):
            with patch.object(hud.perception, "occupied_frontline_slots", return_value=(1, 3)):
                row = hud.read_hud(ctx, FRAME, state(scene))
            json.dumps(row, allow_nan=False)
            self.assertEqual([item["slot"] for item in row["servants"]], [1, 3])
            self.assertIn("servants[3].hp", row["unknownFields"])
            self.assertIn("servants[3].skills[2].available", row["unknownFields"])
            self.assertIn("enemies", row["unknownFields"])
            self.assertIsNone(row["targetSlot"])
            self.assertIsNone(row["criticalStars"])
            self.assertTrue(all(s["available"] is None and s["cooldown"] is None
                                for s in row["masterSkills"] + row["servants"][0]["skills"]))

    def test_cn_counter_requires_agreement_and_a_visible_wave(self):
        for values, wave, expected in ((["10合", "1", "1"], (1, 1), 1),
                                        (["10合", "11", "1"], (1, 1), None),
                                        (["10合"], None, None), (["21回合"], (3, 3), 21)):
            with self.subTest(values=values), patch.object(hud, "_line", side_effect=values):
                self.assertEqual(hud._turn(None, FRAME, "CN", wave), expected)

    def test_wide_boss_secondary_counter_requires_its_label(self):
        for text, expected in (("剩余19,471,176", 19471176), ("19,471,176", None),
                               ("剩余19,471,17", None), ("剩余", None)):
            with self.subTest(text=text), patch.object(hud, "_line", return_value=text):
                self.assertEqual(hud._secondary_remaining(None, FRAME), expected)

    def test_occluded_double_row_hp_cannot_be_guessed_from_selected_crest(self):
        enemies = (EnemyState(5, True, False, Confidence(1.), double_row=True),)
        def match(node, image, *overrides):
            return NS(hit=node == hud.config.DOUBLE_ROW_ENEMY_TARGET_NODE.format(slot=3))

        with (patch.object(hud.perception, "_detect_enemies", return_value=enemies),
              patch.object(hud, "_number", side_effect=[None, 8888, None, None, 3205, None])):
            rows, target = hud._enemies(NS(run_recognition=match), FRAME)
            self.assertEqual(target, 3)
            self.assertEqual([(r["slot"], r["hp"]) for r in rows], [(3, None), (5, 3205)])

    def test_ambiguous_target_and_wide_boss_do_not_create_a_second_enemy(self):
        enemies = tuple(EnemyState(slot, True, True, Confidence(1.)) for slot in (1, 3))
        with (patch.object(hud.perception, "_detect_enemies", return_value=enemies),
              patch.object(hud, "_line", return_value="剩余19,425,337"),
              patch.object(hud, "_number", return_value=511498)):
            rows, target = hud._enemies(NS(run_recognition=lambda *_: NS(hit=False)), FRAME)
            self.assertIsNone(target)
            self.assertTrue(all(m["targeted"] is None for m in rows))
            rows, target = hud._enemies(NS(run_recognition=lambda *_: NS(hit=True)), FRAME)
            self.assertEqual((target, len(rows), rows[0]["layout"], rows[0]["hp"]), (1, 1, "wide", 511498))
            self.assertEqual(rows[0]["secondaryRemaining"], 19425337)

    def test_double_digit_cooldown_and_zero_without_tens(self):
        templates = hud._digits("JP")
        tile = np.full((41, 56, 3), 90, np.uint8)
        for digit, center, expected in ((0, 37, (False, None)), (1, 18, (False, 10))):
            _, icon, mask = templates[digit]
            h, w = icon.shape[:2]
            x = center - w // 2
            target = tile[5:5+h, x:x+w]
            target[mask != 0] = icon[mask != 0]
            self.assertEqual(hud._cooldown(tile, templates), expected)

    def test_occluded_wide_boss_cap_requires_both_continuous_rims(self):
        image = FRAME.copy()
        self.assertFalse(hud._wide_frame(image))
        image[35:37, 232:340] = 94
        self.assertFalse(hud._wide_frame(image))
        image[54:56, 232:340] = 50
        self.assertTrue(hud._wide_frame(image))
        image[35:37, 260:271] = 0
        self.assertFalse(hud._wide_frame(image))


if __name__ == "__main__":
    unittest.main()
