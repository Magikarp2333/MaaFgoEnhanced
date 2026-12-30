import json
from pathlib import Path
import tempfile
import unittest

from stdio_host import local_manifest


class ManifestTests(unittest.TestCase):
    def test_missing_adb_leaves_only_affected_profile_unbound(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / "adb").touch()
            source = base / "profiles.json"
            output = base / "session"
            output.mkdir()
            spec = {"maxParallel": 1, "instances": [
                {"alias": "one", "root": "a", "adb": "missing", "device": "emulator-1",
                 "avd": "MP-1", "autoReconnect": True,
                 "input": "AdbShell", "capture": "RawWithGzip"},
                {"alias": "two", "root": "b", "adb": "adb", "device": "emulator-2"},
            ]}
            source.write_text(json.dumps(spec), encoding="utf-8-sig")
            target = local_manifest(source, output)
            data = json.loads(target.read_text("utf-8"))
            self.assertEqual(data["instances"][0], {"alias": "one", "root": str(base / "a")})
            self.assertEqual(data["instances"][1]["adb"], str(base / "adb"))
            self.assertEqual(data["instances"][1]["device"], "emulator-2")
            self.assertEqual(json.loads(source.read_text("utf-8-sig")), spec)
            (base / "missing").touch()
            self.assertEqual(local_manifest(source, output), source)

    def test_reject_duplicate_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "config.json"
            source.write_text('{"instances": [], "instances": []}', encoding="utf-8")
            with self.assertRaises(ValueError):
                local_manifest(source, Path(directory))
