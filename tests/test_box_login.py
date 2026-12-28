"""External exporter contract. All test data is synthetic and no executable is started."""
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "tests"), str(ROOT / "tools")]
from battle_editor import box_accounts, box_login, login_provider
from battle_editor.box_management import BoxManagement, _revision
from battle_editor.farm.box import load_box
from battle_editor.storage import EditorError
from test_stat_import import CATALOG, CODE, fixture
from install_box_login import install


class ExporterTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows desktop client")
    def test_unmodified_binary_only_and_hash_checked_again_before_launch(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        source = root / "client fixture.exe"
        source.write_bytes(b"offline test stand-in")
        checksum = hashlib.sha256(source.read_bytes()).hexdigest()
        with patch.object(login_provider, "CLIENT_SHA256", checksum), patch("subprocess.Popen") as run:
            client = install(root, source)
            self.assertEqual(client.read_bytes(), source.read_bytes())
            self.assertEqual(install(root, source), client)
            self.assertEqual(list(client.parent.iterdir()), [client])
            box_login._launch(root)
            self.assertEqual(run.call_args.args[0], [str(client), "--data-dir", str(root / "config/BoxExporterData")])
            client.write_bytes(b"unexpected replacement")
            with self.assertRaises(EditorError):
                box_login._launch(root)
            self.assertEqual(run.call_count, 1)


class LoginTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.home, _ = box_accounts.bind(self.root, CODE)
        self.panel = BoxManagement(SimpleNamespace(root=self.root, catalog=lambda: CATALOG))
        self.addCleanup(self.panel.close_login)
        self.process = SimpleNamespace(poll=lambda: None)
        self.launch = self.enterContext(patch.object(box_login, "_launch", return_value=self.process))

    def post(self, action, body):
        return self.panel.dispatch("POST", "login-" + action, body)

    def prepare(self, auto=True):
        result = self.post("start", {"revision": _revision(self.root), "auto": auto, "method": "external"})
        self.target = Path(result.pop("savePath"))
        self.assertFalse(self.target.exists())
        self.assertEqual(self.target.name, "Box.json")
        self.assertNotIn(CODE, str(self.target))
        return result

    def start(self, doc=None, *, auto=True):
        key = self.prepare(auto)
        self.post("open", key)
        self.target.write_bytes(json.dumps(doc or fixture()).encode())
        self.assertEqual(self.post("status", key), {"status": "waiting"})
        return key

    def test_launch_is_separate_from_copy_and_cannot_be_redirected(self):
        key = self.prepare()
        self.launch.assert_not_called()
        self.assertEqual(self.panel.dispatch("GET", "login-info", None)["method"], "external")
        for data in ({"revision": _revision(self.root), "auto": True},
                     {"method": "external", "revision": _revision(self.root), "auto": True, "password": "no"}):
            with self.assertRaises(EditorError):
                self.post("start", data)
        with self.assertRaises(EditorError):
            self.post("open", {**key, "path": "not-allowed"})
        self.assertEqual(self.post("open", key)["status"], "opened")
        self.launch.assert_called_once_with(self.root)
        self.assertEqual(self.post("status", key)["status"], "waiting")
        self.post("cancel", key)
        self.assertFalse(self.target.parent.exists())

    def test_only_exact_file_is_consumed_and_never_returned(self):
        key = self.prepare()
        self.post("open", key)
        extra = self.target.with_name("unrelated.json")
        extra.write_bytes(b"unrelated")
        try:
            self.assertEqual(self.post("status", key)["status"], "waiting")
            self.target.write_bytes(b'{"cache":')
            self.assertEqual(self.post("status", key)["status"], "waiting")
            self.target.write_bytes(json.dumps(fixture()).encode())
            self.assertEqual(self.post("status", key)["status"], "waiting")
            receipt = self.post("status", key)
            self.assertEqual(receipt["status"], "updated")
            self.assertFalse(self.target.exists())
            self.assertEqual(extra.read_bytes(), b"unrelated")
            outputs = json.dumps(receipt) + "".join(p.read_text(encoding="utf8")
                                                    for p in (self.home / "config/Inventory").glob("*.json"))
            for private in (CODE, "secret-key", "secret-name", "userId", "99887766"):
                self.assertNotIn(private, outputs)
        finally:
            self.panel.close_login()
            extra.unlink(missing_ok=True)
            self.target.parent.rmdir()

    def test_bounded_input_and_malformed_json_are_cleaned_up(self):
        for raw in (b'{"secret":"do-not-reflect"}', b'0'*256):
            key = self.prepare()
            self.post("open", key)
            self.target.write_bytes(raw)
            with patch.object(box_login, "MAX_CAPTURE_BYTES", 128), self.assertRaises(EditorError) as error:
                self.post("status", key)
                self.post("status", key)
            self.assertNotIn("do-not-reflect", str(error.exception))
            self.assertFalse(self.target.exists())
            self.assertFalse(list((self.home / "config/Inventory").iterdir()))

    def test_reparse_or_linked_files_are_not_followed_or_deleted(self):
        key = self.prepare()
        self.post("open", key)
        other = self.root / "other.json"
        other.write_bytes(b"keep")
        # Use a link on the same volume as the receiving directory.
        try:
            self.target.hardlink_to(other)
        except OSError:
            self.skipTest("Hard links unavailable in the test folder")
        try:
            with self.assertRaises(EditorError):
                self.post("status", key)
            self.assertEqual(self.target.read_bytes(), b"keep")
            self.assertEqual(other.read_bytes(), b"keep")
        finally:
            self.target.unlink(missing_ok=True)
            self.target.parent.rmdir()

    def test_bad_executable_and_failed_start_do_not_touch_box(self):
        exe = self.root / "app.exe"
        exe.write_bytes(b"not the reviewed exporter")
        with self.assertRaises(ValueError):
            install(self.root, exe)
        self.launch.side_effect = EditorError("missing", "missing")
        key = self.prepare()
        with self.assertRaises(EditorError):
            self.post("open", key)
        self.assertFalse(self.target.parent.exists())
        self.assertFalse(list((self.home / "config/Inventory").iterdir()))

    def test_multiple_registered_installs_share_only_the_tool(self):
        homes = [self.root / "A", self.root / "B"]
        (self.root / "enhanced-instances.json").write_text(json.dumps({
            "instances": [{"root": r.name, "layer": "cn"} for r in homes]}))
        for i, root in enumerate(homes):
            box_accounts.bind(root, str(i+1)+CODE[1:])
        self.assertEqual(login_provider.runtime(homes[0]), self.root / "BoxExporter" / login_provider.VERSION)
        self.assertEqual(login_provider.runtime(homes[0]), login_provider.runtime(homes[1]))
        self.assertNotEqual(box_accounts.current(homes[0])[0], box_accounts.current(homes[1])[0])

    def test_auto_sync_and_one_use_poll(self):
        key = self.start()
        self.assertFalse(list((self.home / "config/Inventory").iterdir()))
        with self.assertRaises(EditorError):
            self.post("status", {"loginId": "wrong-tab"})
        result = self.post("status", key)
        self.assertEqual(result["status"], "updated")
        self.assertEqual(load_box(self.root)["servants"][100100]["appendLvs"], [1, 9, 0, 0, 0])
        self.assertNotIn(CODE, json.dumps(result))
        with self.assertRaises(EditorError):
            self.post("status", key)

    def test_preview_only_and_guarded_replacement(self):
        reply = self.post("status", self.start(auto=False))
        self.assertEqual(reply["status"], "preview")
        self.assertFalse(list((self.home / "config/Inventory").iterdir()))
        self.panel.dispatch("POST", "import-confirm", {"previewId": reply["preview"]["previewId"]})
        for table in ("userSvt", "userSvtAppendPassiveSkillLv", "userItem", "userSvtCollection"):
            doc = fixture()
            tables = doc["cache"]["replaced"]
            if table == "userSvt":
                tables[table].pop(2)
            elif table == "userSvtCollection":
                tables[table] = []
            else:
                del tables[table]
            reply = self.post("status", self.start(doc))
            self.assertEqual(reply["status"], "preview")
            self.assertTrue(any("暂停自动更新" in note for note in reply["preview"]["notes"]))
            self.assertIn(800100, load_box(self.root)["servants"])

    def test_stale_result_cancellation_and_shutdown(self):
        key = self.start()
        state = self.panel.login
        self.post("cancel", key)
        self.assertTrue(state.closed.is_set())
        self.assertFalse(self.target.parent.exists())
        with self.assertRaises(EditorError):
            self.post("status", key)
        key = self.start()
        self.panel.login.deadline = 0
        with self.assertRaises(EditorError):
            self.post("status", key)
        self.assertFalse(self.target.exists())
        key = self.prepare()
        self.post("open", key)
        self.process.poll = lambda: 0
        with self.assertRaises(EditorError):
            self.post("status", key)
        self.assertFalse(self.target.parent.exists())
        self.start()
        self.panel.close_login()
        self.assertFalse(self.target.parent.exists())
        self.assertFalse(list((self.home / "config/Inventory").iterdir()))

    def test_wrong_owner_and_switch_never_write_either_profile(self):
        doc = fixture()
        doc["cache"]["replaced"]["userGame"][0]["friendCode"] = "323456789012"
        with self.assertRaises(EditorError):
            self.post("status", self.start(doc))
        key = self.start()
        other, _ = box_accounts.bind(self.root, "323456789012")
        with self.assertRaises(EditorError):
            self.post("status", key)
        for home in (other, self.home):
            self.assertFalse(list((home / "config/Inventory").iterdir()))
