"""Exercise the public release protocol offline, including cache and network failures."""
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib import error, request

from console import update_feed as feed


MAC = {"platform": "macos", "arch": "arm64", "version": "0.1.8", "build": 8, "commit": "a" * 40}
PACKAGE = b"sample installer"
SIGNATURE = bytes(range(64))
SHA = "1234abcd" * 5


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sample(build=9, *, suffix="macOS-arm64.dmg", preview=False, tag=None):
    name = f"MaaFgoEnhanced-0.1.{build}-{SHA[:8]}-{suffix}"
    tag = tag or f"desktop-{build}"

    def asset(filename, data):
        return {"name": filename, "digest": "sha256:" + digest(data), "size": len(data),
                "browser_download_url": feed._ASSETS + tag + "/" + filename, "state": "uploaded"}

    check = f"{digest(PACKAGE)}  {name}\n".encode()
    return {"tag_name": tag, "target_commitish": SHA, "draft": False, "prerelease": preview,
            "body": "新功能 [说明](https://example.org)",
            "assets": [asset(name, PACKAGE), asset(name + ".sha256", check), asset(name + ".sig", SIGNATURE)]}


class Response(io.BytesIO):
    status = 200

    def __init__(self, obj):
        data = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}


class FeedTests(unittest.TestCase):
    def setUp(self):
        self.http = self.enterContext(patch.object(feed, "_connect"))
        self.verifier = self.enterContext(patch.object(feed, "_signatures")).return_value
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def get(self, releases, channel="stable", current=MAC):
        self.http.side_effect = [Response(releases)]
        return feed.latest(current, channel)

    def test_platform_channel_numeric_order_and_pagination(self):
        first = [sample(9), sample(13, preview=True)]
        second = [sample(11)]
        with patch.object(feed, "_PAGE_SIZE", 2):
            first_page = Response(first)
            first_page.headers["Link"] = '<http://example.org/>; rel="next"'
            self.http.side_effect = [first_page, Response(second)]
            release = feed.latest(MAC, "stable")
        self.assertEqual([c.args[0] for c in self.http.call_args_list],
                         [feed._API + f"/releases?per_page=2&page={page}" for page in (1, 2)])
        self.assertEqual(release["meta"], {**MAC, "version": "0.1.11", "build": 11, "commit": SHA})
        self.assertEqual(release["notes"], "新功能 说明")
        self.assertEqual(self.get(first + second, "preview")["meta"]["build"], 13)
        self.assertIsNone(self.get([sample(8), sample(7), sample(20, preview=True), dict(sample(32), draft=True)]))
        for arch in ("arm64", "x64"):
            windows = sample(10, suffix=f"Windows-{arch}-Setup.exe")
            self.assertIsNone(self.get([windows]))
            current = {**MAC, "platform": "windows", "arch": arch}
            selected = self.get([sample(16), windows], current=current)
            self.assertEqual(selected["filename"], windows["assets"][0]["name"])
            self.assertEqual(selected["meta"]["arch"], arch)

    def test_invalid_source_is_rejected_without_network(self):
        for value in [dict(MAC, build=1), dict(MAC, version="0.1.008"), dict(MAC, arch="x64"), {}]:
            with self.assertRaises(feed.UpdateError):
                feed.latest(value, "stable")
        with self.assertRaises(feed.UpdateError):
            feed.latest(MAC, "other")
        self.http.assert_not_called()

    def test_assets_must_be_complete_unique_and_from_this_repository(self):
        for index in (0, 1, 2):
            for change in [{"state": "new"}, {"digest": None}, {"size": 0},
                           {"browser_download_url": "https://github.com/other/project/releases/download/fake"},
                           {"name": "MaaFgoEnhanced-macOS-arm64.dmg"}]:
                row = sample()
                row["assets"][index].update(change)
                self.assertIsNone(self.get([row]))
        row = sample()
        row["assets"].append(row["assets"][0])
        self.assertIsNone(self.get([row, dict(sample(), target_commitish="b" * 40), sample(tag="../../other")]))

    def test_no_unsigned_update_or_wrong_sized_signature(self):
        for size in (None, 63, 65):
            row = sample()
            if size is None:
                row["assets"].pop()
            else:
                row["assets"][2]["size"] = size
            with self.subTest(size=size):
                self.assertIsNone(self.get([row]))
        release = self.get([sample()])
        self.assertEqual(release.pop("signatureSha256"), digest(SIGNATURE))
        self.http.reset_mock()
        with self.assertRaisesRegex(feed.UpdateError, "签名信息"):
            feed.download(release, self.root, None)
        self.http.assert_not_called()

    def test_branch_release_uses_annotated_tag_not_moving_branch(self):
        release = dict(sample(), target_commitish="main")
        self.http.side_effect = [Response([release]), Response({"object": {"type": "tag", "sha": "c" * 40}}),
                                 Response({"object": {"type": "commit", "sha": SHA}})]
        self.assertEqual(feed.latest(MAC, "stable")["meta"]["commit"], SHA)
        self.assertEqual(self.http.call_args_list[1].args[0], feed._API + "/git/ref/tags/desktop-9")
        self.assertEqual(self.http.call_args_list[2].args[0], feed._API + "/git/tags/" + "c" * 40)

    def test_reject_untrusted_redirects_including_second_hop(self):
        source = request.Request(sample()["assets"][0]["browser_download_url"])
        dest = "https://release-assets.githubusercontent.com/path?sig=private"
        redirect = feed._Redirect().redirect_request
        self.assertEqual(redirect(source, None, 302, "", {}, dest).full_url, dest)
        for target in [dest.replace("https:", "http:"), "https://external.invalid/",
                       "https://release-assets.githubusercontent.com.attacker.invalid/file",
                       "https://user@release-assets.githubusercontent.com/", "https://objects.githubusercontent.com:443/"]:
            with self.assertRaises(feed.UpdateError):
                redirect(source, None, 302, "", {}, target)
        for unsafe in [dest, feed._API + "/releases"]:
            with self.assertRaises(feed.UpdateError):
                redirect(request.Request(unsafe), None, 302, "", {}, dest)

    def test_public_errors_redact_urls_and_do_not_claim_up_to_date(self):
        for failure in [TimeoutError("secret"), error.URLError("secret"),
                        error.HTTPError("secret", 403, "limit", {}, None), Response(b"not JSON")]:
            self.http.side_effect = [failure]
            with self.assertRaises(feed.UpdateError) as caught:
                feed.latest(MAC, "stable")
            self.assertNotIn("secret", str(caught.exception))

    def test_both_hashes_and_filename_checked_before_progress(self):
        release = self.get([sample()])
        checksum = f"{digest(PACKAGE)}  {release['filename']}\n".encode()
        wrong = checksum.replace(b".dmg", b".exe")
        for expected in (release, dict(release, checksumSha256=digest(wrong))):
            self.http.side_effect = [Response(wrong)]
            with self.assertRaises(feed.UpdateError):
                feed.download(expected, self.root, lambda *_: self.fail("invalid sidecar"))
        for key, value in (("filename", "../escape"), ("tag", "branch?redirect")):
            with self.assertRaises(feed.UpdateError):
                feed.download({**release, key: value}, self.root, None)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_verified_download_progress_partial_cleanup_and_no_overwrite(self):
        release = self.get([sample()])
        checksum = f"{digest(PACKAGE)}  {release['filename']}\n".encode()
        for blob in (PACKAGE[1:], PACKAGE + b"x", PACKAGE.upper()):
            self.http.side_effect = [Response(checksum), Response(SIGNATURE), Response(blob)]
            with self.assertRaises(feed.UpdateError):
                feed.download(release, self.root, lambda *_: None)
            self.assertEqual(list(self.root.iterdir()), [])
        calls = []
        self.verifier.reset_mock()
        self.http.side_effect = [Response(checksum), Response(SIGNATURE), Response(PACKAGE)]
        target = feed.download(release, self.root, lambda n, size: calls.append((n, size)))
        self.verifier.verify.assert_called_once_with(release["meta"], release["filename"], len(PACKAGE),
                                                    digest(PACKAGE), SIGNATURE)
        url = feed._ASSETS + release["tag"] + "/" + release["filename"]
        self.assertEqual([c.args[0] for c in self.http.call_args_list[-3:]],
                         [url + ".sha256", url + ".sig", url])
        self.assertEqual(calls, [(0, len(PACKAGE)), (len(PACKAGE), len(PACKAGE))])
        self.assertEqual(target, self.root / release["filename"])
        self.assertEqual(target.read_bytes(), PACKAGE)
        self.http.side_effect = [Response(checksum), Response(SIGNATURE)]
        with self.assertRaises(FileExistsError):
            feed.download(release, self.root, lambda *_: None)
        self.assertEqual(target.read_bytes(), PACKAGE)

    def test_reject_signature_download_errors_before_fetching_the_package(self):
        release = self.get([sample()])
        checksum = f"{digest(PACKAGE)}  {release['filename']}\n".encode()
        for signature in (SIGNATURE[:-1], SIGNATURE + b"x", SIGNATURE[::-1], error.URLError("private")):
            with self.subTest(signature=signature):
                reply = Response(signature) if isinstance(signature, bytes) else signature
                self.http.side_effect = [Response(checksum), reply]
                with self.assertRaises(feed.UpdateError) as exc:
                    feed.download(release, self.root, lambda *_: self.fail("invalid signature"))
                self.assertNotIn("private", str(exc.exception))
        self.verifier.verify.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_valid_github_hashes_cannot_replace_the_publisher_signature(self):
        release = self.get([sample(suffix="Windows-arm64-Setup.exe")],
                           current={**MAC, "platform": "windows"})
        checksum = f"{digest(PACKAGE)}  {release['filename']}\n".encode()
        self.http.side_effect = [Response(checksum), Response(SIGNATURE)]
        self.verifier.verify.side_effect = ValueError("private")
        with self.assertRaisesRegex(feed.UpdateError, "签名验证失败") as exc:
            feed.download(release, self.root, lambda *_: self.fail("unverified publisher"))
        self.assertNotIn("private", str(exc.exception))
        self.verifier.verify.assert_called_once_with(release["meta"], release["filename"], len(PACKAGE),
                                                    digest(PACKAGE), SIGNATURE)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_missing_verification_dependency_cannot_disable_signing(self):
        release = self.get([sample()])
        checksum = f"{digest(PACKAGE)}  {release['filename']}\n".encode()
        self.http.side_effect = [Response(checksum), Response(SIGNATURE)]
        self.verifier.verify.side_effect = ImportError("private")
        with self.assertRaisesRegex(feed.UpdateError, "验签组件") as exc:
            feed.download(release, self.root, lambda *_: self.fail("no signature verifier"))
        self.assertNotIn("private", str(exc.exception))
        self.assertEqual(list(self.root.iterdir()), [])
