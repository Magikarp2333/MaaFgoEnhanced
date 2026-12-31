"""Offline current-quest lookups and public-index refresh. No game or player data."""
import gzip
import io
import json
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from agent.battle_editor import current_quest as current
from agent.modules.farm import quest_catalog as catalog


# CN 2026-12-31. The rotating event window uses the real source dates below.
AT = 1798686000


def phase(qid, name="北门的巡逻", *, war=5012, ap=40, phase=1, **options):
    return dict({"id": qid, "type": "event", "name": name, "afterClear": "repeatLast", "phase": phase,
                 "consumeType": "ap", "consume": ap, "flags": ["displayLoopmark"], "warId": war,
                 "spotName": "北门", "openedAt": AT - 900, "closedAt": AT + 120}, **options)


WARS = [{"id": n, "flags": ["isEvent"], "eventId": n * 2, "eventName": title}
        for n, title in ((5012, "月光祭"), (7000, "森林祭"))]


class QuestCatalogTests(unittest.TestCase):
    def test_stdlib_mobile_import_and_default_offline_lookup_share_desktop_cache(self):
        agent = Path(__file__).resolve().parents[1] / "agent"
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = catalog._cache(root)
        path.parent.mkdir(parents=True)
        at = catalog.qm.read_index(catalog.qm.BUNDLED)["updated"] + 1
        rows = catalog._project([phase(17, openedAt=at, closedAt=at + 100)], WARS, at)
        path.write_text(json.dumps(dict(version=1, updated=at, quests=rows)), encoding="utf-8")
        script = """
import sys
sys.path.insert(0, sys.argv[1])
from modules.farm import quest_catalog
assert not any(n == 'maa' or n.startswith('battle_editor') for n in sys.modules)
assert 'modules.formation' not in sys.modules and 'battle.core.models' not in sys.modules
def offline(path):
    raise AssertionError(path)
quest_catalog._fetch = offline
quest_catalog.time.time = lambda: int(sys.argv[3])
result = quest_catalog.resolve_current_quest(['北门的巡逻', 'AP40'], project_root=sys.argv[2])
assert result['questId'] == 17, result
"""
        subprocess.run([sys.executable, "-B", "-I", "-S", "-c", script, str(agent), str(root), str(at)],
                       check=True, timeout=15)

    def test_android_rejects_missing_system_certificate_store_and_verifies_host(self):
        trusted = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(catalog.sys, "platform", "android"))
        self.enterContext(patch.object(catalog, "_ANDROID_CA_DIRS", (trusted / "absent", trusted)))
        (trusted / "00000000.0").write_bytes(b"bad certificate")
        with self.assertRaises(ssl.SSLError):
            catalog._https_handler()
        certs = ssl.create_default_context().get_ca_certs(binary_form=True)
        if not certs:
            self.skipTest("No system CA certificate to exercise PEM loading")
        (trusted / "11111111.0").write_text(ssl.DER_cert_to_PEM_cert(certs[0]), encoding="ascii")
        context = catalog._https_handler()._context
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.cert_store_stats()["x509_ca"], 1)

    def test_macos_embedded_python_uses_system_pem_if_default_store_is_empty(self):
        with patch.object(catalog.sys, "platform", "darwin"), patch.object(ssl, "create_default_context") as create:
            create.return_value.cert_store_stats.return_value = {"x509_ca": 0}
            catalog._https_handler()
            create.return_value.load_verify_locations.assert_called_once_with(cafile="/etc/ssl/cert.pem")

    def test_public_download_rejects_redirects_and_limits_decompressed_size(self):
        with patch.object(catalog.urllib.request, "build_opener") as build, patch.object(catalog, "_LIMIT", 2):
            for content in [b"[]", b"[1]"]:
                body = io.BytesIO(gzip.compress(content))
                body.headers = {"Content-Encoding": "gzip"}
                build.return_value.open.return_value = body
                if content == b"[]":
                    self.assertEqual(catalog._fetch(catalog._WARS), [])
                else:
                    with self.assertRaises(ValueError):
                        catalog._fetch(catalog._WARS)
            request = build.return_value.open.call_args.args[0]
            self.assertEqual(request.full_url, "https://api.atlasacademy.io/export/CN/basic_war.json")
            self.assertIsNone(request.data)
            redirect = build.call_args.args[0]
            self.assertIsNone(redirect.redirect_request(request, None, 302, "", {}, "https://other.invalid/"))

    def test_official_atlas_uses_fixed_mirror_only_on_transport_or_server_failure(self):
        with patch.object(catalog, "_fetch_from", side_effect=[TimeoutError(), []]) as fetch:
            self.assertEqual(catalog._fetch(catalog._PHASES), [])
            self.assertEqual([c.args[1] for c in fetch.call_args_list],
                             [host + catalog._PHASES for host in (catalog.ATLAS_PRIMARY, catalog.ATLAS_URL)])
        for failure in (catalog.urllib.error.HTTPError("url", 302, "moved", {}, None),
                        catalog.urllib.error.URLError(ssl.SSLError("TLS")), ValueError("oversize")):
            with patch.object(catalog, "_fetch_from", side_effect=failure) as fetch:
                with self.assertRaises(type(failure)):
                    catalog._fetch(catalog._WARS)
                fetch.assert_called_once()


class CurrentQuestTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.clock = self.enterContext(patch.object(catalog.time, "time", return_value=AT))
        self.remote = self.enterContext(patch.object(catalog, "_fetch", side_effect=AssertionError("offline")))

    def lookup(self, *lines):
        return current.resolve_current_quest(lines, project_root=self.root, offline=True)

    def refresh(self, phases):
        self.enterContext(patch.object(catalog.qm, "BUNDLED", self.root / "absent"))
        self.remote.side_effect = {catalog._PHASES: phases, catalog._WARS: WARS}.__getitem__
        current.refresh_quest_index(project_root=self.root)
        self.remote.side_effect = AssertionError("unexpected network call")

    def assertNoQuest(self, result, status="unknown"):
        self.assertEqual(result["status"], status)
        self.assertNotIn("questId", result)
        self.assertNotIn("phase", result)

    def test_shipped_catalogue_maps_real_card_ocr_without_network(self):
        cases = [
            (["黑森林", "AP15", "永续疯狂帝国七丘之城"], 93000211, 3, "free"),
            (["宅邸残迹", "AP3", "燃烧污染都市冬木"], 93000001, 3, "free"),
            (["月球街道", "AP21", "新灵长后继战原型肇始"], 93040402, 3, "free"),
            (["冠位钻研战[骑兵]Ⅰ", "AP40", "风暴罐"], 94149831, 1, "grand"),
            (["冠位研钻战【骑兵】II", "ＡＰ ４０"], 94149832, 1, "grand"),
            (["搜集种火〈暗·枪篇〉 极级", "AP40"], 94061605, 1, "daily"),
        ]
        for lines, qid, phase_no, kind in cases:
            with self.subTest(lines=lines):
                match = self.lookup(*lines)
                self.assertEqual(match["status"], "matched", match)
                self.assertEqual((match["questId"], match["phase"], match["kind"]), (qid, phase_no, kind))
                self.assertEqual(match["questId"], catalog.qm.match_bundled_quest(lines)["questId"])
        self.remote.assert_not_called()
        self.assertFalse(catalog._cache(self.root).exists())

    def test_replay_real_limited_event_and_reject_after_closing(self):
        self.clock.return_value = 1796277600
        result = self.lookup("最终物资补给作战", "Ⅲ", "AP40")
        self.assertEqual((result["kind"], result["warId"], result["eventId"]), ("event", 8408, 80586))
        self.assertEqual((result["questId"], result["phase"]), (94151103, 1))
        mobile = catalog.qm.match_bundled_quest(["最终物资补给作战 III", "AP40"])
        self.assertEqual(mobile["questId"], 94151103)
        self.assertNoQuest(self.lookup("最终物资补给作战", "AP40"))
        for moment in (1796277599, 1796882399, AT):
            self.clock.return_value = moment
            self.assertNoQuest(self.lookup("最终物资补给作战 III", "AP40"))
            self.assertNoQuest(catalog.qm.match_bundled_quest(["最终物资补给作战 III", "AP40"]))
            self.assertIsNone(current.quest_by_id(94151103, 1, project_root=self.root))

    def test_empty_result_cannot_replace_index_even_with_grand_fallback(self):
        self.remote.side_effect = {catalog._PHASES: [], catalog._WARS: WARS}.__getitem__
        with self.assertRaises(catalog.ProjectError):
            current.refresh_quest_index(project_root=self.root)
        self.assertFalse(catalog._cache(self.root).exists())
        self.assertEqual(self.lookup("黑森林", "AP15")["questId"], 93000211)

    def test_never_guess_from_cost_spot_partial_title_or_conflicting_metadata(self):
        for words in ([], ["", "宅邸残迹"], ["AP3"], ["未确认坐标X-A", "AP3"], ["黑森"],
                      ["黑森林", "AP4"], ["黑森林", "AP15", "冬木"], ["大桥"]):
            with self.subTest(words=words):
                self.assertNotIn("questId", self.lookup(*words))
        self.assertNoQuest(self.lookup("黑森林", "AP15", "AP20"), "ambiguous")
        self.assertNoQuest(self.lookup("黑森林", "月球街道"), "ambiguous")

    def test_overlapping_event_titles_require_independent_evidence(self):
        self.refresh([phase(12), phase(13, war=7000)])
        self.assertNoQuest(self.lookup("北门的巡逻", "AP40"), "ambiguous")
        self.assertEqual(self.lookup("北门的巡逻", "森林祭", "AP40")["questId"], 13)
        self.assertNoQuest(self.lookup("北门的巡逻", "森林祭", "月光祭"))
        self.assertNoQuest(self.lookup("北门的巡逻", "AP10"))

    def test_refresh_downloads_only_two_public_urls_and_expiry_is_evaluated_each_time(self):
        self.refresh([phase(1, phase=2), phase(1), phase(2, openedAt=AT + 120, closedAt=AT + 500)])
        self.assertEqual(sorted(c.args[0] for c in self.remote.call_args_list),
                         sorted([catalog._WARS, catalog._PHASES]))
        self.assertEqual(self.lookup("北门的巡逻")["phase"], 2)
        self.assertEqual(current.quest_by_id(1, 2, project_root=self.root)["questId"], 1)
        for query in [(1, 1), (1, 2.0), (True, 2), (2, 1), (1111111, 2)]:
            self.assertIsNone(current.quest_by_id(*query, project_root=self.root))
        current.refresh_quest_index(project_root=self.root)
        self.assertEqual(self.remote.call_count, 2)
        self.clock.return_value = AT + 120
        self.assertIsNone(current.quest_by_id(1, 2, project_root=self.root))
        self.assertEqual(self.lookup("北门的巡逻")["questId"], 2)
        self.assertEqual(self.remote.call_count, 2)

    def test_failed_refresh_retains_last_good_snapshot_and_never_stores_ocr_text(self):
        self.refresh([phase(8, closedAt=AT + 3600)])
        path = catalog._cache(self.root)
        saved = path.read_bytes()
        self.clock.return_value = AT + 1200
        self.remote.side_effect = OSError("no response")
        result = current.resolve_current_quest(["北门的巡逻", "不应保存的文字"], project_root=self.root, offline=False)
        self.assertEqual(result["questId"], 8)
        self.assertTrue(result["refresh"])
        self.assertNotIn("不应保存的文字", json.dumps(result, ensure_ascii=False))
        self.assertEqual(path.read_bytes(), saved)
        self.remote.side_effect = {catalog._PHASES: [], catalog._WARS: WARS}.__getitem__
        with self.assertRaises(catalog.ProjectError):
            current.refresh_quest_index(project_root=self.root)
        self.assertEqual(path.read_bytes(), saved)

    def test_explicit_refresh_replaces_fresh_cache_even_for_same_name_and_ap(self):
        self.refresh([phase(13)])
        self.clock.return_value = AT + 1
        self.assertTrue(self.lookup("刚刚开放的新关卡", "AP40")["refresh"])
        self.assertEqual(self.lookup("北门的巡逻", "AP40")["questId"], 13)
        # A passive online lookup retains the 15-minute cache.
        self.remote.reset_mock()
        current.resolve_current_quest(["北门的巡逻", "AP40"], project_root=self.root, offline=False)
        self.remote.assert_not_called()
        # Force refresh must pick up a corrected ID and an unscheduled addition.
        rows = [phase(14, phase=2), phase(15, "刚刚开放的新关卡")]
        self.remote.side_effect = {catalog._PHASES: rows, catalog._WARS: WARS}.__getitem__
        current.refresh_quest_index(project_root=self.root, force=True)
        self.assertEqual(self.remote.call_count, 2)
        self.remote.side_effect = AssertionError("offline")
        self.assertIsNone(current.quest_by_id(13, 1, project_root=self.root))
        self.assertEqual(self.lookup("北门的巡逻", "AP40")["questId"], 14)
        self.assertEqual(self.lookup("刚刚开放的新关卡", "AP40")["questId"], 15)
        self.assertEqual(current.quest_by_id(14, 2, project_root=self.root)["phase"], 2)
        self.assertEqual(self.remote.call_count, 2)

    def test_restricted_and_nonrepeatable_stages_do_not_become_targets(self):
        self.refresh([phase(8, "可以周回", phase=2, afterClear="repeatFirst"),
                      phase(8, "可以周回", afterClear="repeatFirst"),
                      phase(3, "剧情关卡", afterClear="close"), phase(4, "遭遇关卡", flags=["raid"]),
                      phase(5, "初获掉落", flags=["dropFirstTimeOnly"]), phase(6, "占位关卡", ap=999)])
        self.assertEqual(self.lookup("可以周回")["phase"], 1)
        for q in ("剧情关卡", "遭遇关卡", "初获掉落", "占位关卡"):
            self.assertNoQuest(self.lookup(q))

    def test_unreadable_cache_falls_back_to_bundled_data(self):
        path = catalog._cache(self.root)
        path.parent.mkdir(parents=True)
        path.write_bytes(b"not json")
        self.assertEqual(self.lookup("宅邸残迹", "AP3")["questId"], 93000001)
