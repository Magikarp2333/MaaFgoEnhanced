"""Offline CN Storm Pod counter checks. No account, device or screenshots required."""
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from agent.modules.farm import storm_stock


class StormStockTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((720, 1280, 3), np.uint8)

    def test_bundled_ocr_reads_all_ten_synthetic_counters(self):
        for number in range(10):
            with self.subTest(number=number):
                frame = self.frame.copy()
                cv2.putText(frame, f"{number}/9", (348, 681), cv2.FONT_HERSHEY_DUPLEX,
                            .60, (235, 235, 235), 1, cv2.LINE_AA)
                self.assertEqual(storm_stock.read_stock(frame), number)
        self.assertIsNone(storm_stock.read_stock(self.frame))

    def test_only_matching_complete_counters_can_be_used(self):
        with patch.object(storm_stock, "load_reader") as load:
            read = load.return_value.read
            for text in ("9", "00/9", "10/9", "1/8", "O/9", "1/9x", "2 /9", "2/9\n", ""):
                with self.subTest(text=text):
                    read.return_value = (text, .99)
                    self.assertIsNone(storm_stock.read_stock(self.frame))
            for first, second, expected in (
                (("0/9", .87), ("0/9", .96), 0),
                (("0/9", .87), ("0/9", .88), None),
                (("0/9", .98), ("6/9", .99), None),
                (("719", .99), ("7/9", .99), None),
                (("719", .99), ("719", .99), None),
                (("7/9", .92), ("7/9", .94), 7),
                (("1/9", .96), ("1/9", .87), None),
                (("9/9", .96), ("9/9", float("nan")), None),
                (("3/9", .98), ("3/9", .99), 3),
            ):
                with self.subTest(first=first, second=second):
                    read.side_effect = [first, second]
                    self.assertEqual(storm_stock.read_stock(self.frame), expected)
            # The reader only receives the two small quantities, never the full UI.
            self.assertEqual([c.args[0].shape for c in read.call_args_list[-2:]],
                             [(21, 40, 3), (21, 38, 3)])
            views = [c.args[0] for c in read.call_args_list[-2:]]
            for view, right in zip(views, (387, 385)):
                self.assertTrue(np.shares_memory(view, self.frame[662:663, 347:348]))
                self.assertTrue(np.shares_memory(view, self.frame[682:683, right-1:right]))

    def test_invalid_frame_or_unavailable_reader_never_means_zero(self):
        with patch.object(storm_stock, "load_reader", side_effect=RuntimeError) as load:
            for bad in (None, self.frame[:680], self.frame[:, :, 0], self.frame.astype(float)):
                self.assertIsNone(storm_stock.read_stock(bad))
            load.assert_not_called()
            self.assertIsNone(storm_stock.read_stock(self.frame))
            self.assertIsNone(storm_stock.read_ap(self.frame))

    def test_clipped_ap_slash_requires_two_wider_matching_reads_of_the_same_digits(self):
        with patch.object(storm_stock, "load_reader") as load:
            read = load.return_value.read
            for value, expected in (("61/144", 61), ("62/144", None), ("61144", None)):
                read.side_effect = [(s, .99) for s in ("行动力61144", "61/144", "行动力" + value, value)]
                self.assertEqual(storm_stock.read_ap(self.frame), expected)

    def test_ap_requires_exact_agreement_including_label_and_capacity(self):
        with patch.object(storm_stock, "load_reader") as load:
            read = load.return_value.read
            for line, value, score, expected in (
                ("行动力0/150", "0/150", .99, 0),
                ("行动力39/150", "39/150", .99, 39),
                ("行动力190/150", "190/150", .99, 190),
                ("行动力61144", "61/144", .99, None),
                ("行动力52/150", "152/150", .99, None),
                ("行动力52/150", "52/151", .99, None),
                ("行动力52/150", "52/150", .91, None),
                ("行动力52/0", "52/0", .99, None),
                ("等级190/200", "190/200", .99, None),
            ):
                with self.subTest(line=line, value=value):
                    read.side_effect = [(line, score), (value, .99)]
                    self.assertEqual(storm_stock.read_ap(self.frame), expected)


if __name__ == "__main__":
    unittest.main()
