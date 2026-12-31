"""Pinned Chaldea constants for Enhanced and optional Atlas fixtures for developers."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import ssl
import sys
from urllib import request

if __package__ and __package__.endswith(".battle_editor.farm"):
    from ...core.storage import atomic_write
else:
    from core.storage import atomic_write


# chaldea-data and chaldea are separate repositories with different revisions.
REVISION = "156e8e88609c7536faf4cf476ba613257e3e1206"
URL = f"https://raw.githubusercontent.com/chaldea-center/chaldea-data/{REVISION}/dist/constData.json"
SIZE = 264_800
SHA256 = "029021cf72520f9ce2a852bf792fa1b92458a0e7152877ddd96b5fa244c36d0a"


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("Chaldea 公开常量下载地址发生跳转。")


def _connect():
    context = ssl.create_default_context()
    if sys.platform == "darwin" and not context.cert_store_stats()["x509_ca"]:
        context.load_verify_locations(cafile="/etc/ssl/cert.pem")
    client = request.build_opener(request.HTTPSHandler(context=context), _NoRedirect())
    req = request.Request(URL, headers={"User-Agent": "MaaFgoEnhanced/1", "Accept-Encoding": "identity"})
    return client.open(req, timeout=20)


def _path(release: Path) -> Path:
    # macOS uses /var -> /private/var for temporary directories. No links
    # are accepted at the release boundary or below it.
    release = release.absolute()
    path = release.parent.resolve() / release.name / "public/constData.json"
    if path.resolve() != path or path.is_symlink():
        raise ValueError("Chaldea 公开常量路径不能重定向。")
    return path


def _decode(raw: bytes) -> dict:
    if len(raw) != SIZE or hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Chaldea 公开常量大小或 SHA-256 校验失败。")
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("constants"), dict):
        raise ValueError("Chaldea 公开常量格式错误。")
    return data


def verify(release: Path) -> dict:
    """Verify and parse the same bytes locally. Runtime verification never downloads."""
    path = _path(release)
    if not path.is_file():
        raise ValueError("缺少 Chaldea 公开常量，请重新安装模拟引擎。")
    with path.open("rb") as stream:
        return _decode(stream.read(SIZE + 1))


def install(release: Path, *, checkpoint=lambda: None, progress=lambda received: None) -> dict:
    """Install only the immutable constants. Report cumulative bytes and preserve existing files."""
    checkpoint()
    path = _path(release)
    if path.exists():
        data = verify(release)
        progress(SIZE)
        return data

    raw = bytearray()
    progress(0)
    checkpoint()
    with _connect() as response:
        if response.status != 200 or response.headers.get("Content-Length", str(SIZE)) != str(SIZE):
            raise ValueError("Chaldea 公开常量响应与固定版本不符。")
        while chunk := response.read(min(64 * 1024, SIZE + 1 - len(raw))):
            raw.extend(chunk)
            if len(raw) > SIZE:
                raise ValueError("Chaldea 公开常量超出预期大小。")
            progress(len(raw))
            checkpoint()
    content = bytes(raw)
    data = _decode(content)
    checkpoint()
    path = _path(release)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, content, prefix=".constants-", create_only=True)
    return data


def install_sample(release: Path, *, checkpoint=lambda: None) -> dict[int, str]:
    """Opt-in Fuyuki demo for an isolated staging directory, separate from normal installation."""
    from .laplace import PublicData

    # Keep all lookups and writes in this fixture. Never read the user's profile cache.
    directory = _path(release).parent.parent
    public = PublicData(directory)
    public.home = public.release = directory
    enemies = {93000002: "1_0501_b174478", 93000003: "1_0701_8171ad3"}
    for quest, enemy_hash in enemies.items():
        checkpoint()
        public.quest(quest, 3, enemy_hash)
    for kind, identifiers in (
        ("MC", (20, 210)),
        ("servant", (2300500, 604200, 100100, 200100, 300100, 600100, 603800, 700500,
                     704000, 704300, 504500, 2800100)),
        ("equip", (9400340, 9403340, 9400480)),
        ("skill", (966458, 966456)),  # Oberon's associated effects in the swap demo
    ):
        for identity in identifiers:
            checkpoint()
            public.get(kind, identity)
    return enemies
