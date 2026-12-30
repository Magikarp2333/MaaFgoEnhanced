"""用已有国服编队截图核验礼装星标，测试不需要连接设备。"""
from pathlib import Path
import unittest

import cv2
import numpy as np

from agent.battle.perception.formation_mlb import has_mlb_star


FIXTURES = Path(__file__).parent / "fixtures" / "formation_class"


class FormationMlbTests(unittest.TestCase):
    def test_party_and_edit_screens(self):
        for filename, expected in (("Rider_Grand.png", [1, 3]), ("Avenger_Grand.png", [0, 1, 3])):
            with self.subTest(filename=filename):
                image = cv2.imread(str(FIXTURES / filename))
                image.setflags(write=False)
                self.assertEqual([i for i in range(6) if has_mlb_star(image, i)], expected)

    def test_star_belongs_only_to_its_slot(self):
        image = cv2.imread(str(FIXTURES / "Rider_Grand.png"))
        for slot, x in enumerate((214, 414, 614, 829, 1029, 1229)):
            frame = np.full_like(image, (35, 250, 250))
            frame[492:515, x-10:x+10] = image[492:515, 404:424]
            self.assertEqual([i for i in range(6) if has_mlb_star(frame, i)], [slot])

    def test_partial_glare_stripes_and_bad_input_are_not_proof(self):
        image = cv2.imread(str(FIXTURES / "Rider_Grand.png"))
        for row in (498, 504, 506, 510):
            frame = image.copy()
            frame[row, 414] = 255
            self.assertFalse(has_mlb_star(frame, 1))
        stripes = np.repeat(image[:, 414:415], 1280, axis=1)
        self.assertFalse(has_mlb_star(stripes, 1))
        for frame in (None, image[:-1], image[:, :, 0], image.astype(np.float32)):
            self.assertFalse(has_mlb_star(frame, 1))
        for slot in (-1, 6, True, None):
            self.assertFalse(has_mlb_star(image, slot))


if __name__ == "__main__":
    unittest.main()
