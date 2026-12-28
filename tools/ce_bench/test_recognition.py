"""Standalone smoke tests. No private screenshots or DLC required."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from recognition import COLUMNS, Inventory, ListSearch, inv


class RecognitionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(7)
        images = rng.integers(0, 256, size=(6, 56, 147, 3), dtype=np.uint8)
        cls.gallery = {1: list(images[:2]), 2: [images[2]], 3: [images[3]], 4: [images[4]]}
        cls.other = images[5]
        cls.formation = ListSearch(cls.gallery)
        cls.inventory = Inventory(cls.gallery)

    def test_original_routes_use_legacy_matchers_only(self):
        self.assertFalse(self.formation.stock.equip_fusion_enabled)
        self.assertFalse(self.inventory.stock.equip_fusion_enabled)
        frame = np.zeros((720, 1280, 3), np.uint8)
        x = COLUMNS[1]
        frame[400:456, x:x+147] = self.gallery[1][1]
        self.assertEqual(self.formation.original(frame, 1), (x+73, 428))

    def test_list_handles_second_variant_and_occlusion(self):
        for left, y in ((COLUMNS[0], 350), (COLUMNS[-1], 662)):
            frame = np.zeros((720, 1280, 3), np.uint8)
            frame[y:y+28, left:left+147] = self.gallery[1][1][:28]
            self.assertEqual(self.formation.search(frame, 1), (left+73, y+28))
            self.assertIsNone(self.formation.search(frame, 2))

    def test_unrelated_art_and_black_frame(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        self.assertIsNone(self.formation.search(frame, 1))
        x = COLUMNS[2]
        frame[400:456, x:x+147] = self.other
        self.assertIsNone(self.formation.search(frame, 1))
        self.assertIsNone(self.formation.search(frame, 99))

    def test_inventory_holds_out_all_variants(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        x, y = inv.EQUIP_FACE_X[0], 200 + inv.EQUIP_TEMPLATE_TOP_OFFSET
        frame[y:y+42, x:x+110] = self.inventory.templates[1]
        expected = [(1, (x+55, y+21))]
        self.assertEqual(self.inventory.original(frame, [200]), expected)
        self.assertEqual(self.inventory.search(frame, [200]), expected)
        self.assertEqual(self.inventory.search(frame, [200], held_out=[1]+[0]*7), [])


if __name__ == "__main__":
    unittest.main()
