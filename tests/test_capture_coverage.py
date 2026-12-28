"""Anonymous read-only audits of synthetic login responses."""
import base64
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
import gzip
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import quote_from_bytes

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
from test_stat_import import CODE, CATALOG, fixture
import audit_capture_coverage as audit


NOW = datetime(2026, 12, 29, 3, tzinfo=timezone.utc)


def capture():
    doc = fixture()
    doc["cache"]["serverTime"] = int(NOW.timestamp())
    rows = doc["cache"]["replaced"]
    rows["userEventMission"] = [dict(missionId=2003431, missionTargetId=100493, missionProgressType=4)]
    rows["userEventMissionFix"] = [dict(missionId=2003432, num=8)]
    rows["userEventMissionConditionDetail"] = [
        dict(conditionDetailId=2002529, missionTargetId=100493, progressNum=19),
        dict(conditionDetailId=2002530, missionTargetId=100493, progressNum=5)]
    return doc


def report(doc, now=NOW):
    return audit.audit_capture(json.dumps(doc).encode(), CATALOG, now=now)


class CoverageTests(unittest.TestCase):
    def assert_redacted(self, text):
        for private in (CODE, "900876543", "99887766", "secret-key", "secret-name", "2003431", "2002529",
                        "100493", "100101", "9400340", "1350000", "12345678", "userId", "private-file"):
            self.assertNotIn(private, text)

    def test_direct_coverage_and_capped_servants_not_targeted(self):
        result = report(capture())
        self.assertTrue(result["ok"])
        self.assertEqual(result["servants"]["total"], 2)
        self.assertEqual(result["servants"]["known"], {
            "lv": 2, "limitCount": 1, "skillLvs": 1, "tdLv": 1, "atkFou": 1, "hpFou": 1, "appendLvs": 2,
            "bond_level": 2, "bond_limit": 2, "bondValue": 1})
        self.assertEqual(result["equips"]["known"], {"lv": 1, "limitBreak": 1})
        self.assertEqual(result["mysticCodes"], {"present": True, "total": 1, "known": 1})
        self.assertEqual(result["userQuest"], {"present": True, "total": 3, "known": 2})
        self.assertEqual(result["boxOCR"]["review"], {})
        self.assertEqual(set(result["boxOCR"]["skip"]), set(audit.PAGES))
        self.assert_redacted(json.dumps(result))

    def test_missing_columns_and_explicit_zero(self):
        doc = capture()
        rows = doc["cache"]["replaced"]
        rows["userSvt"][0]["adjustAtk"] = 0
        del rows["userSvt"][0]["skillLv3"], rows["userSvt"][0]["adjustHp"]
        del rows["userSvt"][1]["lv"], rows["userSvt"][1]["limitCount"]
        del rows["userSvtAppendPassiveSkillLv"], rows["userEquip"], rows["userQuest"]
        result = report(doc)
        self.assertEqual(result["servants"]["known"]["atkFou"], 1)
        self.assertEqual(result["servants"]["skillSlots"], dict(known=2, total=6))
        self.assertEqual(result["servants"]["known"]["skillLvs"], 0)
        self.assertEqual(result["equips"]["known"], {"lv": 0, "limitBreak": 0})
        self.assertFalse(result["userQuest"]["present"])
        self.assertEqual(result["boxOCR"]["review"],
                         dict(skills=1, append=1, hpFou=1, equips=1, mystic=1))
        del rows["userSvtCollection"]
        result = report(doc)
        self.assertEqual(result["boxOCR"]["review"]["details"], 2)
        self.assertEqual(result["servants"]["known"]["bond_level"], 0)

    def test_duplicate_and_storage_only_cards_are_not_new_candidates(self):
        doc = capture()
        rows = doc["cache"]["replaced"]
        rows["userSvt"].extend([dict(rows["userSvt"][0], svtId=100100, id=10),
                                dict(rows["userSvt"][1], id=11)])
        rows["userSvtStorage"].append(dict(id=8, svtId=800100, lv=30))
        result = report(doc)
        self.assertEqual(result["servants"]["duplicateGroups"], 1)
        self.assertEqual(result["servants"]["total"], 1)
        self.assertEqual(result["equips"]["total"], 1)
        self.assertEqual(result["equips"]["duplicateGroups"], 1)
        self.assertFalse(result["boxOCR"]["review"])

    def test_weekly_coverage_distinguishes_capture_time_from_reusability(self):
        doc = capture()
        for days, freshness, known in [(-1, "future", 0), (0, "same_day", 6), (1, "same_week", 1)]:
            with self.subTest(days=days):
                week = report(doc, NOW+timedelta(days=days))["weekly"]
                self.assertEqual(week["atCapture"], {"known": 6, "total": 6})
                self.assertEqual(week["freshness"], freshness)
                self.assertEqual(week["atLaunch"]["known"], known)
        with patch.object(audit, "weekly_entry", return_value=(NOW.date(), None)):
            self.assertEqual(report(doc)["weekly"]["freshness"], "no_schedule")
        doc["cache"]["serverTime"] -= 7 * 86400
        week = report(doc)["weekly"]
        self.assertEqual(week["freshness"], "other_week")
        self.assertEqual(week["atLaunch"], {"known": 0, "total": 6, "ocr": 6})
        del doc["cache"]["serverTime"]
        self.assertEqual(report(doc)["weekly"]["freshness"], "unknown")

    def test_untrusted_accounts_and_errors_never_return_original_fields(self):
        doc = capture()
        doc["cache"]["replaced"]["userSvt"][0]["userId"] = 2
        self.assertFalse(report(doc)["ok"])
        self.assert_redacted(json.dumps(report(doc)))
        for raw in [b"not-json secret-key", b'{"secret-name":"secret-key","secret-name":2}',
                    gzip.compress(b"secret-key"), b"\x1f\x8bsecret-key"]:
            result = audit.audit_capture(raw, CATALOG)
            self.assertFalse(result["ok"])
            self.assert_redacted(json.dumps(result))

    def test_http_transcript_accepts_one_login_and_discards_headers(self):
        source = json.dumps(capture()).encode()
        head = (b"Export\r\nPOST /game/api?op=toplogin&x=2 HTTP/1.1\r\n"
                b"Cookie: secret-key\r\n\r\nrequest\r\nHTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n\r\n")
        encoded = quote_from_bytes(base64.b64encode(source)).encode()
        transcript = head + encoded + b"\r\n\r\nNote\r\nsecret-name"
        for raw in (transcript, gzip.compress(transcript), head + source, head + gzip.compress(source)):
            result = audit.audit_capture(raw, CATALOG, now=NOW)
            self.assertEqual(result, report(capture()))
            self.assert_redacted(json.dumps(result))
        for raw in (transcript + b"\r\n" + transcript, head.replace(b"200 OK", b"404 Failed") + encoded,
                    head.replace(b"toplogin", b"other") + encoded, head + encoded + b"\r\n" + encoded):
            self.assertFalse(audit.audit_capture(raw, CATALOG, now=NOW)["ok"])

    def test_cli_input_order_redaction_encodings_and_no_side_effects(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            raw = json.dumps(capture()).encode()
            compressed = gzip.compress(raw)
            for ext, data in (("json", raw), ("gz", compressed),
                              ("txt", quote_from_bytes(base64.b64encode(compressed)).encode())):
                (path / f"private-file.{ext}").write_bytes(data)
            before = {p: p.read_bytes() for p in path.iterdir()}
            names = [str(p) for p in before] + [str(path / "private-file.not-found")]
            for flags in (["--json"], []):
                out, err = StringIO(), StringIO()
                with patch.object(audit, "catalog", return_value=CATALOG), redirect_stdout(out), redirect_stderr(err):
                    self.assertEqual(audit.main(flags + names), 1)
                self.assert_redacted(out.getvalue()+err.getvalue())
                self.assertNotIn(str(path), out.getvalue()+err.getvalue())
                if flags:
                    results = json.loads(out.getvalue())
                    self.assertEqual([r["ok"] for r in results], [True, True, True, False])
                    self.assertEqual(results[0], results[2])
            self.assertEqual(before, {p: p.read_bytes() for p in path.iterdir()})


if __name__ == "__main__":
    unittest.main()
