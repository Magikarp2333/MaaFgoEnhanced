"""Real CN and JP recognition on existing screenshots with an in-memory controller."""
import json
import unittest

import cv2
import numpy as np
from maa.custom_action import CustomAction
from maa.tasker import Tasker

from test_main_story_framework import FrameworkResources, ROOT, ScreenController
from battle.core.enums import Scene
from battle.core.models import BattleState, Confidence
from battle.perception.battle_hud import read_hud


class BattleHudFrameworkTests(FrameworkResources, unittest.TestCase):
    def replay(self, server, path, header=None):
        def load(path):
            return cv2.imdecode(np.fromfile(ROOT / path, np.uint8), cv2.IMREAD_COLOR)

        frame = cv2.resize(load(path), (1280, 720), interpolation=cv2.INTER_AREA)
        if header:
            crop = load("tests/fixtures/battle_enemy_targets/" + header)
            frame[:165, :750] = 0
            frame[:crop.shape[0], :crop.shape[1]] = crop
        controller = ScreenController(frame)
        self.assertTrue(controller.post_connection().wait().succeeded)
        output = {}

        class Probe(CustomAction):
            def run(self, ctx, argv):
                sample = read_hud(ctx, frame, BattleState(Scene.MAIN_BATTLE, Confidence(1.), (), (), ()))
                output.update(sample)
                return True

        resource = self.resource(server)
        self.assertTrue(resource.register_custom_action("hud_probe", Probe()))
        tasker = Tasker()
        self.assertTrue(tasker.bind(resource, controller))
        try:
            self.assertTrue(tasker.post_task("HudProbe", {
                "HudProbe": {"action": {"type": "Custom", "param": {"custom_action": "hud_probe"}}}
            }).wait().succeeded)
            self.assertEqual((controller.clicks, controller.swipes), ([], []))
            self.assertTrue(output["available"])
            self.assertTrue(all(item["available"] is None for item in output["masterSkills"]))
            json.dumps(output, allow_nan=False)
            return output
        finally:
            tasker.post_stop().wait()

    def test_cn_hp_np_ready_and_hidden_skills(self):
        sample = self.replay("cn", "tests/fixtures/battle_preset_fallback_cn/main_after_cancel.png")
        self.assertEqual([sample[key] for key in ("wave", "totalWaves", "turn", "remainingEnemies", "criticalStars")],
                         [1, 1, 1, 1, 0])
        self.assertEqual([(r["hp"], r["npPercent"]) for r in sample["servants"]],
                         [(14806, 60), (2758, 50), (14659, 50)])
        self.assertEqual([s["available"] for r in sample["servants"] for s in r["skills"]],
                         [True, True, True, True, None, None, True, True, True])
        self.assertEqual((sample["targetSlot"], sample["enemies"][0]["hp"]), (3, 576919))

    def test_jp_hp_np_and_all_nine_digit_cooldowns(self):
        sample = self.replay("jp", "tools/battle_calib/reference/jp_cd_2_battle_20260924.png")
        self.assertEqual([sample[key] for key in ("wave", "totalWaves", "turn", "remainingEnemies", "targetSlot")],
                         [3, 3, 6, 2, 2])
        self.assertEqual([(r["hp"], r["npPercent"]) for r in sample["servants"]],
                         [(15385, 21), (11990, 36), (2782, 55)])
        self.assertEqual([m["hp"] for m in sample["enemies"]], [42536, 59907])
        self.assertEqual([s["cooldown"] for r in sample["servants"] for s in r["skills"]],
                         [1, 5, 2, 1, 5, 2, 2, 1, 2])
        self.assertTrue(all(s["available"] is False for r in sample["servants"] for s in r["skills"]))

    def test_jp_double_row_and_olga_crests_use_native_target_order(self):
        for header, target, hp in (
            ("jp_bone_shattering_slot_5.png", 5, [154730, 190972, 360520, 108774, 20256, 20067]),
            ("jp_ex1_l.png", 7, [152490, 152490, 1522080]),
            ("jp_caster_grand_slot_3.png", 3, [1320690, 1471393]),
        ):
            with self.subTest(header=header):
                sample = self.replay("jp", "tools/battle_calib/reference/jp_cd_2_battle_20260924.png", header)
                self.assertEqual(sample["targetSlot"], target)
                self.assertEqual([m["hp"] for m in sample["enemies"]], hp)


if __name__ == "__main__":
    unittest.main()
