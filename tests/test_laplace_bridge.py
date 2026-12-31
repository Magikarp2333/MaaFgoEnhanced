"""Local bridge lifecycle, isolation and protocol checks. No SDK or network."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent.battle_editor.farm import bridge, bridge_data, laplace
from tools import build_laplace_bridge as builder


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="Enhanced 回放 "))).resolve()
        self.public = laplace.PublicData(self.root, offline=True)
        self.base = self.public.installation
        kit = self.root / "tools" / "kit"
        self.enterContext(patch.object(bridge, "KIT", kit))
        files = {name: bridge.checksum(write(kit / name, name.encode()))
                 for name in (bridge.RUNNER, "icudtl.dat", bridge.COMPILER, bridge.SNAPSHOT, "packages.zip",
                              "sdk/platform_strong.dill", "sdk/vm_outline_strong.dill")}
        metadata = dict(files=files, packages=bridge.checksum(bridge.ADAPTER / "pubspec.lock"))
        write(kit / "manifest.json", json.dumps(metadata).encode())
        self.target = bridge.destination(self.base)
        self.archive = write(self.root / "source.zip", b"not the pinned archive")
        self.enterContext(patch.object(bridge_data, "verify", return_value={"test": 1}))

    def fake_compile(self):
        self.enterContext(patch.object(builder, "prepare_source"))
        self.enterContext(patch.object(bridge_data, "install"))
        self.enterContext(patch.object(builder, "compile_kernel",
                                       side_effect=lambda work, output, checkpoint: write(output, b"kernel")))

    def activate(self):
        self.fake_compile()
        with patch.object(bridge, "replay", return_value={"success": True}) as probe:
            self.assertEqual(builder.build(self.archive, self.base), self.target)
            self.assertEqual(builder.build(self.archive, self.base), self.target)
            probe.assert_called_once()
            self.assertEqual(probe.call_args.args[2], {"protocol": 4, "mode": "probe"})

    def test_reject_archive_before_download_or_execution(self):
        with patch.object(bridge_data, "install") as download, patch.object(builder, "compile_kernel") as compiler:
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                builder.build(self.archive, self.base)
            download.assert_not_called()
            compiler.assert_not_called()
            self.assertEqual(list(self.target.parent.iterdir()), [])

    def test_failed_probe_leaves_no_active_build(self):
        self.fake_compile()
        with patch.object(bridge, "replay", return_value={"success": False}):
            with self.assertRaisesRegex(ValueError, "自检失败"):
                builder.build(self.archive, self.base)
        self.assertIsNone(bridge.available(self.base))
        self.assertEqual(list(self.target.parent.iterdir()), [])
        self.assertTrue(self.archive.exists())

    def test_old_installation_remains_usable_until_the_new_source_passes_probe(self):
        previous = bridge.destination(self.base, previous=True)
        kernel = write(previous / bridge.KERNEL, b"previous kernel")
        metadata = dict(bridge.identity(previous=True), kernel=bridge.checksum(kernel))
        write(previous / "manifest.json", json.dumps(metadata).encode())
        self.assertEqual(bridge.available(self.base), previous)
        bridge.verify(previous)
        self.fake_compile()
        new = bridge.destination(self.base, bridge.STABLE_REVISION)

        def probe(*args):
            self.assertEqual(bridge.available(self.base), previous)
            self.assertFalse(new.exists())
            return {"success": passed}

        with patch.object(bridge, "replay", side_effect=probe):
            passed = False
            with self.assertRaisesRegex(ValueError, "自检失败"):
                builder.build(self.archive, self.base, revision=bridge.STABLE_REVISION)
            self.assertEqual(bridge.available(self.base), previous)
            passed = True
            self.assertEqual(builder.build(self.archive, self.base, revision=bridge.STABLE_REVISION), new)
        self.assertEqual(bridge.available(self.base), new)
        bridge.verify(previous)
        bridge.verify(new)
        self.assertEqual(kernel.read_bytes(), b"previous kernel")
        # Swapping in old metadata must not make an old kernel look like the new release.
        write(new / "manifest.json", json.dumps(dict(metadata, kernel=bridge.checksum(new / bridge.KERNEL))).encode())
        with self.assertRaisesRegex(ValueError, "重新编译"):
            bridge.verify(new)

    def test_uses_local_build_first_and_detects_corruption(self):
        self.activate()
        with (patch.object(laplace, "verify_runtime") as legacy,
              patch.object(bridge, "replay", return_value={"success": True}) as replay):
            engine = laplace.Laplace(self.public)
            self.assertEqual(engine.constants, {"test": 1})
            self.assertTrue(engine._execute({"mode": "manual"}, {})["success"])
            replay.assert_called_once_with(self.target, self.public.home, {"mode": "manual"}, {})
            write(self.target / bridge.KERNEL, b"altered")
            with self.assertRaises(laplace.EditorError):
                laplace.Laplace(self.public)
            legacy.assert_not_called()
        write(bridge.KIT / bridge.RUNNER, b"corrupt")
        with self.assertRaisesRegex(ValueError, "编译组件"):
            bridge.verify(self.target)

    def test_adapter_change_requires_fresh_build(self):
        self.activate()
        adapter = self.root / "adapter"
        write(adapter / "pubspec.lock", (bridge.ADAPTER / "pubspec.lock").read_bytes())
        write(adapter / "main.dart", b"changed")
        with patch.object(bridge, "ADAPTER", adapter):
            self.assertIsNone(bridge.available(self.base))
            self.assertNotEqual(bridge.destination(self.base), self.target)
            with self.assertRaisesRegex(ValueError, "重新编译"):
                bridge.verify(self.target)
        self.assertEqual(bridge.available(self.base), self.target)

    def test_runner_path_is_fixed_and_replies_must_match(self):
        self.activate()
        spoof = write(self.target / bridge.RUNNER, b"untrusted")
        change = {}

        def respond(argv, *, env, cwd, **kwargs):
            self.assertEqual(Path(argv[0]), bridge.KIT / bridge.RUNNER)
            self.assertEqual(cwd, bridge.KIT)
            job = Path(env["MAAFGO_LAPLACE_JOB"])
            doc = json.loads(job.read_bytes())
            self.assertEqual(doc["data"]["runner"], str(spoof))
            result = dict(job_id=doc["job_id"], input_digest=doc["input_digest"],
                          protocol=4, mode="manual", success=True)
            result.update(change)
            write(job.with_name("result.json"), json.dumps(result).encode())
        with patch.object(bridge.subprocess, "run", side_effect=respond):
            args = (self.target, self.public.home, {"mode": "manual"}, {"runner": str(spoof)})
            self.assertTrue(bridge.replay(*args)["success"])
            for change in (dict(mode="probe"), dict(protocol=3), dict(job_id="old"), dict(input_digest="stale")):
                with self.assertRaisesRegex(ValueError, "响应"):
                    bridge.replay(*args)
        self.assertFalse(list(self.public.home.glob("enhanced-replay-*")))
