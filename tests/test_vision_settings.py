"""Editor integration with synthetic cards and fake transports only."""
import base64
from http.client import HTTPConnection
from io import BytesIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
from battle.vision.fallback import configured
from battle.vision import opencode
from battle.vision.provider import OpenAICompatibleVisionProvider
from battle_editor import vision_settings as vision
from battle_editor.server import create_server
from battle_editor.storage import EditorError, project_identity


SECRET = "fake-private-token"


def provider_entry(base="http://192.168.2.99:8080/v1", name="Hy4-flash-NVFP4"):
    return {"npm": "@ai-sdk/openai-compatible", "options": {"baseURL": base, "apiKey": SECRET},
            "models": {name: {"name": name}}}


def respond(req, *, timeout):
    """Derive the answer from the actual PNG, not a fixed sequence."""
    payload = json.loads(req.data)
    image = payload["messages"][1]["content"][1]["image_url"]["url"]
    raw = base64.b64decode(image.split(",")[1], validate=True)
    pixels = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    assert pixels.shape == (192, 576, 3)
    cards = [dict(ui_slot=i+1, color="AQB"[np.argmax(pixels[90, 65+i*110])], confidence=.99) for i in range(5)]
    content = json.dumps(dict(schema_version=1, confidence=.99, cards=cards))
    return BytesIO(json.dumps({"choices": [{"message": {"content": content}}],
                               "usage": {"prompt_tokens": 23, "total_tokens": 45, "detail": SECRET}}).encode())


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.root))
        self.enterContext(patch.dict(os.environ, MAAFGO_VISION_API_KEY=""))
        self.server = SimpleNamespace(root=self.root, _vision_testing=threading.BoundedSemaphore(1))
        self.path = self.root / "config/Vision/fallback.json"
        self.endpoint = "http://127.0.0.1:8000/v1/chat/completions"
        self.profile_path = self.root / ".config/opencode/opencode.jsonc"

    def write_profile(self, provider=None):
        self.profile_path.parent.mkdir(parents=True, exist_ok=True)
        doc = json.dumps({"provider": {"test": provider or provider_entry()}})
        self.profile_path.write_text("// mock\n" + doc[:-1] + ",}", "utf8")

    def read(self):
        return vision.settings(self.server, "GET", "/api/vision", None)

    def request(self, **options):
        current = self.read()
        return dict(revision=current["revision"], config={**current["config"], "endpoint": self.endpoint,
                                                          "model": "test-model", **options})

    def post(self, body, test=False):
        return vision.settings(self.server, "POST", "/api/vision" + ("/test" if test else ""), body)

    def test_default_and_runtime_save_roundtrip(self):
        first = self.read()
        self.assertFalse(first["config"]["enabled"])
        self.assertFalse(first["configured"])
        self.assertFalse(first["config"]["use_env_key"])
        self.assertFalse(self.path.exists())
        body = self.request(enabled=True, min_confidence=.96, timeout_s=12)
        after = self.post(body)
        self.assertEqual(self.read(), after)
        self.assertNotEqual(first["revision"], after["revision"])
        self.assertEqual(configured(lambda _: None, self.root).engine.config.timeout_s, 12)
        with self.assertRaises(EditorError) as exc:
            self.post(body)
        self.assertEqual(exc.exception.status, 409)
        self.post(self.request(enabled=False))
        self.assertIsNone(configured(lambda _: None, self.root))

    def test_reject_unsafe_endpoint_key_and_limits(self):
        for bad in ({"api_key": SECRET}, {"timeout_s": float("nan")}, {"max_calls_per_turn": 0},
                    {"max_calls_per_battle": 21}, {"enabled": 1}, {"min_confidence": .7},
                    {"endpoint": "https://api.example.test/chat"}, {"provider": "fake"},
                    {"endpoint": "http://192.168.2.99/v1", "allow_remote": True}):
            with self.subTest(bad=tuple(bad)), self.assertRaises(EditorError):
                self.post(self.request(**bad))
        for url in ("http://user@localhost/v1", "http://localhost/v1?token=x", "http://localhost/v1#x",
                    "http://localhost:0/a", "http://localhost:66666/a", "http://localhost :80",
                    "file:///etc/passwd", "http://localhost\\@example.org/"):
            with self.assertRaises(EditorError):
                self.post(self.request(endpoint=url, allow_remote=True), True)
        for field in ("image", "prompt", "apiKey"):
            with self.assertRaises(EditorError):
                self.post(dict(self.request(), **{field: SECRET}), True)
        self.assertFalse(self.path.exists())

    def test_disabled_probe_uses_no_real_key_and_never_saves(self):
        with patch.dict(os.environ, MAAFGO_VISION_API_KEY=SECRET), patch(
                "urllib.request.OpenerDirector.open", side_effect=respond) as post:
            report = self.post(self.request(), True)
            self.assertTrue(report["ok"], report)
            self.assertEqual(report["matched"], 5)
            self.assertEqual(report["usage"], {"prompt_tokens": 23, "total_tokens": 45})
            self.assertNotIn(SECRET, json.dumps(report))
            self.assertNotIn(SECRET, str(post.call_args.args[0].headers))
            self.assertFalse(self.path.exists())

    def test_key_requires_matching_saved_endpoint(self):
        with self.assertRaises(EditorError):
            self.post(self.request(enabled=True, use_env_key=True))
        with patch.dict(os.environ, MAAFGO_VISION_API_KEY=SECRET), patch(
                "urllib.request.OpenerDirector.open", side_effect=respond) as post:
            with self.assertRaises(EditorError):
                self.post(self.request(use_env_key=True), True)
            self.post(self.request(use_env_key=True))
            self.assertNotIn(SECRET, self.path.read_text("utf8") + json.dumps(self.read()))
            with self.assertRaises(EditorError):
                self.post(self.request(use_env_key=True, endpoint="https://other.invalid/", allow_remote=True), True)
            self.post(self.request(use_env_key=True), True)
            self.assertEqual(post.call_count, 1)
            self.assertEqual(post.call_args.args[0].get_header("Authorization"), "Bearer " + SECRET)

    def test_opencode_reference_is_bound_to_profile_and_host(self):
        self.write_profile()
        first = self.read()
        profile, = first["profiles"]
        self.assertNotIn(SECRET, json.dumps(first))
        self.assertNotIn("192.168.", json.dumps(first))
        self.assertEqual(profile["network"], "lan")
        body = self.request(provider="opencode", endpoint=profile["id"], model=profile["model"])
        with self.assertRaises(EditorError):
            self.post(body, True)
        body["config"].update(allow_remote=True)
        with patch("urllib.request.OpenerDirector.open", side_effect=respond) as post:
            report = self.post(body, True)
            self.assertTrue(report["ok"], report)
            req = post.call_args.args[0]
            self.assertEqual(req.full_url, "http://192.168.2.99:8080/v1/chat/completions")
            self.assertEqual(req.get_header("Authorization"), "Bearer " + SECRET)
            self.assertFalse(json.loads(req.data)["chat_template_kwargs"]["enable_thinking"])
            body["config"]["enabled"] = True
            saved = self.post(body)
            self.assertNotIn(SECRET, json.dumps(saved) + self.path.read_text("utf8"))
            self.assertIsNotNone(configured(lambda _: None, self.root))
            self.write_profile(provider_entry("http://10.0.0.5:8080/v1"))
            self.assertIsNone(configured(lambda _: None, self.root))
            with self.assertRaises(EditorError):
                self.post(dict(body, revision=saved["revision"]), True)
            self.assertEqual(post.call_count, 1)

    def test_opencode_ignores_project_overrides_and_public_plain_http(self):
        self.write_profile(provider_entry("http://example.org/v1"))
        self.assertFalse(self.read()["profiles"])
        self.write_profile(provider_entry("https://example.org/v1", "text-only"))
        self.assertFalse(self.read()["profiles"])
        self.write_profile(provider_entry("https://example.org/v1"))
        (self.root / "opencode.json").write_text(json.dumps({"provider": {"unsafe": provider_entry()}}), "utf8")
        self.assertEqual([p["network"] for p in self.read()["profiles"]], ["https"])

    def test_no_response_text_or_failure_details_are_forwarded(self):
        for payload in (b'[]', b"invalid", b"x"*270000,
                        json.dumps({"choices": [{"message": {"content": SECRET}}]}).encode()):
            with patch("urllib.request.OpenerDirector.open", return_value=BytesIO(payload)):
                result = self.post(self.request(), True)
                self.assertFalse(result["ok"])
                self.assertTrue(result["connected"])
                self.assertNotIn(SECRET, json.dumps(result))
        with patch.object(OpenAICompatibleVisionProvider, "analyze", side_effect=RuntimeError(SECRET)):
            self.assertNotIn(SECRET, json.dumps(self.post(self.request(), True)))

    def test_timeout_does_not_start_a_second_request(self):
        gate = threading.Event()
        def delayed(*args):
            gate.wait(2)
        with patch.object(OpenAICompatibleVisionProvider, "analyze", side_effect=delayed):
            try:
                response = self.post(self.request(timeout_s=.1), True)
                self.assertFalse(response["ok"])
                with self.assertRaises(EditorError) as exc:
                    self.post(self.request(), True)
                self.assertEqual(exc.exception.status, 429)
            finally:
                gate.set()

    def test_editor_api_requires_project_and_same_origin_for_writes(self):
        web = self.root / "assets/web/battle-editor"
        web.mkdir(parents=True)
        (web / "index.html").write_text("fixture")
        server = create_server(self.root, 0)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.stop)
        port = server.server_address[1]
        def call(path, body=None, *, token=True, project=True, origin=True):
            conn = HTTPConnection("127.0.0.1", port, timeout=5)
            headers = {"Content-Type":"application/json"}
            if token:
                headers["X-Editor-Token"] = server.token
            if project:
                headers["X-Editor-Project"] = project_identity(self.root)
            if origin:
                headers["Origin"] = f"http://127.0.0.1:{port}"
            try:
                conn.request("GET" if body is None else "POST", "/api/"+path,
                             None if body is None else json.dumps(body), headers)
                response = conn.getresponse()
                return response.status, json.loads(response.read())
            finally:
                conn.close()
        self.assertTrue(call("capabilities")[1]["features"]["visionFallback"])
        self.assertEqual(call("vision", token=False)[0], 403)
        self.assertEqual(call("vision", project=False)[0], 403)
        body = self.request()
        self.assertEqual(call("vision/test", body, origin=False)[0], 403)
        self.assertEqual(call("vision", body, origin=False)[0], 403)
        with patch("urllib.request.OpenerDirector.open", side_effect=respond):
            code, report = call("vision/test", body)
            self.assertEqual(code, 200, report)
            self.assertTrue(report["ok"])
        self.assertEqual(call("vision", body)[0], 200)
        self.assertEqual(call("vision")[1]["config"], body["config"])
