"""多模态 Provider 抽象、实现与创建入口。"""
from __future__ import annotations

import base64
import json
import os
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from pathlib import Path
from typing import Any, Callable, Optional, Protocol

from .config import VisionConfig
from . import opencode
from .models import VisionRequest, VisionResponse
from .parser import VisionParseError, parse_observation
from .prompts import system_prompt, build_user_prompt


class VisionProvider(Protocol):
    def analyze(self, request: VisionRequest) -> VisionResponse: ...


class FakeVisionProvider:
    def __init__(self, response_text: str, *, model: str = "fake-vision") -> None:
        self.response_text = response_text
        self.model = model
        self.calls = 0

    def analyze(self, request: VisionRequest) -> VisionResponse:
        self.calls += 1
        try:
            observation = parse_observation(self.response_text, evidence_id=request.evidence_id)
            return VisionResponse(self.response_text, observation, model=self.model)
        except VisionParseError as exc:
            return VisionResponse(self.response_text, None, model=self.model, error=str(exc))


class ReplayVisionProvider:
    def __init__(self, fixture: str | Path, *, model: str = "replay-vision") -> None:
        self.fixture = Path(fixture)
        self.model = model
        self.calls = 0

    def analyze(self, request: VisionRequest) -> VisionResponse:
        self.calls += 1
        raw = self.fixture.read_text(encoding="utf-8")
        try:
            observation = parse_observation(raw, evidence_id=request.evidence_id)
            return VisionResponse(raw, observation, model=self.model)
        except VisionParseError as exc:
            return VisionResponse(raw, None, model=self.model, error=str(exc))


Urlopen = Callable[..., Any]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class OpenAICompatibleVisionProvider:
    def __init__(self, endpoint: str, api_key: str, model: str, *, timeout_s: float = 30.0,
                 urlopen: Optional[Urlopen] = None, direct=False, disable_thinking=False) -> None:
        self.endpoint = endpoint.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout_s = timeout_s
        local = urlsplit(endpoint).hostname in ("localhost", "127.0.0.1", "::1")
        self.disable_thinking = disable_thinking
        proxy = urllib.request.ProxyHandler({}) if local or direct else urllib.request.ProxyHandler()
        self._urlopen = urlopen or urllib.request.build_opener(proxy, _NoRedirect()).open

    def analyze(self, request: VisionRequest) -> VisionResponse:
        started = time.monotonic()
        raw_text = ""
        status = None
        try:
            body = json.dumps(self._payload(request), ensure_ascii=False).encode("utf-8")
            http_request = urllib.request.Request(self.endpoint, data=body, headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"}, method="POST")
            with self._urlopen(http_request, timeout=self.timeout_s) as response:
                status = getattr(response, "status", 200)
                raw = response.read(256 * 1024 + 1)
                if len(raw) > 256 * 1024:
                    raise ValueError("vision response too large")
                response_data = json.loads(raw.decode("utf-8"))
            raw_text = _extract_content(response_data)
            observation = parse_observation(raw_text, evidence_id=request.evidence_id)
            return VisionResponse(raw_text, observation, model=self.model, latency_ms=_elapsed_ms(started),
                                  usage=_usage(response_data), http_status=status)
        except urllib.error.HTTPError as exc:
            exc.close()
            return VisionResponse("", None, model=self.model, latency_ms=_elapsed_ms(started),
                                  error="http", http_status=exc.code)
        except (OSError, KeyError, TypeError, ValueError, AttributeError, RecursionError) as exc:
            kind = "timeout" if isinstance(exc, TimeoutError) else "invalid_response" if status else "connection"
            return VisionResponse("", None, model=self.model, latency_ms=_elapsed_ms(started),
                                  error=kind, http_status=status)

    def _payload(self, request: VisionRequest) -> dict[str, Any]:
        encoded = base64.b64encode(request.image).decode("ascii")
        extra = {"chat_template_kwargs": {"enable_thinking": False}} if self.disable_thinking else {}
        return {**extra, "model": self.model, "temperature": 0, "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": system_prompt(request)},
                             {"role": "user", "content": [
                                 {"type": "text", "text": build_user_prompt(request)},
                                 {"type": "image_url", "image_url": {
                                     "url": f"data:image/{request.image_format};base64,{encoded}"}}]}]}


