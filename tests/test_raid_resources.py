"""Offline resource meter regressions. Optional client fixtures stay local."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import raid_resources as rr


def hit(text, x=0, y=0, score=.997):
    return SimpleNamespace(text=text, box=(x, y, 110, 30), score=score)


def frame(regions, matches=True):
    return rr.inspect_frame(lambda roi, line: regions.get(roi, []), lambda name: matches)


class ResourceTests(unittest.TestCase):
    def test_full_dialog_includes_overflow_and_one_free_slot(self):
        regions = {rr.FULL_TITLE: [hit("从者数已超上限。")],
                   rr.FULL_PANEL: [hit("当前持有数"), hit("1003/1000")],
                   rr.FULL_COUNT: [hit("1,003/1,000")]}
        result = frame(regions)
        self.assertEqual(result["scene"], "servant_over_capacity")
        self.assertEqual(result["servantInventory"]["value"],
                         dict(used=1003, total=1000, remaining=0, needToFree=4))
        regions[rr.FULL_COUNT] = [hit("1008/1000")]
        self.assertIsNone(frame(regions)["servantInventory"]["value"])
        regions[rr.FULL_TITLE] = [hit("概念礼装数已超上限")]
        self.assertEqual(frame(regions)["scene"], "unknown")

    def loot(self):
        return {
            rr.LOOT_ROI: [hit("获得量子合计", 105, 502), hit("+8,900,001", 414, 501),
                          hit("持有量子", 150, 554), hit("9,799,999,999", 360, 555)],
            (409, 498, 120, 36): [hit("+８，９００，００１")],
            (355, 552, 120, 36): [hit("9,799,999,999", score=.98)],
        }

    def warehouse(self):
        return {
            rr.TITLE_ROI: [hit("灵基保管室")],
            rr.INVENTORY_PANEL: [hit("从者", 50, 102), hit("705/1,000", 30, 130)],
            rr.INVENTORY_ROI: [hit("705/1000")],
            rr.STORAGE_PANEL: [hit("灵基保管室空间", 1070, 534), hit("0/1500", 1100, 580)],
            rr.STORAGE_ROI: [hit("0/1500")],
        }

    def test_balance_and_gain_are_separate(self):
        sample = frame(self.loot())
        self.assertEqual(sample["qp"]["value"], 9_799_999_999)
        self.assertEqual(sample["qp"]["confidence"], .98)
        self.assertEqual(sample["qpGain"]["value"], 8_900_001)
        self.assertIsNone(sample["servantInventory"]["value"])

    def test_spaced_gain_needs_two_strong_reads_at_the_original_location(self):
        sample = self.loot()
        sample[rr.LOOT_ROI][1] = hit("+ 8,900,001", 414, 501, score=.95835)
        local = (410, 497, 118, 38)
        self.assertEqual(frame(sample)["qpGain"]["confidence"], .95835)
        strong = hit("+8,900,001", 414, 502, score=.999)
        sample[local] = [strong]
        self.assertEqual(frame(sample)["qpGain"]["confidence"], .997)
        for wrong in ([hit("+8,900,002", 414, 502)], [hit("+8,900,001", 440, 502)],
                      [strong, strong], [hit("8,900,001", 414, 502)]):
            sample[local] = wrong
            self.assertIsNone(frame(sample)["qpGain"]["value"])
        sample[local] = [strong]
        sample[(409, 498, 120, 36)] = [hit("+8,900,001", score=.95)]
        self.assertEqual(frame(sample)["qpGain"]["confidence"], .95)
        sample[(409, 498, 120, 36)] = [hit("+8,900,002")]
        self.assertIsNone(frame(sample)["qpGain"]["value"])

    def test_spaced_panel_below_minimum_is_only_a_locator_for_two_strong_reads(self):
        sample = self.loot()
        sample[rr.LOOT_ROI][1] = hit("+ 8,900,001", 414, 501, score=.93860)
        local = (410, 497, 118, 38)
        strong = hit("+8,900,001", 411, 500, score=.99985)
        for hits in ([], [hit("+8,900,001", 414, 501, score=.96917)], [strong, strong],
                     [hit("+8,900,002", 414, 501)], [hit("+8,900,001", 425, 501)]):
            sample[local] = hits
            self.assertIsNone(frame(sample)["qpGain"]["value"])
        sample[local] = [strong]
        self.assertEqual(frame(sample)["qpGain"]["value"], 8_900_001)
        for other in (hit("+8,900,002"), hit("+8,900,001", score=.9608)):
            sample[(409, 498, 120, 36)] = [other]
            self.assertIsNone(frame(sample)["qpGain"]["value"])
        sample[(409, 498, 120, 36)] = [strong]
        sample[rr.LOOT_ROI][1].text = "+8,900,001"
        self.assertIsNone(frame(sample)["qpGain"]["value"])

    def test_different_low_confidence_or_truncated_numbers_fail(self):
        for reading, reason in ((hit("9,899,999,999"), "conflicting_values"),
                                (hit("9,799,999,999", score=.92), "low_confidence"),
                                (hit("9,799,99,999"), "unreadable"),
                                (hit("10,799,999,999"), "unreadable"),
                                (hit("+8,900,001"), "unreadable")):
            with self.subTest(reason=reason):
                sample = self.loot()
                sample[(355, 552, 120, 36)] = [reading]
                value = frame(sample)["qp"]
                self.assertIsNone(value["value"])
                self.assertEqual(value["reason"], reason)
        sample = self.loot()
        sample[rr.LOOT_ROI].append(hit("9,799,999,998", 360, 555))
        self.assertEqual(frame(sample)["qp"]["reason"], "ambiguous")
        sample[rr.LOOT_ROI].pop(0)
        self.assertEqual(frame(sample)["qp"]["reason"], "loot_labels_unconfirmed")

    def test_occupied_slots_and_remaining_space_have_opposite_semantics(self):
        data = self.warehouse()
        sample = frame(data)
        self.assertEqual(sample["servantInventory"]["value"], dict(used=705, remaining=295, total=1000))
        self.assertEqual(sample["servantStorage"]["value"], dict(used=1500, remaining=0, total=1500))
        data[rr.STORAGE_PANEL][1].text = data[rr.STORAGE_ROI][0].text = "132 / 1,500"
        self.assertEqual(frame(data)["servantStorage"]["value"], dict(used=1368, remaining=132, total=1500))
        data[rr.STORAGE_ROI][0].text = "100/1500"
        self.assertEqual(frame(data)["servantStorage"]["reason"], "conflicting_values")
        data[rr.INVENTORY_PANEL][1].text = data[rr.INVENTORY_ROI][0].text = "1200/1000"
        self.assertIsNone(frame(data)["servantInventory"]["value"])

    def test_wrong_tab_unknown_header_or_selected_counter_is_not_an_inventory(self):
        data = self.warehouse()
        for title in ("灵基保管室", "灵基变还", "助战选择"):
            data[rr.TITLE_ROI] = [hit(title)]
            sample = frame(data, matches=False)
            self.assertIsNone(sample["servantStorage"]["value"])
            self.assertIsNone(sample["servantInventory"]["value"])
        for title in ("灵基一览", "灵基变还"):
            data[rr.TITLE_ROI] = [hit(title)]
            self.assertIsNone(frame(data)["servantStorage"]["value"])
            self.assertEqual(frame(data)["servantInventory"]["value"]["remaining"], 295)
            bad = deepcopy(data)
            bad[rr.INVENTORY_PANEL][0].text = "已选中"
            self.assertIsNone(frame(bad)["servantInventory"]["value"])

    def test_empty_enhancement_only_and_never_cost(self):
        data = {
            rr.TITLE_ROI: [hit("从者强化")],
            rr.EMPTY_PROMPT: [hit("请先选择想要强化的从者")],
            rr.ENHANCE_ROI: [hit("强化所需量子", 540, 632), hit("0", 854, 635),
                             hit("持有量子", 540, 678), hit("9,800,000,000", 715, 678)],
            (710, 675, 120, 36): [hit("9,800,000,000")],
        }
        self.assertEqual(frame(data)["qp"]["value"], 9_800_000_000)
        self.assertIsNone(frame(data)["qpGain"]["value"])
        occupied = deepcopy(data)
        occupied[rr.ENHANCE_ROI][1].text = "10"
        self.assertEqual(frame(occupied)["qp"]["reason"], "empty_panel_unconfirmed")
        data.pop(rr.EMPTY_PROMPT)
        self.assertIsNone(frame(data)["qp"]["value"])

    def test_final_two_distinct_frames_must_agree(self):
        a = dict(frame(self.loot()), pixelSha256="a")
        b = dict(frame(self.loot()), pixelSha256="b")
        self.assertEqual(rr.confirmed([a])["qp"]["reason"], "two_frames_required")
        self.assertEqual(rr.confirmed([a, a])["qp"]["reason"], "duplicate_frame")
        self.assertEqual(rr.confirmed([a, b])["qp"]["value"], 9_799_999_999)
        b["qp"]["value"] += 1
        self.assertEqual(rr.confirmed([a, b])["qp"]["reason"], "conflicting_values")
        other = dict(frame({}), pixelSha256="c")
        self.assertEqual(rr.confirmed([a, b, other])["qp"]["reason"], "screen_changed")

    @unittest.skipUnless(os.getenv("MAAFGO_RAID_FIXTURES"), "Private CN screenshot pairs are optional")
    def test_offline_native_ocr_on_private_capture_pairs(self):
        folder = Path(os.environ["MAAFGO_RAID_FIXTURES"])
        groups = [("end1_21_041", "end1_21_042"), ("finish1_22_082", "finish1_22_083"),
                  ("qp0", "qp0b"), ("servantStock0", "servantStock0b"), ("servantStore0", "servantStore0b")]
        cmd = [sys.executable, "-B", "-X", "utf8", str(ROOT / "tools/raid_resources.py"),
               *(str(folder / (name + ".jpg")) for pair in groups for name in pair)]
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, encoding="utf-8", timeout=90)
        self.assertEqual(proc.returncode, 0, proc.stderr[:300])
        report = json.loads(proc.stdout)
        self.assertEqual(report["confirmed"]["servantStorage"]["value"]["remaining"], 0)
        frames = report["frames"]
        prior, last, enhance, stock, storage = [rr.confirmed(frames[i:i+2]) for i in range(0, len(frames), 2)]
        self.assertEqual(prior["qp"]["value"] + last["qpGain"]["value"], last["qp"]["value"])
        self.assertGreater(enhance["qp"]["value"], 0)
        self.assertIsNone(enhance["qpGain"]["value"])
        self.assertEqual(stock["servantInventory"]["value"], storage["servantInventory"]["value"])
        self.assertEqual(storage["servantInventory"]["value"]["remaining"], 295)


if __name__ == "__main__":
    unittest.main()
