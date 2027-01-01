"""The editor may count, prefetch and refresh without re-reading every document."""

import concurrent.futures
import os
import tempfile
import threading
import unittest
from unittest.mock import patch

from agent.battle_editor.storage import BattleStorage, EditorError, digest, encode_json


def team(name):
    return {"team": {"name": name, "onFieldSvts": [{"svtId": 101}]}}


class LibraryLoadingTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = BattleStorage(directory.name)
        self.battle = self.store.battle_dir / "方案.json"
        self.battle.write_bytes(encode_json(team("甲")))
        self.draft = self.store.draft_dir / "draft.json"
        self.store.save_draft("draft", {"data": team("甲"), "revision": 0})

    def test_counts_match_listings_including_damaged_entries_without_reading_or_writing(self):
        (self.store.battle_dir / "bad.json").write_bytes(b"broken")
        (self.store.draft_dir / "bad.json").write_bytes(b"null")
        (self.store.battle_dir / "ignore.tmp").write_bytes(b"temporary")
        with patch.object(self.store, "_read", side_effect=AssertionError("unexpected read")):
            self.assertEqual(self.store.library_counts(), {"battles": 2, "drafts": 2})
        self.assertFalse((self.store.editor_dir / "library.json").exists())
        self.assertEqual(len(self.store.list_battles()["battles"]), 2)
        self.assertEqual(len(self.store.list_drafts()["drafts"]), 2)

    def test_refresh_reuses_summaries_and_reads_favorites_fresh(self):
        battle = self.store.list_battles()["battles"][0]
        draft = self.store.list_drafts()["drafts"][0]
        battle["servants"].clear()
        draft["title"] = "外部修改列表"
        BattleStorage(self.store.root).set_favorite(self.battle.name, True)
        with patch.object(self.store, "_read", wraps=self.store._read) as read:
            current = self.store.list_battles()["battles"][0]
            self.assertTrue(current["favorite"])
            self.assertEqual(current["servants"], [101])
            self.assertEqual(self.store.list_drafts()["drafts"][0]["title"], "甲")
            self.assertEqual([call.args[0].name for call in read.call_args_list], ["library.json"])

    def test_picker_projects_six_slots_and_first_three_turns_without_exposing_raw_data(self):
        data = {
            "team": {"name": "换人", "mysticCode": {"mysticCodeId": 20},
                     "onFieldSvts": [
                         {"svtId": 101, "equip1": {"id": 71}, "ceId": 99, "grandSvt": True,
                          "equip2": {"id": 72}, "equip3": {"id": 73}, "private": "hidden"},
                         {"svtId": 102, "supportType": "friend", "ceId": 99}],
                     "backupSvts": [{"svtId": 103, "equip1": {"id": 0}, "ceId": 99}, None, {"svtId": 104}]},
            "delegate": {"replaceMemberIndexes": [[0, 0]]},
            "actions": [
                {"type": "skill", "svt": 1, "skill": 2},
                {"type": "skill", "skill": 2},
                {"type": "attack", "attacks": [{"isTD": True, "svt": 1}, {"isAuto": True},
                                                {"isTD": True, "svt": 0, "actor": {"initialSlot": 3, "svtId": 103}}],
                 "maaExtraTurns": [{"actions": [{"type": "skill", "skill": 2}, {"type": "attack"}]}]},
                {"type": "attack", "attacks": []},
                {"type": "retire", "svt": 1, "actor": {"initialSlot": 1, "svtId": 102}},
                {"type": "attack", "attacks": [{"isTD": True, "svt": 1}, {"isTD": True, "anyServant": True}]},
                {"type": "skill", "skill": 0},
                {"type": "attack", "attacks": [{"isTD": True, "svt": 0}]},
            ],
        }
        self.battle.write_bytes(encode_json(data))
        row, = self.store.list_battles()["battles"]
        self.assertEqual(row["servants"], [101, 102])
        self.assertEqual(row["lineup"], [
            dict(svtId=101, supportType="none", ceId=71, ceIds=[71, 72, 73]),
            dict(svtId=102, supportType="friend", ceId=99, ceIds=[99]), None,
            dict(svtId=103, supportType="none", ceId=None, ceIds=[]), None,
            dict(svtId=104, supportType="none", ceId=None, ceIds=[])])
        self.assertEqual((row["turnCount"], row["extraTurnCount"]), (4, 1))
        self.assertEqual((row["skillCount"], row["npCount"], row["swapCount"]), (3, 5, 1))
        self.assertEqual(row["turnPreview"], [dict(skills=2, nps=[1, 3]), dict(skills=0, nps=[]),
                                              dict(skills=0, nps=[0, None])])
        self.assertTrue({"team", "actions", "delegate", "data"}.isdisjoint(row))
        self.assertNotIn("hidden", str(row))
        row["lineup"][0]["ceIds"].clear()
        row["turnPreview"][0]["nps"].clear()
        with patch.object(self.store, "_read", wraps=self.store._read) as read:
            again, = self.store.list_battles()["battles"]
            self.assertEqual([call.args[0].name for call in read.call_args_list], ["library.json"])
        self.assertEqual(again["lineup"][0]["ceIds"], [71, 72, 73])
        self.assertEqual(again["turnPreview"][0]["nps"], [1, 3])
        self.assertEqual(self.store.read_battle(self.battle.name)["data"], data)

    def test_picker_uses_laplace_starting_slots_and_includes_implicit_final_turn(self):
        data = {"appBuild": 10, "minBuild": 5,
                "team": {"onFieldSvts": [None, {"svtId": 101}, {"svtId": 102}],
                         "backupSvts": [{"svtId": 103}, {"svtId": 104}],
                         "mysticCode": {"mysticCodeId": 440}},
                "delegate": {"replaceMemberIndexes": [[1, 3]]},
                "actions": [{"type": "skill", "skill": 2},
                            {"type": "attack", "attacks": [{"isTD": True, "svt": i} for i in range(3)]},
                            {"type": "skill", "svt": 1, "skill": 1}]}
        self.battle.write_bytes(encode_json(data))
        row, = self.store.list_battles()["battles"]
        self.assertEqual(row["turnCount"], 2)
        self.assertEqual(row["turnPreview"], [dict(skills=1, nps=[1, 4, 3]), dict(skills=1, nps=[])])

    def test_picker_does_not_guess_missing_or_broken_entries(self):
        (self.store.battle_dir / "bad.json").write_bytes(b"broken")
        (self.store.battle_dir / "empty.json").write_bytes(encode_json({"team": {}}))
        data = {"team": {"onFieldSvts": [{"svtId": 101, "equip1": []}, {"svtId": {"bad": "hidden"}},
                                         {"supportType": "friend", "ceId": 91}],
                         "mysticCode": {"mysticCodeId": 210}, "backupSvts": "bad"},
                "delegate": {"replaceMemberIndexes": [["bad", 5]]},
                "actions": [None, {"type": "skill", "skill": False}, {"type": "skill", "skill": 2},
                            {"type": "attack", "attacks": [{"isTD": True, "svt": 0}, None, {"isTD": "no"}]},
                            {"type": "attack", "attacks": 1}]}
        self.battle.write_bytes(encode_json(data))
        rows = {row["name"]: row for row in self.store.list_battles()["battles"]}
        self.assertIn("error", rows["bad.json"])
        for name in ("bad.json", "empty.json"):
            self.assertEqual(rows[name]["lineup"], [None] * 6)
            self.assertEqual(rows[name]["turnPreview"], [])
            self.assertEqual(rows[name]["skillCount"], 0)
        row = rows[self.battle.name]
        self.assertEqual(row["servants"], [101, None, None])
        self.assertEqual(row["lineup"][2], dict(svtId=None, supportType="friend", ceId=91, ceIds=[91]))
        self.assertEqual(row["turnPreview"], [dict(skills=1, nps=[None]), dict(skills=0, nps=[])])
        self.assertNotIn("hidden", str(row))

    def test_external_replacement_damage_repair_and_deletion(self):
        old = self.store.list_battles()["battles"][0]
        self.store.list_drafts()
        replacement = self.battle.with_suffix(".tmp")
        replacement.write_bytes(encode_json(team("乙")))
        same_time = self.battle.stat().st_mtime_ns
        os.utime(replacement, ns=(same_time, same_time))
        os.replace(replacement, self.battle)
        current = self.store.list_battles()["battles"][0]
        self.assertEqual(current["title"], "乙")
        self.assertEqual(current["hash"], digest(self.battle.read_bytes()))
        self.assertEqual(current["createdAt"], old["createdAt"])
        self.assertNotEqual(current["hash"], old["hash"])
        with self.assertRaises(EditorError) as error:
            self.store.save_battle(self.battle.name, team("丙"), old["hash"])
        self.assertEqual(error.exception.code, "file_conflict")

        for path, key, listing in [(self.battle, "battles", self.store.list_battles),
                                    (self.draft, "drafts", self.store.list_drafts)]:
            before = path.read_bytes()
            path.write_bytes(b"broken")
            self.assertIn("error", listing()[key][0])
            path.write_bytes(before)
            self.assertNotIn("error", listing()[key][0])
            path.unlink()
            self.assertEqual(listing()[key], [])
        self.assertEqual(self.store.library_counts(), {"battles": 0, "drafts": 0})

    def test_draft_revision_and_external_in_place_edit_are_visible(self):
        self.store.list_battles()
        self.store.list_drafts()
        original_time = self.battle.stat().st_mtime_ns
        self.battle.write_bytes(encode_json(team("乙")))
        changed_time = original_time + 2_000_000_000
        os.utime(self.battle, ns=(changed_time, changed_time))
        self.store.save_draft("draft", {"data": team("乙"), "revision": 1})
        self.assertEqual(self.store.list_battles()["battles"][0]["title"], "乙")
        draft = self.store.list_drafts()["drafts"][0]
        self.assertEqual((draft["title"], draft["revision"]), ("乙", 2))

    def test_limits_never_hide_rows(self):
        with patch("agent.battle_editor.storage._SUMMARY_LIMIT", 1):
            self.store.list_battles()
            self.store.list_drafts()
            (self.store.battle_dir / "a.json").write_bytes(encode_json(team("乙")))
            self.store.save_draft("a", {"data": team("乙"), "revision": 0})
            self.assertEqual(len(self.store.list_battles()["battles"]), 2)
            self.assertEqual(len(self.store.list_drafts()["drafts"]), 2)
            self.assertEqual(len(self.store._battle_summaries), 1)
            self.assertEqual(len(self.store._draft_summaries), 1)

    def test_draft_prefetch_does_not_block_opening_battle(self):
        entered, release = threading.Event(), threading.Event()
        read = self.store._read

        def delay_draft(path):
            if path == self.draft:
                entered.set()
                release.wait(5)
            return read(path)

        with patch.object(self.store, "_read", side_effect=delay_draft), \
                concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            pending = pool.submit(self.store.list_drafts)
            try:
                self.assertTrue(entered.wait(2))
                opened = pool.submit(self.store.read_battle, self.battle.name)
                self.assertEqual(opened.result(timeout=2)["data"], team("甲"))
            finally:
                release.set()
            self.assertEqual(len(pending.result(timeout=2)["drafts"]), 1)

    def test_replacing_cached_document_with_escaping_link_never_shows_old_summary(self):
        self.store.list_battles()
        self.store.list_drafts()
        target = self.store.root / "outside.json"
        target.write_bytes(encode_json(team("乙")))
        for path, key, listing in [(self.battle, "battles", self.store.list_battles),
                                    (self.draft, "drafts", self.store.list_drafts)]:
            path.unlink()
            try:
                path.symlink_to(target)
            except OSError:
                self.skipTest("当前环境不支持符号链接")
            self.assertIn("error", listing()[key][0])


if __name__ == "__main__":
    unittest.main()
