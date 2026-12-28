"""直接覆盖自动编队与仓库 Action 的识别入口，不依赖外部图片或设备。"""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from formation_test_support import formation as f
import inventory_scan_action as inv


class EquipFusionTests(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(310)
        self.art = self.make_art()
        self.page = np.zeros((720, 1280, 3), np.uint8)
        self.action = f.AutoFormationFromChaldea()
        self.action.sx = self.action.sy = 1.0
        self.action.context = SimpleNamespace(tasker=SimpleNamespace(stopping=False))

    def make_art(self):
        return cv2.resize(self.rng.integers(0, 255, (16, 38, 3), np.uint8), (147, 56))

    @staticmethod
    def with_flash(art):
        image = art.copy()
        h, w = image.shape[:2]
        patch = image[h//10:3*h//4, w//3:2*w//3]
        patch[:] = np.minimum(patch.astype(np.int16) + 110, 255)
        return image

    @patch.object(f.time, "sleep")
    def test_flash_requires_two_clear_frames_before_click(self, _sleep):
        self.page[400:456, 298:445] = self.art
        flash = self.page.copy()
        flash[400:456, 298:445] = self.with_flash(self.art)
        a = self.action
        a._shot = Mock(side_effect=[flash, flash, self.page, self.page])
        a.equip_list_templates = {100: ("test.png", self.art)}
        a.controller = Mock()
        a._run_pipeline = Mock(return_value=True)
        a._wait_for_template_match = Mock(return_value=(0.99, (1100, 324)))
        a.equip_confirm_marker = object()
        a._wait_for = Mock(return_value=True)
        self.assertEqual(a._find_and_select_equip({"id": 100, "name": "test"}), "selected")
        self.assertEqual(a._shot.call_count, 4)
        a._run_pipeline.assert_called_once_with("自动编队-礼装列表复位顶部")
        self.assertEqual(a.controller.post_click.call_args_list,
                         [call(371, 428), call(1100, 324)])

    @patch.object(f.time, "sleep")
    def test_flash_retry_is_bounded_and_rejects_motion(self, _sleep):
        flash = self.page.copy()
        flash[400:456, 298:445] = self.with_flash(self.art)
        self.page[450:506, 298:445] = self.art
        a = self.action
        a._shot = Mock(return_value=flash)
        self.assertLess(a._find_equip_in_still_list(self.art, "test", 0)[0], f.EQUIP_LIST_THRESHOLD)
        self.assertEqual(a._shot.call_count, 4)
        a._shot = Mock(side_effect=[flash, flash, self.page, self.page])
        self.assertEqual(a._find_equip_in_still_list(self.art, "test", 0), "moving")
        a._shot = Mock(return_value=self.page)
        self.assertLess(a._find_equip_in_still_list(self.make_art(), "test", 0)[0],
                        f.EQUIP_LIST_THRESHOLD)
        self.assertEqual(a._shot.call_count, 2)
        a.equip_fusion_enabled = False
        a._shot = Mock(return_value=flash)
        self.assertLess(a._find_equip_in_still_list(self.art, "test", 0)[0], f.EQUIP_LIST_THRESHOLD)
        self.assertEqual(a._shot.call_count, 2)

    def test_cancel_during_flash_wait_takes_no_more_shots(self):
        self.page[400:456, 298:445] = self.with_flash(self.art)
        a = self.action
        a._shot = Mock(return_value=self.page)

        def cancel(delay):
            if delay == f.equip_fusion.FLASH_RETRY_SECONDS:
                a.context.tasker.stopping = True

        with patch.object(f.time, "sleep", side_effect=cancel):
            self.assertIsNone(a._find_equip_in_still_list(self.art, "test", 0))
        self.assertEqual(a._shot.call_count, 2)

    @patch.object(f.time, "sleep")
    def test_flash_and_lower_banner_are_only_a_hint_until_clear_frames(self, _sleep):
        self.page[400:456, 298:445] = self.art
        flash = self.page.copy()
        tile = flash[400:456, 298:445]
        tile[28:] = 90
        tile[5:28, 60:92] = np.minimum(tile[5:28, 60:92].astype(np.int16) + 110, 255)
        a = self.action
        self.assertLess(a._match_equip_list(flash, self.art)[0], f.equip_fusion.MIN_FULL_SCORE)
        a._shot = Mock(side_effect=[flash, flash, self.page, self.page])
        score, center = a._find_equip_in_still_list(self.art, "test", 0)
        self.assertGreaterEqual(score, f.EQUIP_LIST_THRESHOLD)
        self.assertEqual(center, (371, 428))
        self.assertEqual(a._shot.call_count, 4)

    def test_badge_and_equipped_strip_at_both_edges(self):
        for x, y, overlay in ((111, 350, "badge"), (1048, 662, "equipped")):
            with self.subTest(overlay=overlay):
                self.page.fill(0)
                strip = self.page[y:y+56, x:x+147]
                strip[:] = self.art
                if overlay == "badge":
                    strip[:30, :27] = 255
                else:
                    strip[28:] = 15
                score, center = self.action._match_equip_list(self.page, self.art)
                self.assertGreaterEqual(score, f.EQUIP_LIST_THRESHOLD)
                self.assertEqual(center, (x + 73, y + 28))

    def test_nonstandard_column_requires_original_resolution_match(self):
        self.page[412:468, 402:549] = self.art
        score, center = self.action._match_equip_list(self.page, self.art)
        self.assertGreaterEqual(score, f.EQUIP_LIST_THRESHOLD)
        self.assertEqual(center, (475, 440))
        self.assertLess(self.action._match_equip_list(self.page, self.make_art())[0],
                        f.EQUIP_LIST_THRESHOLD)

    def test_constant_template_and_art_outside_list_do_not_match(self):
        self.page[100:156, 111:258] = self.art
        for target in (self.art, np.full_like(self.art, 40)):
            self.assertLess(self.action._match_equip_list(self.page, target)[0],
                            f.EQUIP_LIST_THRESHOLD)

    def test_unrelated_lower_art_is_not_an_equipped_overlay(self):
        self.page[411:467, 111:258] = self.make_art()
        self.page[411:439, 111:258] = self.art[:28]
        self.assertLess(self.action._match_equip_list(self.page, self.art)[0],
                        f.EQUIP_LIST_THRESHOLD)

    @staticmethod
    def obstruct_corners(art):
        h, w = art.shape[:2]
        overlay = (82, 126, 180)
        art[round(0.60*h):, :round(0.40*w)] = overlay
        art[round(0.50*h):, round(0.82*w):] = overlay
        art[:round(0.45*h), :round(0.23*w)] = overlay

    def test_list_bottom_uses_center_before_mask_and_preserves_click_position(self):
        ef = f.equip_fusion
        self.page[658:714, 486:633] = self.art
        self.page[704:714, 486:633] = 82
        with patch.object(ef, "_bottom_review", wraps=ef._bottom_review) as fast, \
                patch.object(ef, "_masked_review", side_effect=AssertionError):
            score, point = self.action._match_equip_list(self.page, self.art)
        fast.assert_called_once()
        self.assertGreaterEqual(score, f.EQUIP_LIST_THRESHOLD)
        self.assertEqual(point, (559, 686))

    def test_list_mask_ignores_badges_away_from_bottom(self):
        ef = f.equip_fusion
        self.page[414:470, 111:258] = self.art
        self.obstruct_corners(self.page[414:470, 111:258])
        with patch.object(ef, "_bottom_review", side_effect=AssertionError), \
                patch.object(ef, "_masked_review", wraps=ef._masked_review) as masked:
            score, point = self.action._match_equip_list(self.page, self.art)
        masked.assert_called_once()
        self.assertGreaterEqual(score, f.EQUIP_LIST_THRESHOLD)
        self.assertEqual(point, (184, 442))

    def test_mask_rejects_flat_visible_region_and_nonfinite_scores(self):
        ef = f.equip_fusion
        flat = np.full_like(self.art, 123)
        self.obstruct_corners(flat)
        self.assertIsNone(ef._masked_review(flat, flat, 0.89, False))
        with patch.object(cv2, "matchTemplate",
                          return_value=np.array([[np.nan, np.inf, -np.inf]], np.float32)):
            self.assertIsNone(ef._masked_review(self.art, self.art, 0.89, False))

    def test_weak_full_match_cannot_be_rescued_by_bottom_crop(self):
        ef = f.equip_fusion
        fake = 255 - self.art
        fake[:46, 24:120] = self.art[:46, 24:120]
        self.assertIsNotNone(ef._bottom_review(fake, self.art, 0.89))
        score, _ = ef.verify(fake, self.art, 0.89, cut_top=2, bottom=True)
        self.assertLess(score, f.EQUIP_LIST_THRESHOLD)

    def test_declared_views_are_independent_for_list_and_team(self):
        a = self.action
        a.context.get_node_data = lambda _: {}
        a._init_paths()
        a._load_equip_database()
        eid = 9408380
        primary = a._load_equip_template(eid, a.equip_list_dirs, "list")
        views = a._equip_views(eid, "list", primary)
        self.assertEqual(len(views), len(a._get_equip_info(eid)["images"]))
        self.assertGreater(len(views), 3)
        self.page[405:461, 486:633] = views[-1][1]
        score, point = a._match_equip_list(self.page, tuple(t for _, t in views))
        self.assertGreater(score, 0.99)
        self.assertEqual(point, (559, 433))
        team = a._load_equip_template(eid, a.equip_team_dirs, "team")
        a.equip_team_templates = {eid: team}
        other = a._equip_views(eid, "team", team)[-1]
        self.assertEqual(other[0], views[-1][0])
        self.page[393:479, 111:263] = other[1]
        self.assertEqual(a._match_equip(self.page, eid, (104, 386, 166, 100))[2], other[0])
        a._release_run_images()
        self.assertFalse(hasattr(a, "_equip_view_cache"))

    @patch.object(f.time, "sleep")
    def test_click_requires_the_occluded_card_to_stop_moving(self, _sleep):
        self.page[400:428, 298:445] = self.art[:28]
        moved = np.roll(self.page, 50, axis=0)
        a = self.action
        a.equip_list_templates = {100: ("test.png", self.art)}
        a.controller = Mock()
        a._shot = Mock(side_effect=[self.page, moved, moved, moved])
        a._run_pipeline = Mock(return_value=True)
        a._wait_for_template_match = Mock(return_value=(0.99, (1100, 324)))
        a.equip_confirm_marker = object()
        a._wait_for = Mock(return_value=True)
        self.assertEqual(a._find_and_select_equip({"id": 100, "name": "test"}), "selected")
        self.assertEqual(a._shot.call_count, 4)
        self.assertEqual(a.controller.post_click.call_args_list,
                         [call(371, 478), call(1100, 324)])

    def setup_inventory(self, images, catalog, enabled=True):
        scan = inv.BuildPlayerInventory()
        scan.context = SimpleNamespace(get_node_data=lambda _: {"attach": {"equip_fusion": enabled}})
        scan._init_paths()
        scan.sx = scan.sy = 1.0
        scan._read_first_template = lambda dirs, name: images.get(name)
        scan._load_external_equip_template = Mock(return_value=None)
        matrix, variants, _, _ = scan._prepare_equip_features(catalog)
        # Inject only the grid, keeping the actual feature and match paths.
        scan._small_icon_row_candidates = lambda _: [{
            "phase": 41, "rows": [(291, 8, 0.97)], "support": 8, "score_sum": 0.97,
            "origins": [41, 190, 339, 637, 786], "diagnostic": {"card_origins": [190, 339]},
        }]
        return scan, matrix, variants

    def test_inventory_offset_occlusion_and_duplicate_variant(self):
        images = {"f_1000.png": self.make_art(), "alt.png": self.art}
        catalog = [{"id": "100", "images": list(images)}]
        scan, matrix, variants = self.setup_inventory(images, catalog)
        for x, y in ((inv.EQUIP_FACE_X[0], 216), (inv.EQUIP_FACE_X[1], 361)):
            self.page[y:y+21, x:x+110] = scan.equip_full_templates["alt.png"][:21]
        scan._shot = Mock(return_value=self.page)
        with patch.object(inv.time, "sleep"):
            hits, _ = scan._stable_equip_hits(catalog, matrix, variants)
        self.assertEqual(list(hits), ["100"])
        self.assertEqual(hits["100"][2], "alt.png")
        self.assertIn(hits["100"][1], [(149, 237), (289, 382)])
        self.assertTrue(scan.stable_equip_layout)

    def flash_inventory(self):
        catalog = [{"id": "100"}, {"id": "101"}]
        scan, matrix, variants = self.setup_inventory(
            {"f_1000.png": self.art, "f_1010.png": self.make_art()}, catalog
        )
        scan.context.tasker = SimpleNamespace(stopping=False)
        for j, name in enumerate(("f_1000.png", "f_1010.png")):
            x = inv.EQUIP_FACE_X[j]
            self.page[214:256, x:x+110] = scan.equip_full_templates[name]
        flash = self.page.copy()
        flash[214:256, 94:204] = self.with_flash(self.page[214:256, 94:204])
        return scan, (catalog, matrix, variants), flash

    @patch.object(inv.time, "sleep")
    def test_inventory_recovers_only_after_two_consecutive_clear_hits(self, _sleep):
        scan, args, flash = self.flash_inventory()
        # 第一帧是刷新截图缓存时主动丢弃的帧。
        for frames, expected in (
            ([self.page, self.page], {"100", "101"}),
            ([flash, self.page, self.page], {"100", "101"}),
            ([self.page, flash, self.page, self.page], {"100", "101"}),
            ([flash, flash, self.page, self.page], {"100", "101"}),
            ([flash, flash, self.page, flash], {"101"}),
            ([flash, flash, flash, flash], {"101"}),
        ):
            with self.subTest(shots=len(frames), expected=expected):
                scan._shot = Mock(side_effect=[self.page, *frames])
                hits, _ = scan._stable_equip_hits(*args)
                self.assertEqual(set(hits), expected)
                self.assertEqual(scan._shot.call_count, len(frames) + 1)

    @patch.object(inv.time, "sleep")
    def test_inventory_does_not_mix_pages_or_keep_hits_after_cancellation(self, _sleep):
        scan, args, flash = self.flash_inventory()
        other = np.full_like(self.page, 185)
        scan._shot = Mock(side_effect=[self.page, flash, flash, other])
        hits, _ = scan._stable_equip_hits(*args)
        self.assertEqual(hits, {})
        self.assertFalse(scan.stable_equip_layout)
        scan._shot = Mock(side_effect=[self.page, flash, flash])

        def stop(delay):
            if delay == f.equip_fusion.FLASH_RETRY_SECONDS:
                scan.context.tasker.stopping = True

        _sleep.side_effect = stop
        self.assertEqual(scan._stable_equip_hits(*args), ({}, None))
        self.assertEqual(scan._shot.call_count, 3)

    def test_ambiguous_different_ids_are_not_recorded(self):
        images = {"f_1000.png": self.art, "f_1010.png": self.art}
        scan, matrix, variants = self.setup_inventory(images, [{"id": "100"}, {"id": "101"}])
        self.page[214:256, 94:204] = scan.equip_full_templates["f_1000.png"]
        self.assertEqual(scan._match_equip_image(self.page, matrix, variants), {})

    def test_inventory_last_eligible_row_reviews_shifted_and_masked_art(self):
        ef = f.equip_fusion
        scan, matrix, variants = self.setup_inventory(
            {"f_1000.png": self.art}, [{"id": "100"}]
        )
        # 网格估计 y=662，实图向下偏移两像素。首尾不完整的两行必须排除。
        grid = scan._small_icon_row_candidates(self.page)
        grid[0]["origins"] = [41, 638, 787]
        scan._small_icon_row_candidates = lambda _: grid
        strip = self.page[664:706, 94:204]
        for corners in (False, True):
            with self.subTest(corners=corners):
                strip[:] = scan.equip_full_templates["f_1000.png"]
                if corners:
                    self.obstruct_corners(strip)
                    strip[32:] = (82, 126, 180)
                else:
                    strip[35:] = 82
                with patch.object(ef, "_bottom_review", wraps=ef._bottom_review) as fast, \
                        patch.object(ef, "_masked_review", wraps=ef._masked_review) as masked:
                    hits = scan._match_equip_image(self.page, matrix, variants)
                fast.assert_called_once()
                self.assertEqual(masked.call_count, int(corners))
                self.assertEqual(hits["100"][1], (149, 685))

    def test_switch_restores_legacy_matching_in_both_paths(self):
        scan, matrix, variants = self.setup_inventory(
            {"f_1000.png": self.art}, [{"id": "100"}], enabled=False
        )
        self.page[214:256, 94:204] = scan.equip_full_templates["f_1000.png"]
        self.page[425:481, 111:258] = self.art
        self.action.context = scan.context
        self.action._init_paths()
        with patch.object(f.equip_fusion, "find_in_list", side_effect=AssertionError), \
                patch.object(f.equip_fusion, "shortlist", side_effect=AssertionError):
            hits = scan._match_equip_image(self.page, matrix, variants)
            self.assertEqual(hits["100"][1], (149, 235))
            self.assertEqual(self.action._match_equip_list(self.page, self.art)[1], (184, 453))


if __name__ == "__main__":
    unittest.main()
