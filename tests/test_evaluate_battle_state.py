"""Offline manifest validation and real MaaFramework inspection. No device required."""
from contextlib import nullcontext
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import evaluate_battle_state as evaluation


CN = ROOT / "tests/fixtures/battle_preset_fallback_cn/main_after_cancel.png"
JP = ROOT / "tools/battle_calib/reference/jp_cd_2_battle_20260924.png"


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.manifest = self.directory / "labels.json"
        self.output = self.directory / "report.json"
        self.cn = dict(id="cn-main", image=str(CN), layer="cn", split="calibration", expected={
            "state.scene": "main_battle", "hud.turn": 1, "hud.wave": 1,
            "hud.servants[slot=1].hp": 14806, "hud.servants[slot=1].npPercent": 60,
            "hud.enemies[slot=3].hp": 576919, "hud.targetSlot": 3,
            "icons.enemies[slot=3].charge.maximum": 4, "identity.members[currentSlot=1].servantId": "504500",
        })
        self.jp = dict(id="jp-main", image=str(JP), layer="jp", split="calibration", expected={
            "state.scene": "main_battle", "hud.turn": 6, "hud.wave": 3,
            "hud.servants[slot=1].hp": 15385, "hud.servants[slot=1].npPercent": 21,
            "hud.enemies[slot=2].hp": 59907, "hud.targetSlot": 2,
            "hud.servants[slot=1].skills[index=1].cooldown": 1,
            "hud.servants[slot=3].skills[index=3].cooldown": 2,
        })

    def labels(self, *rows):
        self.manifest.write_text(json.dumps({"version": 1, "samples": rows}), "utf-8")

    def test_sparse_arrays_ambiguous_keys_and_missing_data(self):
        sample = {"hud": {"enemies": [{"slot": 3, "hp": 159}], "targetSlot": None,
                          "servants": [{"slot": 2, "hp": 1}, {"slot": 2, "hp": 2}]},
                  "identity": {"isSupport": False}, "np": 0, "state": {"scene": "unknown"}}
        checks = evaluation.compare(sample, {
            "hud.enemies[slot=3].hp": 159, "hud.enemies[0].hp": 99, "hud.enemies[slot=1].hp": 99,
            "hud.targetSlot": 1, "hud.servants[slot=2].hp": 1, "identity.isSupport": 0, "np": 0,
            "state.scene": "main_battle",
        })
        self.assertEqual([c["verdict"] for c in checks.values()],
                         ["correct", "wrong", "unknown", "unknown", "unknown", "wrong", "correct", "unknown"])

    def test_duplicate_pixels_are_rejected_across_splits_before_starting_maa(self):
        # Extra bytes after PNG's IEND alter the file hash, not the decoded pixels.
        duplicate = self.directory / "相同画面.png"
        duplicate.write_bytes(CN.read_bytes() + b"extra")
        second = dict(self.cn, image=duplicate.name, id="second", split="independent")
        self.labels(self.cn, second)
        with patch.object(evaluation, "_framework") as start, self.assertRaisesRegex(ValueError, "重复游戏画面"):
            evaluation.evaluate(self.manifest)
        start.assert_not_called()

    def test_malformed_inputs_and_overwriting_sources_are_rejected(self):
        self.manifest.write_text('{"version":1,"version":1,"samples":[]}', "utf-8")
        with self.assertRaisesRegex(ValueError, "重复 JSON"):
            evaluation.load_manifest(self.manifest)
        for change in ({"split": "new"}, {"layer": "unknown"}, {"expected": {}},
                       {"expected": {"hud.turn": None}}, {"expected": {"hud.turn": float("inf")}},
                       {"expected": {"hud.servants[-1].hp": 8}}, {"expected": {"hud.get()": "x"}}):
            self.labels(dict(self.cn, **change))
            with self.subTest(change=change), self.assertRaises(ValueError):
                evaluation.load_manifest(self.manifest)
        self.labels(self.cn)
        for source in (self.manifest, CN):
            with self.assertRaisesRegex(ValueError, "输出文件"):
                evaluation.load_manifest(self.manifest, source)
        self.labels(self.cn, dict(self.jp, id=self.cn["id"]))
        with self.assertRaisesRegex(ValueError, "ID 重复"):
            evaluation.load_manifest(self.manifest)

    def test_split_metrics_and_unknown_policy(self):
        # Stub samples exercise accounting only. Both real screenshots below
        # are calibration fixtures and never count as independent evidence.
        expected = {"hud.turn": 2, "hud.targetSlot": 1}
        self.labels(dict(self.cn, expected=expected),
                    dict(self.jp, expected=expected, split="independent"))

        def reader(layer):
            if layer == "cn":
                return nullcontext(lambda _: ({"hud": {"turn": 2}}, 10.0))
            return nullcontext(lambda _: ({"hud": {"turn": 2, "targetSlot": 1}}, 20.0))

        args = ["--manifest", str(self.manifest), "--output", str(self.output)]
        with (patch.object(evaluation, "_framework", return_value="offline"),
              patch.object(evaluation, "_reader", side_effect=reader), patch("builtins.print")):
            self.assertEqual(evaluation.main(args), 0)
            self.assertEqual(evaluation.main(args + ["--strict"]), 1)
            report = json.loads(self.output.read_bytes())
            self.assertEqual(report["bySplit"]["calibration"]["unknown"], 1)
            self.assertEqual(report["bySplit"]["independent"]["correct"], 2)
            self.assertEqual(report["metrics"]["byField"]["hud.targetSlot"]["unknown"], 1)
            self.assertEqual(report["metrics"]["medianMs"], 15)
            self.labels(dict(self.cn, expected={"hud.turn": 10}))
            self.assertEqual(evaluation.main(args), 1)
            self.assertEqual(json.loads(self.output.read_bytes())["metrics"]["wrong"], 1)

    def test_native_cli_uses_the_real_sample_reader_and_never_scores_devices(self):
        self.labels(self.cn, self.jp)
        command = [sys.executable, "-B", "-X", "utf8", str(ROOT / "tools/evaluate_battle_state.py"),
                   "--manifest", str(self.manifest), "--output", str(self.output), "--strict"]
        # Process isolation keeps Maa's library and logging options out of other tests.
        process = subprocess.run(command, cwd=ROOT, capture_output=True, encoding="utf-8", timeout=180)
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        report = json.loads(self.output.read_bytes())
        self.assertEqual([r["layer"] for r in report["samples"]], ["cn", "jp"])
        self.assertEqual(report["metrics"]["correct"], 18)
        self.assertEqual(report["bySplit"]["calibration"]["samples"], 2)
        self.assertEqual(report["bySplit"]["independent"]["samples"], 0)
        self.assertGreater(report["metrics"]["medianMs"], 0)
        self.assertTrue(all(not s["samplingErrors"] for s in report["samples"]))


if __name__ == "__main__":
    unittest.main()
