"""Offline battle icon checks. No capture, client, game account or network."""
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
from battle.core.enums import Scene
from battle.core.models import BattleState, Confidence, EnemyState
from battle.perception import battle_icons, tactical


def load(path):
    return cv2.imdecode(np.fromfile(ROOT / path, dtype=np.uint8), cv2.IMREAD_COLOR)


def strip(name):
    crop = load(f"tests/fixtures/battle_enemy_targets/{name}.png")
    canvas = np.zeros((720, 1280, 3), np.uint8)
    canvas[:crop.shape[0], :crop.shape[1]] = crop
    return canvas


def sample(image, *slots, scene=Scene.MAIN_BATTLE, enemies=None):
    known = tuple(EnemyState(slot, True, False, Confidence(1., "fixture")) for slot in slots)
    state = BattleState(scene, Confidence(1.), (), (), known)
    result = battle_icons.read_icons(None, image, state, enemies=enemies)
    return json.loads(json.dumps(result, allow_nan=False))


def meters(result):
    return [None if (q := e["charge"]) is None else (q["current"], q["maximum"])
            for e in result["enemies"]]


class BattleIconTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jp = cv2.resize(load("tools/battle_calib/reference/jp_cd_2_battle_20260924.png"),
                            (1280, 720), interpolation=cv2.INTER_AREA)
        cls.cn = load("tests/fixtures/battle_preset_fallback_cn/main_after_cancel.png")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name) / "status"
        self.directory.mkdir()
        config = patch.object(tactical, "TEMPLATES", self.directory.parent)
        config.start()
        self.addCleanup(config.stop)
        tactical.template.cache_clear()
        self.addCleanup(tactical.template.cache_clear)

    def test_charges_include_empty_and_partly_filled_gauges(self):
        self.assertEqual(meters(sample(self.cn, 3)), [(0, 4)])
        self.assertEqual(meters(sample(self.jp, 1, 2, 3)), [(3, 5), (4, 5), None])
        self.assertEqual(meters(sample(strip("jp_caster_grand_slot_1"), 1, 3)), [(0, 5), (0, 4)])

    def test_double_row_and_olga_keep_visual_slots(self):
        enemies = [{"slot": slot, "doubleRow": True} for slot in range(1, 7)]
        result = sample(strip("jp_bone_shattering_slot_5"), 1, enemies=enemies)
        self.assertEqual(meters(result), [None, None, (0, 5), None, None, None])
        self.assertEqual(meters(sample(strip("jp_ex1_l"), 7, 8, 9)), [None, None, (0, 3)])

    def test_full_gauge_and_wide_layout(self):
        image = np.zeros_like(self.cn)
        # Reuse the visible empty cells in a synthetic full-width boss HUD.
        region = self.cn[69:86, 664:732].copy()
        region[region.min(axis=2) > 68] = (90, 90, 250)
        image[84:101, 143:211] = region
        self.assertEqual(meters(sample(image, enemies=[{"slot": 1, "layout": "wide"}])), [(4, 4)])
        self.assertEqual(meters(sample(image, 1)), [None])

    def test_disconnected_or_contradictory_charge_is_unknown(self):
        image = self.jp.copy()
        image[67:89, 230:248] = 255
        self.assertEqual(meters(sample(image, 1)), [None])
        image = self.jp.copy()
        image[68:87, 180:196] = 0
        self.assertEqual(meters(sample(image, 1)), [None])
        image = self.jp.copy()
        image[69:86, 164:180] = self.cn[69:86, 664:680]
        self.assertEqual(meters(sample(image, 1)), [None])
        self.assertEqual(meters(sample(np.full_like(self.jp, 98), 1)), [None])

    def test_break_markers_never_guess_zero_or_count_a_coloured_background(self):
        image = self.cn.copy()
        self.assertIsNone(sample(image, 3)["enemies"][0]["breakBars"])
        for x, color in ((587, (180, 40, 145)), (604, (215, 98, 14))):
            points = np.array([[x, 56], [x+5, 61], [x, 66], [x-5, 61]])
            cv2.fillConvexPoly(image, points, color)
        markers = sample(image, 3)["enemies"][0]["breakBars"]
        self.assertEqual(markers["colors"], ["purple", "blue"])
        self.assertEqual(markers["visible"], 2)
        image[54:69, 580:595] = (180, 40, 145)
        self.assertIsNone(sample(image, 3)["enemies"][0]["breakBars"])

    def test_status_arrows_and_attack_up_discriminate_sword_with_minus(self):
        result = sample(self.jp, 1, 2)
        for row in result["servants"]:
            self.assertIn("down_arrow", {e["name"] for e in row["statuses"]})
        self.assertEqual([e["name"] for e in result["enemies"][0]["statuses"]], ["up_arrow"] * 2)
        image = self.jp.copy()
        image[385:545, :954] = load("tests/fixtures/battle_frontline/jp_support_hud_20261031.png")
        rows = sample(image)["servants"]
        self.assertEqual([(s["row"], s["column"]) for s in rows[0]["statuses"]
                          if s["name"] == "sword_minus"], [(1, 8)])
        for item in rows[0]["statuses"]:
            if item["name"] == "attack_up":
                self.assertEqual(item["visibleIcons"], 2)
                self.assertIsNone(item["stacks"])
                self.assertIsNone(item["remainingTurns"])
        self.assertEqual([[e["column"] for e in r["statuses"] if e["name"] == "attack_up"]
                          for r in rows], [[7, 9], [4, 8, 9, 7], [1, 2, 6, 7]])
        self.assertTrue(all(e["statuses"] is None for e in sample(self.cn)["servants"]))

    def test_local_templates_and_ambiguous_labels(self):
        # A crop stays in the temporary directory. Never package a client asset.
        ally = self.jp[518:543, 33:58]
        enemy = self.jp[104:126, 9:31]
        for name, icon in (("我方", ally), ("敌方", enemy)):
            cv2.imencode(".png", icon)[1].tofile(self.directory / (name + ".png"))
        (self.directory / "bad.png").write_bytes(b"broken")
        result = sample(self.jp, 1)
        self.assertEqual(result["templateCount"], 2)
        self.assertEqual(result["servants"][0]["statuses"][0]["name"], "我方")
        self.assertEqual(result["enemies"][0]["statuses"][0]["name"], "敌方")
        second = self.jp.copy()
        second[126:148, 9:31] = enemy
        icons = sample(second, 1)["enemies"][0]["statuses"]
        self.assertTrue(any(item["row"] == 2 and item["name"] == "敌方" for item in icons))
        cv2.imencode(".png", ally)[1].tofile(self.directory / "conflict.png")
        names = [item["name"] for item in sample(self.jp)["servants"][0]["statuses"]]
        self.assertTrue(set(names).isdisjoint({"我方", "conflict"}))

    def test_badge_readings_require_separate_visible_unambiguous_templates(self):
        numbers = self.directory.parent / "status-values"
        numbers.mkdir()
        image = np.zeros_like(self.jp)
        cell = image[518:543, 33:58]
        cell[6:19, 6:19] = np.random.default_rng(7).integers(0, 256, (13, 13, 3), np.uint8)
        spec = {"size": 25}
        for key, x, value in (("stacks", 0, 3), ("remainingTurns", 16, 2)):
            badge = cell[:10, x:x+9]
            cv2.putText(badge, str(value), (0, 9), cv2.FONT_HERSHEY_SIMPLEX, .37, (255, 255, 255), 1)
            cv2.imencode(".png", badge)[1].tofile(numbers / (key + ".png"))
            spec[key] = {"box": [x, 0, 9, 10], "templates": {str(value): key}}
        cv2.imencode(".png", cell[6:19, 6:19])[1].tofile(self.directory / "buff.png")
        path = numbers.with_suffix(".json")
        path.write_text(json.dumps({"buff": spec}))
        def read():
            return sample(image)["servants"][0]["statuses"][0]
        result = read()
        self.assertEqual((result["stacks"], result["remainingTurns"]), (3, 2))
        self.assertEqual(result["valueEvidence"]["stacks"]["source"], "status_badge_template")
        self.assertTrue(battle_icons.template_report()["profiles"][0]["hasIcon"])
        cell[:6, 16:] = 255
        self.assertIsNone(read()["remainingTurns"])
        spec["stacks"]["templates"]["4"] = "stacks"
        path.write_text(json.dumps({"buff": spec}))
        self.assertIsNone(read()["stacks"])

    def test_invalid_rules_do_not_disable_icon_observations(self):
        path = self.directory.parent / "status-values.json"
        for spec in ("{", '{"up_arrow":{"size":25,"stacks":{}}}',
                     '{"test":{"size":25,"stacks":{"box":[20,20,10,10],"templates":{"3":"n"}}}}'):
            path.write_text(spec)
            result = sample(self.jp)
            self.assertTrue(result["valueProfileError"])
            self.assertTrue(result["servants"][0]["statuses"])

    def test_unusable_or_obscured_frames_cannot_replay_effects(self):
        for image in (None, self.jp[:300], self.jp.astype(np.float32)):
            self.assertFalse(sample(image, 1)["available"])
        self.assertFalse(sample(self.jp, 1, scene=Scene.ANIMATION)["available"])
        selected = sample(self.jp, 1, scene=Scene.COMMAND_SELECTION)
        self.assertEqual(meters(selected), [(3, 5)])
        self.assertTrue(all(row["statuses"] is None for row in selected["servants"] + selected["enemies"]))
        self.assertEqual(sample(self.jp, 1, enemies=[])["enemies"], [])


if __name__ == "__main__":
    unittest.main()
