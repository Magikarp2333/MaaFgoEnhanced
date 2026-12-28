"""Pure inventory scan contracts. Inputs are scores and page observations only."""
from pathlib import Path
import subprocess
import sys
import unittest

from agent.core.inventory import scan_ids
from agent.modules.box import inventory


def hit(score=.91, center=(100, 200), template="front.png"):
    return score, center, template


def scan(*, short=False, limit=8):
    return inventory.ScanProgress(max_swipes=limit, short_list_scan=short, thumb_delta=1,
                                  diff_threshold=.012, bottom_rounds=3, content_rounds=3)


class InventoryRulesTests(unittest.TestCase):
    def test_native_path_is_independent_of_maa_and_editor(self):
        code = """
import sys
sys.path.insert(0, sys.argv[1])
from modules.box import inventory
assert inventory.stable_hits({}, {}, 6) == {}
assert not {'maa', 'cv2', 'numpy', 'battle_editor', 'formation_action'} & sys.modules.keys()
"""
        subprocess.run([sys.executable, "-I", "-S", "-B", "-c", code,
                        str(Path(__file__).resolve().parents[1] / "agent")], check=True, timeout=20)

    def test_grid_phases_wrap_and_short_bond_preference_is_explicit(self):
        def grid(phase, support, short=False):
            return {"phase": phase, "support": support, "rows": [1], "score_sum": .95,
                    "diagnostic": {"short_bond_equips": short}}
        rows = [grid(147, 7), grid(1, 5, True), grid(40, 6), grid(45, 3)]
        options = {"pitch": 149, "separation": 8, "limit": 2}
        self.assertEqual(inventory.distinct_grids(rows, **options), [rows[0], rows[2]])
        self.assertEqual(inventory.distinct_grids(rows, prefer_short=True, **options), [rows[1], rows[2]])

    def test_variants_compete_by_identity_then_center_then_page(self):
        variants = [("A", "a"), ("A", "alt"), ("B", "b")]
        scores = [[.90, .92, .20], [.93, .00, .94], [.10, .93, .50], [.11, .12, .98]]
        centers = [(0, 1), (0, 2), (0, 3), (0, 3)]
        hits = inventory.rank_cells(scores, centers, variants, .85, .10)
        self.assertEqual(hits, {"A": hit(.92, (0, 1), "alt"), "B": hit(.98, (0, 3), "b")})

    def test_flash_recheck_cannot_drift_across_three_frames(self):
        previous = {"A": hit(.92, (106, 200)), "B": hit()}
        current = {"A": hit(.96, (112, 200)), "B": hit(.90, (101, 195)), "C": hit()}
        pending = {"A": (100, 200), "B": (101, 201), "C": (100, 200)}
        self.assertEqual(inventory.stable_hits(previous, current, 6), {"A": current["A"], "B": current["B"]})
        self.assertEqual(inventory.recovered_hits(pending, previous, current, 6), {"B": current["B"]})

    def test_confirmed_bottom_wins_at_swipe_limit_and_uses_best_observation(self):
        state = scan(limit=3)
        for index, hits in enumerate([{"A": hit(.89)}, {"A": hit(.95)}, {}, {"A": hit(.90)}]):
            state.record(hits, 2)
            reason = state.advance(670 + index, .012 if index else None, at_bottom=True, short_layout=False)
            self.assertEqual(reason, "complete" if index == 3 else "swipe")
        self.assertEqual(state.observed, {"A": hit(.95)})
        self.assertEqual(state.metrics(1), {
            "pages_scanned": 4, "swipes": 3, "unmatched_candidate_cells": 5, "zero_hit_pages": 1,
            "detail_recoveries": 1, "bottom_confirmed": True, "bottom_detection": "scrollbar",
            "recognition_valid": True,
        })

    def test_short_bond_list_requires_unbroken_layout_evidence_and_at_least_one_id(self):
        for short, first_layout, has_hits, expected in [(True, True, True, "complete"),
                                                        (True, True, False, "empty"),
                                                        (True, False, True, "stalled"),
                                                        (False, True, True, "stalled")]:
            with self.subTest(expected=expected, short=short):
                state = scan(short=short)
                for index in range(4):
                    state.record({"A": hit()} if has_hits else {}, 1)
                    decision = state.advance(None, 0 if index else None, at_bottom=False,
                                             short_layout=first_layout if index == 0 else True)
                self.assertEqual(decision, expected)
                if decision == "complete":
                    self.assertEqual(state.metrics(0)["bottom_detection"], "short_bond_list")
                else:
                    with self.assertRaises(ValueError):
                        state.metrics(0)

    def test_content_motion_or_thumb_jumps_are_not_bottom_evidence(self):
        for delta, diff, expected in [(0, .0121, "limit"), (2, .012, "stalled")]:
            state = scan(limit=3)
            for index in range(4):
                state.record({"A": hit()}, 1)
                reason = state.advance(660 + index * delta, diff if index else None,
                                       at_bottom=True, short_layout=False)
            self.assertEqual(reason, expected)
            with self.assertRaises(ValueError):
                state.metrics(0)

    def test_legacy_snapshot_preserves_textual_ids_and_unknown_fields(self):
        catalog = [{"id": "1", "collection_no": 3}, {"id": "001", "collection_no": 1}, {"id": "addon"}]
        observed = {key: hit(.94231) for key in ("1", "001", "addon", "unknown")}
        for kind in ("servants", "equips"):
            document = inventory.make_document(kind, kind, catalog, observed, 2, ["missing"], {},
                                               generated_at="2026-12-28T00:00:00+00:00")
            self.assertEqual(scan_ids(document, kind, kind), {"1", "001", "addon"})
            self.assertEqual([entry["id"] for entry in document[kind]], ["001", "1", "addon"])
            self.assertFalse(document["catalog_complete"])
            self.assertTrue(document["scan_complete"])
            row = document[kind][0]
            self.assertEqual(row["match_score"], .9423)
            if kind == "servants":
                self.assertEqual((row["bond_level"], row["bond_limit"]), (0, None))
            else:
                self.assertEqual((row["limit_break"], row["limit_break_known"]), (None, False))
