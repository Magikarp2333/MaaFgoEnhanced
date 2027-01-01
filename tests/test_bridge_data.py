"""Validate today's official Atlas fixtures explicitly, without a game or user cache.

    MAAFGO_TEST_BRIDGE_DATA=1 .venv/bin/python -B -m unittest tests.test_bridge_data

To keep the data for an isolated bridge integration test, pass its staging path
as release. Only install() is needed in the actual application.

    from pathlib import Path
    from agent.battle_editor.farm import bridge_data
    from agent.battle_editor.farm.laplace import PublicData
    release = Path("build/demo-bridge").resolve()
    constants = bridge_data.install(release)
    enemies = bridge_data.install_sample(release)
    public = PublicData(release, offline=True)
    public.release = release
    quest, source = public.quest(93000002, 3, enemies[93000002])
    print(source, quest["name"], public.get("servant", 2300500)["name"])
"""
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent.battle_editor.farm import bridge_data, laplace


def response(data, *, status=200, headers=None):
    stream = io.BytesIO(data)
    stream.status = status
    stream.headers = headers or {}
    return stream


class BridgeDataTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.release = self.root / "桥接器"
        self.path = self.release / "public/constData.json"
        self.raw = b'{"constants":{"MAX":42}}' + b" " * 65536
        self.enterContext(patch.multiple(bridge_data, SIZE=len(self.raw), SHA256=hashlib.sha256(self.raw).hexdigest()))
        self.connect = self.enterContext(patch.object(bridge_data, "_connect", return_value=response(self.raw)))

    def test_install_then_verify_uses_only_the_pinned_file(self):
        numbers = []
        with patch.object(laplace, "urlopen", side_effect=AssertionError("unexpected Atlas request")):
            value = bridge_data.install(self.release, progress=numbers.append)
        self.assertEqual(numbers, [0, 65536, len(self.raw)])
        self.assertEqual(value, {"constants": {"MAX": 42}})
        self.assertEqual(self.path.read_bytes(), self.raw)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        self.assertEqual(bridge_data.verify(self.release), value)
        self.assertEqual(bridge_data.install(self.release), value)
        self.connect.assert_called_once()

    def test_rejects_truncation_oversize_corruption_and_bad_response(self):
        for result in (
            response(self.raw[:-1]), response(self.raw + b" "), response(self.raw.replace(b"42", b"41")),
            response(self.raw, status=206), response(self.raw, headers={"Content-Length": "0"}),
        ):
            with self.subTest(result=result):
                self.connect.return_value = result
                with self.assertRaises(ValueError):
                    bridge_data.install(self.release)
                self.assertFalse(self.path.exists())

    def test_cancel_does_not_publish_partial_result(self):
        numbers = []

        def checkpoint():
            if numbers and numbers[-1]:
                raise InterruptedError

        with self.assertRaises(InterruptedError):
            bridge_data.install(self.release, checkpoint=checkpoint, progress=numbers.append)
        self.assertEqual(numbers, [0, 65536])
        self.assertFalse(self.path.exists())

    def test_invalid_existing_file_is_preserved_without_network(self):
        self.path.parent.mkdir(parents=True)
        changed = self.raw.replace(b"42", b"41")
        self.path.write_bytes(changed)
        for operation in (bridge_data.verify, bridge_data.install):
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                operation(self.release)
        self.assertEqual(self.path.read_bytes(), changed)
        self.connect.assert_not_called()

    def test_rejects_linked_directory(self):
        self.release.mkdir()
        try:
            self.path.parent.symlink_to(self.root, target_is_directory=True)
        except OSError:
            self.skipTest("directory symlinks unavailable")
        for operation in (bridge_data.install, bridge_data.verify):
            with self.assertRaisesRegex(ValueError, "重定向"):
                operation(self.release)
        self.connect.assert_not_called()

    def test_sample_data_auto_selects_only_the_matching_enemy_sample(self):
        def atlas(url, timeout):
            self.assertTrue(url.startswith("https://api.atlasacademy.io/nice/"))
            region, kind, number, *phase = url.split("/nice/")[1].split("/")
            record = dict(id=int(number))
            if kind == "quest":
                enemies = []
                if region == "JP":
                    record["enemyHash"] = {"93000002": "1_0501_b174478", "93000003": "1_0701_8171ad3"}[number]
                    enemies.append(dict(deck="enemy", hp=1007))
                record.update(phase=int(phase[0]), type="free", afterClear="repeatLast",
                              stages=[dict(wave=1, enemies=enemies)])
            return response(json.dumps(record).encode())

        with patch.object(laplace, "urlopen", side_effect=atlas):
            hashes = bridge_data.install_sample(self.release)
        public = laplace.PublicData(self.root, offline=True)
        public.release = self.release
        for identity, enemy_hash in hashes.items():
            self.assertEqual(public.quest(identity, 3), public.quest(identity, 3, enemy_hash))
            with self.assertRaisesRegex(laplace.Rejected, "jpEnemyHash"):
                public.quest(identity, 3, "wrong")
            self.assertEqual(public.quest(identity, 3, enemy_hash)[1], "JP")
        self.assertEqual(public.get("MC", 20)["id"], 20)
        self.assertEqual(public.get("servant", 2300500)["id"], 2300500)
        self.assertFalse((self.root / "config").exists())
        self.connect.assert_not_called()


@unittest.skipUnless(os.environ.get("MAAFGO_TEST_BRIDGE_DATA") == "1", "requires Chaldea and Atlas HTTPS")
class OfficialDataTests(unittest.TestCase):
    def test_isolated_download_and_offline_read(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            public = laplace.PublicData(root, offline=True)
            public.release = root / "demo"
            self.assertEqual(bridge_data.install(public.release), bridge_data.verify(public.release))
            hashes = bridge_data.install_sample(public.release)
            for quest, enemy_hash in hashes.items():
                detail, source = public.quest(quest, 3, enemy_hash)
                self.assertEqual((source, len(detail["stages"])), ("JP", 3))
            for kind, identity in (("servant", 2300500), ("equip", 9400340), ("MC", 20), ("skill", 966458)):
                self.assertEqual(public.get(kind, identity)["id"], identity)
