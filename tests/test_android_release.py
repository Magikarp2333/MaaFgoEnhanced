"""Release 发布边界：签名身份、调试标志、ABI 和版本不得混淆。"""
import importlib.util
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_android_release", ROOT / "tools/check_android_release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


class ReleaseVerificationTests(unittest.TestCase):
    def setUp(self):
        self.digest = release.certificate_digest(release.CERTIFICATE)
        self.signers = f"Verifies\nNumber of signers: 1\nV2 Signer: certificate SHA-256 digest: {self.digest}\n"
        self.badging = ("package: name='com.aliothmoon.maafw.maafgo' versionCode='1200' "
                        "versionName='2.0.11-beta.2' platformBuildVersionName='16'\n"
                        "native-code: 'arm64-v8a'\n")

    def validate(self, signers=None, badging=None, tag="v2.0.11-beta.2"):
        return release.validate_metadata(self.signers if signers is None else signers,
                                         self.badging if badging is None else badging,
                                         self.digest, "arm64-v8a", tag)

    def test_signed_release_accepts_beta_and_stable_versions(self):
        self.assertFalse(self.validate()["debuggable"])
        stable = self.badging.replace("2.0.11-beta.2", "2.0.11")
        self.assertEqual(self.validate(badging=stable, tag="v2.0.11")["version_name"], "2.0.11")

    def test_certificate_digest_accepts_uppercase_colon_form(self):
        formatted = ":".join(self.digest[i:i + 2] for i in range(0, len(self.digest), 2)).upper()
        self.assertEqual(self.validate(signers=self.signers.replace(self.digest, formatted))["certificate_sha256"],
                         self.digest)

    def test_old_and_multi_scheme_signer_formats_are_supported(self):
        legacy = self.signers.replace("V2 Signer:", "Signer #1")
        self.assertEqual(self.validate(signers=legacy)["certificate_sha256"], self.digest)
        multiple_schemes = self.signers + f"V3 Signer: certificate SHA-256 digest: {self.digest}\n"
        self.assertEqual(self.validate(signers=multiple_schemes)["certificate_sha256"], self.digest)

    def test_unrelated_signer_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "正式证书"):
            self.validate(signers=self.signers.replace(self.digest, "0" * 64))

    def test_missing_and_additional_signers_are_rejected(self):
        multiple = self.signers.replace("Number of signers: 1", "Number of signers: 2")
        multiple += f"Signer #2 certificate SHA-256 digest: {self.digest}\n"
        for signers in ("Verifies\n", multiple, self.signers.replace("Number of signers: 1\n", "")):
            with self.subTest(signers=signers), self.assertRaisesRegex(ValueError, "正式证书"):
                self.validate(signers=signers)

    def test_debuggable_apk_is_rejected_even_with_the_right_certificate(self):
        with self.assertRaisesRegex(ValueError, "debuggable"):
            self.validate(badging=self.badging + "application-debuggable\n")

    def test_wrong_and_multiple_abis_are_rejected(self):
        for native in ("'x86_64'", "'arm64-v8a' 'x86_64'", ""):
            with self.subTest(native=native), self.assertRaisesRegex(ValueError, "原生架构"):
                self.validate(badging=self.badging.replace("'arm64-v8a'", native))

    def test_tag_version_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "不一致"):
            self.validate(tag="v2.0.11")

    def test_changed_application_id_cannot_update_an_existing_install(self):
        other = self.badging.replace("com.aliothmoon.maafw.maafgo", "com.aliothmoon.maafw.maafgo.debug")
        with self.assertRaisesRegex(ValueError, "包名"):
            self.validate(badging=other, tag=None)

    def test_wrong_version_code_rejects_a_validly_signed_build_before_writing_report(self):
        with TemporaryDirectory() as temp:
            report = Path(temp) / "report.json"
            argv = ["verify", "signed.apk", "--abi", "arm64-v8a", "--version-code", "2186", "--report", str(report)]
            with patch("sys.argv", argv), patch.object(release, "verify", return_value={"version_code": 1}), \
                    patch("sys.stderr"), self.assertRaises(SystemExit) as exc:
                release.main()
            self.assertEqual(exc.exception.code, 2)
            self.assertFalse(report.exists())

    def test_main_has_a_distinct_pinned_certificate(self):
        digest = release.certificate_digest(ROOT / "Android/signing/enhanced-certificate.pem")
        self.assertNotEqual(self.digest, digest)
        self.assertEqual(digest, "6945a64f74c0b5467dbb3982fc999d85b8bbf3311b8abf211b60ae304e1d3424")
        with self.assertRaisesRegex(ValueError, "正式证书"):
            release.validate_metadata(self.signers, self.badging, digest, "arm64-v8a")

    def test_missing_manifest_metadata_is_rejected(self):
        for badging in ("", "native-code: 'arm64-v8a'\n", self.badging.replace("versionCode='1200'", "versionCode='0'")):
            with self.subTest(badging=badging), self.assertRaises(ValueError):
                self.validate(badging=badging)

    def test_windows_verification_passes_the_apk_path_directly_to_java(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp).resolve()
            build_tools = folder / "build tools"
            jar = build_tools / "lib/apksigner.jar"
            jar.parent.mkdir(parents=True)
            jar.touch()
            java = folder / "test JDK/bin/java.exe"
            java.parent.mkdir(parents=True)
            java.touch()
            apk = folder / "MaaFGO 100% & tests.apk"
            apk.write_bytes(b"test apk")
            windows = SimpleNamespace(name="nt", environ={"JAVA_HOME": str(java.parent.parent)})
            outputs = [SimpleNamespace(stdout=self.signers), SimpleNamespace(stdout=self.badging)]
            with patch.object(release, "os", windows), patch.object(release.subprocess, "run", side_effect=outputs) as run:
                report = release.verify(apk, "arm64-v8a", build_tools)

        signers, badging = run.call_args_list
        self.assertEqual(signers.args[0], [str(java), "-Xmx1024M", "-Xss1m", "-jar", str(jar),
                                           "verify", "--verbose", "--print-certs", str(apk)])
        self.assertEqual(signers.kwargs["executable"], str(java))
        self.assertFalse(signers.kwargs["shell"])
        self.assertEqual(badging.args[0], [str(build_tools / "aapt.exe"), "dump", "badging", str(apk)])
        self.assertEqual(report["apk"], apk.name)


