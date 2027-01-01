"""Exercise signing, replay isolation, and verification with one-use test keys."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from console import update_signatures
from desktop import sign_updates


def raw(key):
    return key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


class UpdateSignatureTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.release = sign_updates.metadata("macos", "arm64", "f" * 40, 22)
        self.key = Ed25519PrivateKey.generate()

    def put(self, payload):
        name = self.release.filename
        (self.folder / name).write_bytes(payload)
        (self.folder / (name + ".sha256")).write_text(
            f"{sha256(payload).hexdigest()}  {name}\n", encoding="ascii")

    def test_cloud_installers_exclude_local_mac_builds(self):
        flows = Path(__file__).resolve().parents[1] / ".github/workflows"
        packages = (flows / "packages.yml").read_text(encoding="utf-8")
        self.assertIn("options: [all, windows, android]", packages)
        self.assertNotRegex(packages, r"(?i)macos|desktop/mac/|desktop\.mac\.")
        self.assertFalse((flows / "retry-macos.yml").exists())

    def test_main_environment_credentials_are_resolved_by_caller_jobs(self):
        # Reusable jobs on these runners received empty environment secrets.
        caller = Path(__file__).resolve().parents[1] / ".github/workflows/packages.yml"
        jobs = caller.read_text(encoding="utf-8").split("\njobs:\n", 1)[1]
        for name, environment, prefix in (
            ("windows", "windows-main-signing", "WINDOWS_PFX"),
            ("windows-updates", "update-main-signing", "UPDATE_KEY"),
        ):
            block = re.split(r"^  [a-z-]+:$", jobs.split(f"\n  {name}:\n", 1)[1], maxsplit=1, flags=re.M)[0]
            self.assertIn("github.ref == 'refs/heads/main'", block)
            self.assertIn(environment, block)
            self.assertIn("runs-on:", block)
            for suffix in ("BASE64", "PASSWORD"):
                self.assertIn(f"secrets.{prefix}_{suffix}", block)

    def test_pinned_key_matches_published_public_key(self):
        pem = Path(__file__).parent / "signing/update.pem"
        self.assertEqual(raw(serialization.load_pem_public_key(pem.read_bytes())), update_signatures.PUBLIC_KEY)

    def test_reject_wrong_signer_before_export(self):
        self.put(b"installer")
        with self.assertRaises(ValueError):
            sign_updates.sign(self.folder, self.release, self.key)
        self.assertFalse(list(self.folder.glob("*.sig")))

    def test_content_checksum_and_signature_cannot_be_replaced(self):
        self.put(b"installer")
        with patch.object(update_signatures, "PUBLIC_KEY", raw(self.key.public_key())):
            sign_updates.sign(self.folder, self.release, self.key)
            sign_updates.verify(self.folder, self.release)
            sig = self.folder / (self.release.filename + ".sig")
            self.assertEqual(sig.stat().st_size, 64)
            # Replacing the file AND its adjacent SHA-256 is insufficient.
            self.put(b"substitute")
            with self.assertRaises(ValueError):
                sign_updates.verify(self.folder, self.release)
            self.put(b"installer")
            sig.write_bytes(b"\0" * 64)
            with self.assertRaises(ValueError):
                sign_updates.verify(self.folder, self.release)
            sig.unlink()
            with self.assertRaises(ValueError):
                sign_updates.verify(self.folder, self.release)

    def test_metadata_bound_even_for_identical_content_and_short_sha(self):
        self.put(b"installer")
        args = sign_updates.read_installer(self.folder, self.release)
        meta, name, size, digest = args
        signature = self.key.sign(update_signatures.message(*args))
        with patch.object(update_signatures, "PUBLIC_KEY", raw(self.key.public_key())):
            update_signatures.verify(*args, signature)
            for field, value in (("platform", "windows"), ("arch", "x64"), ("build", 23),
                                 ("version", "0.1.23"), ("commit", "f" * 8 + "0" * 32)):
                with self.subTest(field=field), self.assertRaises(ValueError):
                    update_signatures.verify({**meta, field: value}, name, size, digest, signature)
            for changed in ((name + ".exe", size, digest), (name, size + 1, digest)):
                with self.assertRaises(ValueError):
                    update_signatures.verify(meta, *changed, signature)

    def test_architectures_have_separate_signatures(self):
        with patch.object(update_signatures, "PUBLIC_KEY", raw(self.key.public_key())):
            for platform, arch in (("macos", "arm64"), ("windows", "arm64"), ("windows", "x64")):
                self.release = replace(self.release, platform=platform, arch=arch)
                self.put(b"same bytes")
                sign_updates.sign(self.folder, self.release, self.key)
                sign_updates.verify(self.folder, self.release)
            self.assertEqual(len({p.read_bytes() for p in self.folder.glob("*.sig")}), 3)
