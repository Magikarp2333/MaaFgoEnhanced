"""Exercise the private desktop download service without a network or game."""
import hashlib
import io
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from console import components as c


SOURCE = b"mock upstream archive"


def response(content=SOURCE):
    stream = io.BytesIO(content)
    stream.status = 200
    stream.headers = {}
    return stream


class ConsoleComponentsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(c, "SOURCE_SIZE", len(SOURCE)))
        self.enterContext(patch.object(c, "SOURCE_SHA", hashlib.sha256(SOURCE).hexdigest()))
        self.network = self.enterContext(patch.object(c, "_connect", side_effect=lambda _: response()))
        self.service = c.Components(self.root)
        self.path = self.service.files["source"]

    def start(self, kind="source"):
        result = self.service.handle({"action": "start", "kind": kind})
        self.assertTrue(result["job"]["running"])

    def finish(self):
        self.service.thread.join(5)
        self.assertFalse(self.service.thread.is_alive())
        self.assertFalse(list(self.service.base.glob(".download-*")))
        return self.service.handle({"action": "status"})

    def test_status_is_local_and_download_keeps_the_zip(self):
        status = self.service.handle({"action": "status"})
        self.assertFalse(status["source"]["ready"])
        self.assertIn(status["revision"], c.SOURCE_URL)
        self.assertFalse(self.service.base.exists())
        self.network.assert_not_called()
        self.start()
        status = self.finish()
        self.assertTrue(status["source"]["ready"])
        self.assertFalse(status["runtime"]["ready"])
        self.assertEqual(status["job"]["state"], "done")
        self.assertEqual(status["job"]["received"], len(SOURCE))
        self.assertEqual(self.path.read_bytes(), SOURCE)
        with self.assertRaisesRegex(ValueError, "无需重复"):
            self.start()
        with patch.object(c.Components, "_open") as show:
            self.service.handle({"action": "open", "kind": "source"})
            show.assert_called_once_with("source")
        self.network.assert_called_once_with(c.SOURCE_URL)

    def test_wrong_size_or_digest_never_published_and_retry_works(self):
        self.network.side_effect = [response(SOURCE[:-1]), response(SOURCE + b"!"),
                                   response(SOURCE.upper()), response()]
        for _ in range(3):
            self.start()
            result = self.finish()
            self.assertEqual(result["job"]["state"], "failed")
            self.assertFalse(self.path.exists())
        self.start()
        self.assertTrue(self.finish()["source"]["ready"])

    def test_build_from_source_can_resume_after_cancel_without_fetching_zip_twice(self):
        kit = self.root / "kit"
        kit.mkdir()
        (kit / "manifest.json").write_text("{}")
        self.enterContext(patch.object(c.bridge, "KIT", kit))
        compiled = c.bridge.destination(self.service.base)
        ready = threading.Event()
        interrupted = threading.Event()

        def build(source, base, *, checkpoint, report):
            self.assertEqual(source.read_bytes(), SOURCE)
            self.assertEqual(base, self.service.base)
            report("正在编译", c.bridge_data.SIZE)
            if not ready.is_set():
                ready.set()
                interrupted.wait(5)
                checkpoint()
            compiled.mkdir(parents=True)

        with (patch.object(c.build_laplace_bridge, "build", side_effect=build) as builder,
              patch.object(c.bridge, "verify") as verify):
            self.start("bridge")
            try:
                self.assertTrue(ready.wait(3))
                self.service.handle({"action": "cancel"})
            finally:
                interrupted.set()
            result = self.finish()
            self.assertEqual(result["job"]["state"], "cancelled")
            self.assertTrue(result["source"]["ready"])
            self.assertFalse(result["bridge"]["ready"])
            self.assertEqual(result["bridge"]["size"], c.bridge_data.SIZE)
            self.start("bridge")
            result = self.finish()
            self.assertTrue(result["bridge"]["ready"])
            self.assertFalse(result["runtime"]["ready"])
            self.assertEqual(result["job"]["state"], "done")
            verify.assert_called_once_with(compiled)
            with self.assertRaisesRegex(ValueError, "无需重复"):
                self.start("bridge")
            self.assertEqual(builder.call_count, 2)
        self.network.assert_called_once_with(c.SOURCE_URL)

    def test_missing_kit_and_invalid_existing_zip_block_build(self):
        with patch.object(c.bridge, "KIT", self.root / "kit"), patch.object(c.build_laplace_bridge, "build") as build:
            with self.assertRaisesRegex(ValueError, "编译工具"):
                self.start("bridge")
            c.bridge.KIT.mkdir()
            (c.bridge.KIT / "manifest.json").write_text("{}")
            self.path.parent.mkdir(parents=True)
            self.path.write_bytes(SOURCE.upper())
            with self.assertRaisesRegex(ValueError, "源码"):
                self.start("bridge")
            build.assert_not_called()
            self.network.assert_not_called()
            self.assertEqual(self.path.read_bytes(), SOURCE.upper())

    def test_rejects_untrusted_inputs_existing_files_and_redirects(self):
        for args in ({"action": "start", "kind": "url"}, {"action": "start", "kind": "source", "url": "x"},
                     {"action": "open", "kind": "source", "path": "/tmp"}, {"action": "other"}):
            with self.assertRaises(ValueError):
                self.service.handle(args)
        with self.assertRaises(ValueError):
            self.service.handle({"action": "open", "kind": "source"})
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b"mine")
        with self.assertRaisesRegex(ValueError, "已保留"):
            self.start()
        self.assertEqual(self.path.read_bytes(), b"mine")
        req = c.request.Request(c.installer.URL)
        for url in ("http://release-assets.githubusercontent.com/x", "https://example.com/x",
                    "https://release-assets.githubusercontent.com@example.com/test"):
            with self.assertRaisesRegex(ValueError, "跳转"):
                c._ReleaseRedirect().redirect_request(req, None, 302, "", {}, url)
        self.network.assert_not_called()

    def test_directory_redirect_cannot_write_to_another_instance(self):
        other = self.root / "unrelated"
        other.mkdir()
        try:
            (self.root / "config").symlink_to(other, target_is_directory=True)
        except OSError:
            self.skipTest("symlinks unavailable")
        with self.assertRaisesRegex(ValueError, "重定向"):
            self.start()
        self.assertEqual(list(other.iterdir()), [])
        self.network.assert_not_called()

    def test_cancel_does_not_block_status_or_publish_partial_files(self):
        release = threading.Event()
        connected = threading.Event()

        def slow(_):
            connected.set()
            release.wait(5)
            return response()

        self.network.side_effect = slow
        self.start()
        try:
            self.assertTrue(connected.wait(3))
            with self.assertRaisesRegex(ValueError, "正在进行"):
                self.start()
            other = c.Components(self.root)
            other.handle({"action": "start", "kind": "source"})
            other.thread.join(2)
            self.assertIn("其他实例", other.handle({"action": "status"})["job"]["message"])
            result = self.service.handle({"action": "cancel"})
            self.assertEqual(result["job"]["state"], "canceling")
        finally:
            release.set()
        self.assertEqual(self.finish()["job"]["state"], "cancelled")
        self.assertFalse(self.path.exists())

    def test_mac_bundle_and_shared_profile_use_primary_data_not_signed_app(self):
        app = self.root / "Enhanced.app/Contents/Resources/MaaFgo"
        data = self.root / "data"
        profile = data / "Instances/test"
        profile.mkdir(parents=True)
        (profile / ".shared-runtime").touch()
        with patch.object(c.paths, "_INSTALL", app), patch.object(c.paths, "_APP_DATA", data):
            self.service = c.Components(profile)
            self.start()
            result = self.finish()
            self.assertTrue(Path(result["source"]["path"]).is_relative_to(data / "config/Farm"))
            self.assertFalse((profile / "config").exists())
            self.assertFalse(app.exists())

    def test_runtime_fetches_only_platform_archives_and_never_builds_official_source(self):
        def downloaded(url, archive, size, sha, progress):
            archive.write_bytes(b"mock")
            progress(size)

        for system in ("win32", "darwin"):
            with (self.subTest(system=system), patch.object(c.sys, "platform", system),
                  patch.object(c.platform, "machine", return_value="arm64"),
                  patch.object(c, "_download", side_effect=downloaded) as fetch,
                  patch.object(c.installer, "install_downloaded") as install):
                self.service = c.Components(self.root)
                self.start("runtime")
                job = self.finish()["job"]
                self.assertEqual(job["state"], "done")
                self.assertEqual(job["received"], job["total"])
                urls = [call.args[0] for call in fetch.call_args_list]
                self.assertEqual(urls, [c.installer.URL] + ([c.installer.MAC_URL] if system == "darwin" else []))
                self.assertEqual(install.call_args.args[1], self.root)
                self.assertEqual(install.call_args.kwargs["mac_archive"] is not None, system == "darwin")
                self.assertFalse(self.path.exists())
