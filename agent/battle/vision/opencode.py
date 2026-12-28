"""Read existing user-level OpenCode vision connections, never project-supplied credentials."""
from dataclasses import dataclass, field
from hashlib import sha256
import ipaddress
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

# Only comments / trailing commas outside strings are removed. No includes,
# plugins, shell expansion, file references or OpenCode auth database access.
_TOKENS = re.compile(r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*.*?\*/', re.DOTALL)
_COMMAS = re.compile(r'"(?:\\.|[^"\\])*"|,(?=\s*[}\]])', re.DOTALL)
_HY4 = re.compile(r"hy4[-_.]?flash(?:[-_.].*)?", re.I)
_LAN = tuple(ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
                                                  "100.64.0.0/10", "fc00::/7"))


@dataclass(frozen=True)
class Connection:
    id: str
    model: str
    network: str
    endpoint: str = field(repr=False)
    credential: str = field(repr=False)

    def summary(self):
        return {"id": self.id, "model": self.model, "network": self.network}

    def key(self):
        env = re.fullmatch(r"\{env:([A-Za-z_][A-Za-z0-9_]*)\}", self.credential)
        key = os.environ.get(env[1]) if env else self.credential
        if not key or not key.isascii() or not key.isprintable() or key.startswith("{"):
            raise ValueError("OpenCode 连接的认证不可用")
        return key


def _read(path):
    if not path.is_file() or path.stat().st_size > 2 * 1024 * 1024:
        return {}
    text = path.read_text("utf-8-sig")
    if path.suffix == ".jsonc":
        text = _TOKENS.sub(lambda m: m[0] if m[0].startswith('"') else " ", text)
        text = _COMMAS.sub(lambda m: "" if m[0] == "," else m[0], text)
    return json.loads(text)


def _network(endpoint):
    if (not endpoint.isascii() or not endpoint.isprintable() or any(c in endpoint for c in "\\?# ")
            or len(endpoint) > 2048):
        return None
    url = urlsplit(endpoint)
    if (url.scheme not in ("http", "https") or not url.hostname or "@" in url.netloc
            or "%" in url.netloc or url.port == 0 or url.netloc.endswith(":")):
        return None
    if url.hostname in ("localhost", "127.0.0.1", "::1"):
        return "local"
    if url.scheme == "https":
        return "https"
    # No DNS-based exception to the general HTTPS requirement. Plain HTTP
    # is limited to a literal private address already in the user's profile.
    address = ipaddress.ip_address(url.hostname)
    if any(address in subnet for subnet in _LAN):
        return "lan"
    return None


def connections():
    directory = Path.home() / ".config/opencode"
    profiles = {}
    for suffix in ("json", "jsonc"):
        try:
            providers = _read(directory / ("opencode." + suffix)).get("provider", {})
            if not isinstance(providers, dict):
                continue
            profiles.update(providers)
        except (OSError, ValueError, AttributeError, RecursionError):
            continue
    result = {}
    for name, provider in profiles.items():
        if not isinstance(provider, dict) or provider.get("npm") != "@ai-sdk/openai-compatible":
            continue
        options, models = provider.get("options"), provider.get("models")
        if not isinstance(options, dict) or not isinstance(models, dict):
            continue
        base, key = options.get("baseURL"), options.get("apiKey", "local")
        if not isinstance(base, str) or not isinstance(key, str) or options.get("headers"):
            continue
        endpoint = base.rstrip("/") + "/chat/completions"
        try:
            network = _network(endpoint)
        except ValueError:
            continue
        if not network:
            continue
        for alias, meta in models.items():
            if not isinstance(meta, dict):
                continue
            model = meta.get("id", alias)
            if not isinstance(model, str) or not re.fullmatch(r"[\w./:+-]{1,180}", model):
                continue
            inputs = (meta.get("modalities") or {})
            types = inputs.get("input") if isinstance(inputs, dict) else None
            if not (_HY4.fullmatch(model.rsplit("/", 1)[-1]) or
                    (isinstance(types, list) and "image" in types)):
                continue
            identity = json.dumps([name, alias, model, endpoint], ensure_ascii=True).encode()
            ref = "opencode://" + sha256(identity).hexdigest()
            result[ref] = Connection(ref, model, network, endpoint, key)
    return result


def select(config):
    profile = connections().get(config.endpoint)
    if not profile or profile.model != config.model or config.use_env_key or config.api_key:
        raise ValueError("OpenCode 模型或原接口已变更，请重新选择")
    if profile.network != "local" and not config.allow_remote:
        raise ValueError("仅在确认远程服务后才能发送图像")
    return profile


def is_hy4(model):
    return bool(_HY4.fullmatch(model.rsplit("/", 1)[-1]))
