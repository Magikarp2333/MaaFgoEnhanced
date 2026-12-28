"""Synthetic 720p button profiles. No account images or device access."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from battle.perception import battle_hud as hud


def button(pulse=False):
    # The background is bright enough that the outside gap is inconclusive.
    tile = np.full((80, 80, 3), 100, np.uint8)
    tile[15:65, 15:65:2] = 210
    tile[11:56, [8, 71]] = 255 if pulse else 180
    tile[11:56, [11, 68]] = 25
    tile[7] = 254
    tile[9] = 235 if pulse else 40
    tile[70:72] = 255 if pulse else 172
    tile[72] = 230 if pulse else 50
    tile[73] = 145 if pulse else 55
    tile[74:] = 220 if pulse else 140
    return tile


def read(tile, y=580):
    frame = np.zeros((720, 1280, 3), np.uint8)
    frame[y-40:y+40, 34:114] = tile
    return hud._skill(frame, 74, y, hud._digits("CN"))


class SkillRimTests(unittest.TestCase):
    def test_np_glow_must_preserve_continuous_lower_edge(self):
        tile = button()
        tile[70:72, 14:40] = 230
        tile[72, 14:40] = 172
        self.assertEqual(read(tile), (True, 0, None))
        # A white patch interrupting one column cannot wrap around as a
        # positive unsigned contrast and confirm an obscured button.
        tile[72, 30] = 255
        self.assertIsNone(read(tile)[0])

    def test_ready_profiles_are_specific_to_servant_buttons(self):
        for pulse in (False, True):
            with self.subTest(pulse=pulse):
                self.assertEqual(read(button(pulse)), (True, 0, None))
                self.assertIsNone(read(button(pulse), y=311)[0])

    def test_partial_occlusions_and_impostors_remain_unknown(self):
        for pulse in (False, True):
            for name, area in (
                ("upper gap", np.s_[7, 26:30]),
                ("cooldown over lower edge", np.s_[70:72, 52:58]),
                ("covered icon quadrant", np.s_[15:40, 15:40]),
                ("lost side", np.s_[:, 4:14]),
            ):
                tile = button(pulse)
                tile[area] = 100
                with self.subTest(pulse=pulse, area=name):
                    self.assertIsNone(read(tile)[0])

    def test_digit_evidence_and_seals_take_precedence(self):
        for evidence in ((False, 2, True), (None, None, True), (False, None, True)):
            with patch.object(hud, "_cooldown_evidence", return_value=evidence):
                self.assertEqual(read(button())[:2], evidence[:2])
        available, cooldown, _ = read(button())
        skill = dict(available=available, cooldown=cooldown)
        seal = dict(source="status_template", score=.99, name="技能封印")
        hud.apply_skill_seals({"servants": [{"slot": 1, "skills": [skill]}]},
                              {"servants": [{"slot": 1, "statuses": [seal]}]})
        self.assertEqual(skill, dict(available=False, cooldown=0, blockedReason="skill_seal"))