def validate_target(config: VisionConfig, *, allow_empty=False) -> None:
    if config.provider == "opencode":
        if (not re.fullmatch(r"opencode://[a-f0-9]{64}", config.endpoint) or config.use_env_key
                or config.api_key or not re.fullmatch(r"[\w./:+-]{1,180}", config.model)):
            raise ValueError("请选用本机 OpenCode 的模型连接")
        return
    if config.provider != "openai_compatible":
        raise ValueError("不支持该视觉接口类型")
    if (not config.endpoint and not config.model and allow_empty and not config.enabled
            and not config.use_env_key and not config.allow_remote):
        return
    if not config.endpoint:
        raise ValueError("请填写完整的视觉接口地址")
    if not config.model.strip() or len(config.model) > 192 or not config.model.isprintable():
        raise ValueError("请填写有效的视觉模型名称")
    try:
        target = urlsplit(config.endpoint)
        port = target.port
    except ValueError:
        raise ValueError("视觉接口地址或端口无效") from None
    local = target.hostname in ("localhost", "127.0.0.1", "::1")
    if (not target.hostname or target.username is not None or target.password is not None
            or port == 0 or target.netloc.endswith(":") or len(config.endpoint) > 2048
            or target.scheme not in ("http", "https") or not config.endpoint.isascii()
            or "%" in target.netloc or not config.endpoint.isprintable()
            or any(ch.isspace() or ch in "\\?#" for ch in config.endpoint)
            or (not local and (not config.allow_remote or target.scheme != "https"))):
        raise ValueError("请使用本机回环地址或明确允许的远程 HTTPS 地址，不能附带凭据、查询或片段")


def local_settings(raw: dict, *, legacy=False) -> VisionConfig:
    if not isinstance(raw, dict) or raw.keys() - (VisionConfig.__dataclass_fields__.keys() - {"api_key"}):
        raise ValueError("视觉配置含有未知字段或明文凭据")
    if legacy and "use_env_key" not in raw:
        # Existing manually enabled files already used the process key, if supplied.
        raw = dict(raw, use_env_key=raw.get("enabled") is True and bool(os.environ.get("MAAFGO_VISION_API_KEY")))
    config = VisionConfig.from_mapping(raw)
    if not (1 <= config.max_calls_per_turn <= 4 and 1 <= config.max_calls_per_battle <= 20
            and .90 <= config.min_confidence <= 1):
        raise ValueError("请检查单回合、单场调用次数和最低置信度")
    validate_target(config, allow_empty=True)
    return config


def create_provider(config: VisionConfig) -> VisionProvider:
    validate_target(config)
    if config.provider == "opencode":
        profile = opencode.select(config)
        return OpenAICompatibleVisionProvider(profile.endpoint, profile.key(), profile.model,
                                              timeout_s=config.timeout_s, direct=True,
                                              disable_thinking=opencode.is_hy4(profile.model))
    api_key = config.api_key or (os.environ.get("MAAFGO_VISION_API_KEY") if config.use_env_key else "local")
    if not api_key:
        raise ValueError("当前进程未设置 MAAFGO_VISION_API_KEY")
    return OpenAICompatibleVisionProvider(config.endpoint, api_key, config.model, timeout_s=config.timeout_s)


def _extract_content(data: dict[str, Any]) -> str:
    if not isinstance(data, dict):
        raise ValueError("vision response must be an object")
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ValueError("response choices is empty")
    message = choices[0].get("message")
    if not isinstance(message, dict) or not isinstance(message.get("content"), str):
        raise ValueError("response message.content is missing")
    return message["content"]


def _usage(data: dict[str, Any]) -> dict[str, Any]:
    value = data.get("usage", {})
    return value if isinstance(value, dict) else {}


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
