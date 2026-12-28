"""Project-local vision consent, atomic settings and a synthetic-only connectivity check."""
from dataclasses import asdict
from itertools import product
import json
import os
from pathlib import Path
import secrets
import threading
import time

from .storage import EditorError, digest, within

if __package__.endswith(".battle_editor"):
    from ..battle.vision import opencode
    from ..battle.vision.config import VisionConfig
    from ..battle.vision.models import VisionRequest
    from ..battle.vision.orchestrator import encode_png
    from ..battle.vision.provider import create_provider, local_settings
    from ..core.storage import atomic_write
else:
    from battle.vision import opencode
    from battle.vision.config import VisionConfig
    from battle.vision.models import VisionRequest
    from battle.vision.orchestrator import encode_png
    from battle.vision.provider import create_provider, local_settings
    from core.storage import atomic_write


_LOCK = threading.Lock()
_MAX_BYTES = 8192
_KEY = "MAAFGO_VISION_API_KEY"


def _public(config):
    result = asdict(config)
    result.pop("api_key")
    return result


def _read(root):
    path = Path(root) / "config/Vision/fallback.json"
    try:
        if path != within(path, root):
            raise ValueError
        if not path.exists():
            return path, VisionConfig(), "missing"
        if not path.is_file() or path.stat().st_size > _MAX_BYTES:
            raise ValueError
        raw = path.read_bytes()
        config = local_settings(json.loads(raw.decode("utf-8-sig")), legacy=True)
        return path, config, digest(raw)
    except (ValueError, OSError, RuntimeError, RecursionError, TypeError, OverflowError):
        raise EditorError("vision_invalid", "无法安全读取视觉配置，请检查本机 fallback.json。", 422) from None


def _view(config, revision):
    return dict(config=_public(config), revision=revision, keyAvailable=bool(os.environ.get(_KEY)),
                profiles=[profile.summary() for profile in opencode.connections().values()],
                configured=revision != "missing")


def settings(server, method, path, body):
    """The web client cannot provide a prompt, an image or an API key."""
    with _LOCK:
        file, saved, revision = _read(server.root)
        if method == "GET" and path == "/api/vision":
            return _view(saved, revision)
        if method != "POST" or path not in ("/api/vision", "/api/vision/test"):
            raise EditorError("vision_method", "不支持该视觉设置操作。", 405)
        if (not isinstance(body, dict) or body.keys() != {"config", "revision"}
                or not isinstance(body["config"], dict) or body["config"].keys() != _public(saved).keys()):
            raise EditorError("vision_input", "请提供完整的视觉设置，不接受其他参数。", 422)
        if body["revision"] != revision:
            raise EditorError("vision_changed", "其他窗口已修改视觉设置，请重新读取。", 409)
        try:
            config = local_settings(body["config"])
            if config.provider == "opencode":
                opencode.select(config).key()
        except (ValueError, TypeError, OverflowError):
            raise EditorError("vision_input", "请核对接口、模型、远程授权和调用限制。", 422) from None
        testing = path == "/api/vision/test"
        if (config.enabled or testing) and config.use_env_key and not os.environ.get(_KEY):
            raise EditorError("vision_key", "当前进程未配置视觉环境密钥。", 422)
        if not testing:
            raw = json.dumps(_public(config), ensure_ascii=False, indent=2, allow_nan=False).encode("utf8")
            if len(raw) > _MAX_BYTES:
                raise EditorError("vision_size", "视觉配置过长。", 422)
            try:
                file.parent.mkdir(parents=True, exist_ok=True)
                if within(file, server.root) != file or _read(server.root)[2] != revision:
                    raise EditorError("vision_changed", "视觉配置路径或版本已变化。", 409)
                atomic_write(file, raw, prefix=".vision-")
            except OSError:
                raise EditorError("vision_write", "本机视觉配置写入失败。", 500) from None
            return _view(config, digest(raw))
        if not config.endpoint or not config.model:
            raise EditorError("vision_input", "请先填写模型和接口地址。", 422)
        if config.use_env_key and not (saved.use_env_key and config.endpoint == saved.endpoint):
            raise EditorError("vision_consent", "请先保存此地址与环境密钥授权。", 422)
        try:
            provider = create_provider(config)
        except ValueError:
            raise EditorError("vision_input", "请重新读取当前安装的模型和授权。", 422) from None
    return _probe(server, config, provider)


def sample():
    """All three colors occur. Do not include the random answer anywhere in the prompt."""
    import numpy as np
    import cv2

    colors = {"B": (35, 40, 235), "A": (235, 85, 30), "Q": (60, 193, 34)}
    order = secrets.choice([row for row in product(colors, repeat=5)
                            if len(set(row)) == 3 and all(a != b for a, b in zip(row, row[1:]))])
    image = np.full((192, 576, 3), 248, np.uint8)
    for index, name in enumerate(order):
        x = 18 + 110 * index
        cv2.rectangle(image, (x, 46), (x + 98, 172), colors[name], -1)
        cv2.putText(image, str(index+1), (x+39, 33), cv2.FONT_HERSHEY_SIMPLEX, .85, (15, 15, 15), 2)
    request = VisionRequest(encode_png(image), requested_fields=tuple(f"card[{i}].color" for i in range(1, 6)),
                            evidence_id="editor-color-check")
    return request, order


def _probe(server, config, provider):
    if not server._vision_testing.acquire(blocking=False):
        raise EditorError("vision_busy", "上一项视觉测试尚未结束。", 429)
    started = time.monotonic()
    report = dict(ok=False, connected=False, parsed=False, matched=0, total=5, model=config.model,
                  message="未连接到视觉服务。")
    done = threading.Event()
    result = []

    def worker():
        try:
            request, expected = sample()
            result.append((provider.analyze(request), expected))
        except Exception:
            # A provider exception may contain arbitrary response text or headers.
            pass
        finally:
            server._vision_testing.release()
            done.set()

    threading.Thread(target=worker, daemon=True, name="maafgo-vision-probe").start()
    finished = done.wait(config.timeout_s)
    report["latencyMs"] = round((time.monotonic() - started) * 1000)
    if not finished:
        return dict(report, message="视觉测试超时。")
    if not result:
        return report
    response, expected = result[0]
    report["connected"] = response.http_status is not None or response.observation is not None
    if response.http_status and not 200 <= response.http_status < 300:
        return dict(report, message=f"视觉服务返回 HTTP {response.http_status}。")
    obs = response.observation
    if obs is None:
        return dict(report, message="未取得可解析的视觉结果，请检查地址、超时和模型能力。")
    usage = {k: v for k, v in response.usage.items() if k in ("prompt_tokens", "completion_tokens", "total_tokens")
             and type(v) is int and 0 <= v <= 10**9}
    matched = sum(bool(card.color and not card.is_np and card.color.value == expected[card.ui_slot-1])
                  for card in obs.cards)
    confident = (obs.confidence >= config.min_confidence and
                 all(c.confidence >= config.min_confidence for c in obs.cards))
    ok = matched == 5 and confident
    return dict(report, ok=ok, parsed=True, matched=matched, usage=usage,
                message="色卡识别通过。" if ok else "色卡结果或置信度未达到要求。")
