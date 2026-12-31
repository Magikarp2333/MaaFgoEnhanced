"""Chaldea stable release opt-in, pin checks and fail-safe local activation."""
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from agent.battle_editor.farm import bridge
from console import components as c, source_updates as updates


def source(revision, *, extra=None):
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w") as archive:
        archive.comment = revision.encode()
        for name in ("LICENSE", "pubspec.yaml", "lib/main.dart", "lib/app/battle/models/battle.dart"):
            archive.writestr(f"chaldea-{revision}/{name}", b"fixture")
        if extra:
            archive.writestr(extra, b"x")
    return result.getvalue()


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.now = self.enterContext(patch.object(updates.time, "time", return_value=1_800_000_000))
        self.service = c.Components(self.root)
        self.base = self.service.base
        self.kit = self.root / "kit"
        self.kit.mkdir()
        (self.kit / "manifest.json").write_text("{}")
        self.enterContext(patch.object(bridge, "KIT", self.kit))
        self.commit = "a" * 40
        self.tag = "v2.7.0"
        self.body = source(self.commit)
        self.network = self.enterContext(patch.object(c, "_connect", side_effect=self.connect))
        self.builder = self.enterContext(patch.object(c.build_laplace_bridge, "build"))
        self.enterContext(patch.object(bridge, "verify"))

    def connect(self, url):
        data = {
            updates.API + "/releases/latest": json.dumps({"tag_name": self.tag, "draft": False,
                                                          "prerelease": False}).encode(),
            updates.API + "/commits/" + self.tag: json.dumps({"sha": self.commit}).encode(),
            updates.ARCHIVES + self.commit: self.body,
        }[url]
        result = io.BytesIO(data)
        result.status, result.headers = 200, {}
        return result

    def finish(self, **args):
        result = self.service.handle(args or {"action": "start", "kind": "update"})
        self.assertTrue(result["job"]["running"])
        self.service.thread.join(5)
        self.assertFalse(self.service.thread.is_alive())
        return self.service.handle({"action": "status"})

    def compatible(self):
        self.tag, self.commit = bridge.STABLE_TAG, bridge.STABLE_REVISION
        self.body = source(self.commit)
        digest = hashlib.sha256(self.body).hexdigest()
        self.enterContext(patch.dict(bridge.SOURCES, {self.commit: (len(self.body), digest)}))
        self.enterContext(patch.object(bridge, "STABLE_SHA", digest))
        self.enterContext(patch.object(bridge, "STABLE_SIZE", len(self.body)))

    def test_opt_in_persists_and_future_source_never_runs(self):
        self.assertFalse(self.service.handle({"action": "status"})["update"]["enabled"])
        self.service.handle({"action": "autoUpdate"})
        self.network.assert_not_called()
        old = bridge.destination(self.base)
        old.mkdir(parents=True)
        result = self.finish(action="setAutoUpdate", enabled=True)
        self.assertTrue(result["update"]["enabled"] and result["update"]["ready"])
        self.assertFalse(result["update"]["compatible"])
        self.assertEqual(result["revision"], bridge.REVISION)
        self.assertEqual(self.service.updates.saved().read_bytes(), self.body)
        self.assertEqual(bridge.available(self.base), old)
        self.service = c.Components(self.root)
        self.assertFalse(self.service.handle({"action": "autoUpdate"})["job"]["running"])
        self.assertEqual(self.network.call_count, 3)
        self.now.return_value += updates.DAY
        self.finish(action="autoUpdate")
        self.assertEqual(self.network.call_count, 5)  # existing ZIP reused
        self.service.handle({"action": "setAutoUpdate", "enabled": False})
        self.now.return_value += updates.DAY
        self.assertFalse(c.Components(self.root).handle({"action": "autoUpdate"})["update"]["enabled"])
        self.assertEqual(self.network.call_count, 5)
        self.builder.assert_not_called()

    def test_manual_update_can_retry_after_failed_build_without_losing_previous_kernel(self):
        self.compatible()
        old = bridge.destination(self.base, previous=True)
        old.mkdir(parents=True)
        self.builder.side_effect = ValueError("自检失败")
        result = self.finish()
        self.assertEqual(result["job"]["state"], "failed")
        self.assertTrue(result["bridge"]["ready"])
        self.assertEqual(result["revision"], bridge.REVISION)
        self.assertEqual(bridge.available(self.base), old)
        self.assertTrue(result["update"]["ready"])
        self.assertFalse(result["update"]["enabled"])
        new = bridge.destination(self.base, self.commit)
        self.builder.side_effect = lambda *a, **kw: new.mkdir()
        result = self.finish()
        self.assertEqual(self.builder.call_args.kwargs["revision"], self.commit)
        self.assertEqual(bridge.available(self.base), new)
        self.assertEqual(result["revision"], self.commit)
        self.assertTrue(result["source"]["ready"])
        self.assertTrue(old.exists())
        self.assertEqual(self.network.call_count, 5)

    def test_no_redirect_or_unpinned_load_on_invalid_tags_commit_or_digest(self):
        self.tag = "../main"
        self.assertEqual(self.finish()["job"]["state"], "failed")
        self.assertEqual(self.network.call_count, 1)
        self.tag = bridge.STABLE_TAG
        self.assertEqual(self.finish()["job"]["state"], "failed")
        self.commit = bridge.STABLE_REVISION
        self.body = source(self.commit)
        self.assertEqual(self.finish()["job"]["state"], "failed")
        self.assertFalse((self.base / "sources").exists())
        self.builder.assert_not_called()

    def test_no_downgrade_or_bad_zip_replaces_an_accepted_archive(self):
        self.finish()
        saved = self.service.updates.saved()
        good = saved.read_bytes()
        self.tag = "v2.6.9"
        self.assertEqual(self.finish()["job"]["state"], "failed")
        self.tag = "v2.7.1"
        self.commit = "b" * 40
        for raw in (b"bad zip", good, source(self.commit, extra="../file")):
            self.body = raw
            self.assertEqual(self.finish()["job"]["state"], "failed")
            self.assertEqual(self.service.updates.saved(), saved)
            self.assertEqual(saved.read_bytes(), good)
        self.builder.assert_not_called()

    def test_update_never_accepts_a_url_or_loose_boolean(self):
        for args in ({"action": "setAutoUpdate", "enabled": 1},
                     {"action": "start", "kind": "update", "url": "other"},
                     {"action": "autoUpdate", "revision": "custom"}):
            with self.assertRaises(ValueError):
                self.service.handle(args)
        self.network.assert_not_called()
