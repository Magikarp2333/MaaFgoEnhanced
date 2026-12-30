"""Read-only checks against the bundled offline catalogue."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "console")]

from workshop_catalog import snapshot


class CollectionTests(unittest.TestCase):
    def test_categories_are_available_before_template_scan(self):
        cat = snapshot(ROOT)
        self.assertTrue(any(s.get("classKey") == "saber" for s in cat["servants"]))
        self.assertTrue(any(s.get("rarity") == 0 for s in cat["servants"]))
        for servant in cat["servants"]:
            if icon := servant.get("classIconPath"):
                self.assertTrue(Path(icon).is_relative_to(ROOT) and Path(icon).is_file())
            # The Flutter filter intersects form names from both indexes.
            self.assertIn("基础", servant["projections"])
            for forms in servant["hits"].values():
                self.assertLessEqual(set(forms), servant["projections"].keys(), servant["id"])
        indexed = [e for e in cat["equips"] if e.get("filters")]
        self.assertIn("bond", {e["filters"]["kind"] for e in indexed})
        self.assertTrue(any(e["effectLabels"].get("npStart") == "初始 NP" for e in indexed))
        for e in indexed:
            self.assertTrue(e["filters"]["summaryOnly"])
            self.assertNotIn("details", e["filters"]["mlb"])
            self.assertNotIn("effects", e["filters"]["base"])
