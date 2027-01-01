"""Exercise pinned macOS identity and cleanup without a real private key."""
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch

from desktop.mac import signing
from desktop.mac import package_console as package
from desktop.release_version import Release


class SigningTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.cert = self.work / "macos.cer"
        self.cert.write_bytes(b"expected fixture")
        self.enterContext(patch.object(signing, "CERTIFICATE", self.cert))

    def test_required_signing_refuses_missing_partial_or_unsafe_credentials(self):
        self.assertIsNone(signing.credentials())
        os.environ["MAAFGO_MAC_REQUIRE_SIGNING"] = "1"
        for encoded, password in (("", ""), ("dGVzdA==", ""), ("", "test"), ("dGVzdA==", "test\nexit")):
            os.environ.update(MACOS_P12_BASE64=encoded, MACOS_P12_PASSWORD=password)
            with self.assertRaises(ValueError):
                signing.credentials()
            self.assertNotIn("MACOS_P12_BASE64", os.environ)
            self.assertNotIn("MACOS_P12_PASSWORD", os.environ)

    def test_local_keychain_is_borrowed_not_deleted(self):
        path = self.work / "temporary.keychain-db"
        path.touch()
        os.environ["MAAFGO_MAC_KEYCHAIN"] = str(path)
        with patch.object(signing.subprocess, "run") as run:
            with signing.identity(signing.credentials()) as chain:
                self.assertEqual(chain, path)
            run.assert_not_called()
        path.unlink()
        with self.assertRaises(ValueError):
            signing.credentials()

    def test_disposable_credentials_are_hidden_and_keychain_deleted_if_signing_fails(self):
        os.environ.update(MACOS_P12_BASE64="dGVzdA==", MACOS_P12_PASSWORD="fixture-password")
        folder = self.work / "disposable"
        folder.mkdir()
        with (patch.object(signing.tempfile, "TemporaryDirectory") as temp,
              patch.object(signing, "_import_copy", return_value=(b"data", "temporary")),
              patch.object(signing, "_fingerprint", return_value="AA11"),
              patch.object(signing.subprocess, "check_output", return_value="1) AA11 untrusted"),
              patch.object(signing.subprocess, "run") as run):
            temp.return_value.__enter__.return_value = str(folder)
            run.return_value.returncode = 0
            with self.assertRaisesRegex(RuntimeError, "fixture failure"):
                with signing.identity(signing.credentials()) as chain:
                    self.assertNotIn("MACOS_P12_BASE64", os.environ)
                    self.assertNotIn("MACOS_P12_PASSWORD", os.environ)
                    self.assertFalse((folder / "identity.p12").exists())
                    raise RuntimeError("fixture failure")
            self.assertTrue(all("fixture-password" not in str(call.args) for call in run.call_args_list))
            run.assert_called_with([signing.SECURITY, "delete-keychain", chain], check=True)

    def test_hosted_search_list_is_restored_when_identity_is_absent(self):
        os.environ["GITHUB_ACTIONS"] = "true"
        previous = "/Users/runner/Library/Keychains/login keychain-db"
        with (patch.object(signing, "_import_copy", return_value=(b"data", "temporary")),
              patch.object(signing, "_fingerprint", return_value="AA11"),
              patch.object(signing.subprocess, "check_output",
                           side_effect=[f'    "{previous}"\n', "0 identities found"]),
              patch.object(signing.subprocess, "run") as run):
            run.return_value.returncode = 0
            with self.assertRaisesRegex(ValueError, "lacks the expected"):
                with signing.identity((b"encrypted", "fixture-password")):
                    self.fail("must reject a missing identity")
            commands = [c.args[0] for c in run.call_args_list]
            self.assertTrue(all("fixture-password" not in cmd for cmd in commands))
            self.assertEqual(commands[-2], [signing.SECURITY, "list-keychains", "-d", "user", "-s", previous])
            self.assertEqual(commands[-1][1], "delete-keychain")

    def test_signed_build_signs_inside_out_before_finalizing_the_image(self):
        release = Release("0.1.22", 22, "c" * 40, "macos", "arm64")
        app = self.work / "image" / package.APP
        (app / package.PAYLOAD).mkdir(parents=True)
        release.write(app / package.PAYLOAD)
        framework = app / "Contents/Frameworks/App.framework"
        framework.mkdir(parents=True)
        chain = self.work / "fixture.keychain-db"
        with (patch.object(package, "release_version", return_value=release),
              patch.object(package, "run") as run, patch.object(signing, "sign") as sign):
            package.seal_image(self.work, chain)
        self.assertEqual([call.args[0] for call in sign.call_args_list],
                         [framework, app, self.work / "output" / release.filename])
        self.assertTrue(all(call.args[1] == chain for call in sign.call_args_list))
        self.assertFalse(any("--sign" in call.args for call in run.call_args_list))

    def test_wrong_leaf_is_rejected_even_when_codesign_succeeds(self):
        def extract(command, **kwargs):
            prefix = next(arg.split("=", 1)[1] for arg in command if str(arg).startswith("--extract-certificates="))
            Path(prefix + "0").write_bytes(b"unrelated signer")
        with (patch.object(signing.subprocess, "run", side_effect=extract),
              self.assertRaisesRegex(ValueError, "Unexpected macOS signing certificate")):
            signing.verify_leaf(self.work / "fixture.app")