class AndroidWorkflowTriggerTests(unittest.TestCase):
    @staticmethod
    def trigger_block(path):
        workflow = path.read_text(encoding="utf-8")
        # 仅提取已有工作流的顶层 on 区块，不解析脚本或 GitHub 表达式。
        match = re.search(r"^on:\n(?P<triggers>(?:[ \t].*\n|\n)*)", workflow, re.MULTILINE)
        if match is None:
            raise AssertionError(f"Missing workflow trigger block: {path}")
        return match.group("triggers")

    def test_apk_retains_pr_manual_and_reusable_triggers_without_branch_push(self):
        block = self.trigger_block(ROOT / ".github/workflows/android.yml")
        events = set(re.findall(r"^  ([a-z_]+):", block, re.MULTILINE))
        self.assertEqual(events, {"pull_request", "workflow_dispatch", "workflow_call"})

    def test_branch_builder_does_not_require_tag_release_secrets(self):
        path = ROOT / ".github/workflows/android.yml"
        call = self.trigger_block(path).split("  workflow_dispatch:", 1)[0]
        self.assertRegex(call, r"arm64_only:\n(?: +description: .*\n)? +type: boolean\n +default: false")
        self.assertNotIn("required: true", call.split("    secrets:", 1)[1])
        workflow = path.read_text(encoding="utf-8")
        self.assertIn("!inputs.arm64_only || github.ref_type == 'branch'", workflow)
        self.assertIn("""fromJSON(inputs.arm64_only && '["arm64-v8a"]' || '["arm64-v8a","x86_64"]')""", workflow)
        self.assertIn("startsWith(github.ref, 'refs/tags/v') || inputs.release", workflow)
        self.assertIn("path: Android/out/MaaFGO-android-${{ matrix.abi }}-${{ env.APK_BUILD_TYPE }}.apk", workflow)

    def test_main_signing_only_runs_after_the_credential_free_build(self):
        caller = (ROOT / ".github/workflows/packages.yml").read_text(encoding="utf-8")
        self.assertIn("sign_main: ${{ github.repository == 'Magikarp2333/MaaFgoEnhanced' && github.ref == 'refs/heads/main' }}", caller)
        self.assertNotIn("secrets:", caller)
        build = (ROOT / ".github/workflows/android.yml").read_text(encoding="utf-8")
        signer = caller.split("\n  sign-main:\n", 1)[1]
        self.assertIn("inputs.sign_main && 'unsigned'", build)
        self.assertIn("--unsigned-release", build)
        self.assertNotIn("android-main-signing", build)
        self.assertIn("needs: android", signer)
        self.assertIn("github.ref == 'refs/heads/main'", signer)
        self.assertIn("environment: android-main-signing", signer)
        for output in ("signing_input", "apk_sha256", "version_code"):
            self.assertIn(f"jobs.apk.outputs.{output}", build)
            self.assertIn(f"needs.android.outputs.{output}", signer)
        for secret in ("ANDROID_KEYSTORE_BASE64", "ANDROID_KEYSTORE_PASSWORD"):
            self.assertIn(f"secrets.{secret}", signer)
        self.assertIn("--certificate Android/signing/enhanced-certificate.pem", signer)
        self.assertIn("--version-code", signer)
        self.assertNotIn("gradle", signer.lower())
        self.assertLess(signer.index("check_android_release.py \"$APK\""), signer.index("actions/upload-artifact@"))

    def test_unified_release_still_builds_android_only_for_v_tags(self):
        workflow = (ROOT / ".github/workflows/install.yml").read_text(encoding="utf-8")
        block = self.trigger_block(ROOT / ".github/workflows/install.yml")
        self.assertRegex(block, r'push:\n    tags:\n      - "v\*"')
        self.assertNotIn("    branches:", block.split("  pull_request:", 1)[0])
        job = workflow.split("  build-android:\n", 1)[1].split("\n  changelog:", 1)[0]
        self.assertIn("if: startsWith(github.ref, 'refs/tags/v')", job)
        self.assertIn("uses: ./.github/workflows/android.yml", job)
        self.assertIn("release: true", job)


if __name__ == "__main__":
    unittest.main()
