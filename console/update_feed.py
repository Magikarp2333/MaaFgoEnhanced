"""Read public desktop releases and fetch verified assets. Never execute an asset here."""
from __future__ import annotations

import hashlib
from http.client import HTTPException
import json
from pathlib import Path
import re
import ssl
import sys
import time
from urllib import error, parse, request


_REPO = "Magikarp2333/MaaFgoEnhanced"
_API = f"https://api.github.com/repos/{_REPO}"
_ASSETS = f"https://github.com/{_REPO}/releases/download/"
_CDN = {"release-assets.githubusercontent.com", "objects.githubusercontent.com"}
_TAG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_SHA = re.compile(r"[a-f0-9]{40}")
_DIGEST = re.compile(r"sha256:([a-f0-9]{64})")
_VERSION = r"(?:0|[1-9][0-9]{0,4})"
_SEMVER = rf"{_VERSION}\.{_VERSION}\.{_VERSION}"
_SUFFIX = {
    ("macos", "arm64"): "macOS-arm64.dmg",
    ("windows", "x64"): "Windows-x64-Setup.exe",
    ("windows", "arm64"): "Windows-arm64-Setup.exe",
}
_PAGE_SIZE = 100
_MAX_PACKAGE = 2 * 1024**3
_SIGNATURE_SIZE = 64  # A detached Ed25519 signature in binary form.


class UpdateError(ValueError):
    """Only these messages may be displayed by the updater."""


def _signatures():
    # The source checkout can inspect releases without a bundled desktop runtime.
    try:
        if __package__:
            from . import update_signatures
        else:
            import update_signatures
        return update_signatures
    except (ImportError, OSError):
        raise UpdateError("无法加载更新验签组件，请重新安装桌面版。") from None


def verify_runtime():
    """Exercise the packaged verifier, including the standalone Windows worker."""
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        Ed25519PublicKey.from_public_bytes(_signatures().PUBLIC_KEY)
    except (ImportError, OSError, ValueError, TypeError, AttributeError):
        raise UpdateError("无法加载更新验签组件或公钥，请重新安装桌面版。") from None


class _Redirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Metadata never redirects. Only a release asset can make one hop to
        # GitHub's signed object storage. Never include a signed URL in errors.
        dest = parse.urlsplit(newurl)
        if (not req.full_url.startswith(_ASSETS) or dest.scheme != "https"
                or dest.netloc not in _CDN or dest.fragment):
            raise UpdateError("更新地址发生异常跳转，已停止下载。")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _connect(url, timeout):
    # Standalone macOS CPython has no guarantee of a populated OpenSSL CA
    # directory. Windows' default context loads its system certificate store.
    ctx = ssl.create_default_context(cafile="/etc/ssl/cert.pem" if sys.platform == "darwin" else None)
    client = request.build_opener(request.HTTPSHandler(context=ctx), _Redirect())
    req = request.Request(url, headers={"User-Agent": "MaaFgoEnhanced-Desktop",
                                        "Accept-Encoding": "identity"})
    return client.open(req, timeout=timeout)


def _chunks(url, limit, deadline):
    try:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        with _connect(url, min(20, remaining)) as response:
            if response.status != 200:
                raise UpdateError("GitHub 暂时无法提供更新，请稍后重试。")
            size = 0
            while block := response.read1(512 * 1024):
                if time.monotonic() >= deadline:
                    raise TimeoutError
                size += len(block)
                if size > limit:
                    raise UpdateError("更新内容超过预期大小，已停止下载。")
                yield block
            length = response.headers.get("Content-Length")
            if length is not None and length != str(size):
                raise UpdateError("下载不完整，请重试。")
    except UpdateError:
        raise
    except error.HTTPError as exc:
        exc.close()
        if exc.code in (403, 429):
            raise UpdateError("GitHub 暂时限制访问，请稍后重试。") from None
        raise UpdateError("GitHub 暂时无法提供更新，请稍后重试。") from None
    except TimeoutError:
        raise UpdateError("请求更新超时，请稍后重试。") from None
    except (OSError, ValueError, HTTPException):
        raise UpdateError("无法安全连接 GitHub，请检查网络后重试。") from None


def _api(path, deadline):
    body = b"".join(_chunks(_API + path, 12 * 1024**2, deadline))
    try:
        return json.loads(body)
    except (ValueError, RecursionError):
        raise UpdateError("无法解析 GitHub 更新信息。") from None


def _commit(release, deadline):
    target = release.get("target_commitish")
    if isinstance(target, str) and _SHA.fullmatch(target):
        return target
    # GitHub can report a mutable branch for a release. Resolve its tag instead
    # of trusting the latest tip of that branch. Also handle annotated tags.
    ref = _api("/git/ref/tags/" + release["tag_name"], deadline)
    obj = ref.get("object") if isinstance(ref, dict) else None
    for _ in range(3):
        if not isinstance(obj, dict) or not isinstance(obj.get("sha"), str) or not _SHA.fullmatch(obj["sha"]):
            break
        if obj.get("type") == "commit":
            return obj["sha"]
        if obj.get("type") != "tag":
            break
        tag = _api("/git/tags/" + obj["sha"], deadline)
        obj = tag.get("object") if isinstance(tag, dict) else None
    raise UpdateError("无法核对 GitHub 发布标签对应的提交。")


def _platform(meta):
    try:
        suffix = _SUFFIX[meta["platform"], meta["arch"]]
        if re.fullmatch(_SEMVER, meta["version"]) and _SHA.fullmatch(meta["commit"]):
            version = tuple(map(int, meta["version"].split(".")))
            if (max(version) <= 65535 and type(meta["build"]) is int
                    and version[2] == meta["build"] > 0):
                return suffix, version
    except (KeyError, TypeError):
        pass
    raise UpdateError("桌面版版本信息不完整，请使用官方安装包。")


def _asset(asset, tag, limit):
    return (asset.get("state") == "uploaded" and type(asset.get("size")) is int
            and 0 < asset["size"] <= limit and isinstance(asset.get("digest"), str)
            and _DIGEST.fullmatch(asset["digest"])
            and asset.get("browser_download_url") == _ASSETS + tag + "/" + asset["name"])


def _candidates(release, preview, pattern, installed):
    if (not isinstance(release, dict) or release.get("draft") is not False
            or type(release.get("prerelease")) is not bool or (release["prerelease"] and not preview)
            or not isinstance(release.get("tag_name"), str) or not _TAG.fullmatch(release["tag_name"])
            or not isinstance(release.get("assets"), list)):
        return
    tag = release["tag_name"]
    assets = {a["name"]: a for a in release["assets"] if isinstance(a, dict) and isinstance(a.get("name"), str)}
    if len(assets) != len(release["assets"]):
        return
    for name, file in assets.items():
        match = pattern.fullmatch(name)
        if not match:
            continue
        version = tuple(map(int, match[1].split(".")))
        sidecar = assets.get(name + ".sha256", {})
        signature = assets.get(name + ".sig", {})
        if (version > installed and version[2] > 0 and max(version) <= 65535
                and _asset(file, tag, _MAX_PACKAGE) and _asset(sidecar, tag, 512)
                and _asset(signature, tag, _SIGNATURE_SIZE) and signature["size"] == _SIGNATURE_SIZE):
            yield version, match[2], release, file, sidecar, signature


def latest(current: dict, channel: str) -> dict | None:
    """Select numerically across releases. Publication order may differ from build order."""
    if channel not in ("stable", "preview"):
        raise UpdateError("未知的更新渠道。")
    suffix, installed = _platform(current)
    pattern = re.compile(rf"MaaFgoEnhanced-({_SEMVER})-([0-9a-f]{{8}})-{re.escape(suffix)}")
    deadline = time.monotonic() + 35
    choices = []
    # Construct page URLs locally. The Link header must never select a host.
    for page in range(1, 11):
        entries = _api(f"/releases?per_page={_PAGE_SIZE}&page={page}", deadline)
        if not isinstance(entries, list) or len(entries) > _PAGE_SIZE:
            raise UpdateError("GitHub 更新列表格式有误。")
        for entry in entries:
            choices.extend(_candidates(entry, channel == "preview", pattern, installed))
        if len(entries) < _PAGE_SIZE:
            break
    else:
        raise UpdateError("GitHub 更新列表过长，未能完成版本核对。")

    for version, short, release, file, sidecar, signature in sorted(choices, key=lambda c: c[0], reverse=True):
        commit = _commit(release, deadline)
        if not commit.startswith(short):
            continue
        meta = {"platform": current["platform"], "arch": current["arch"], "commit": commit,
                "version": ".".join(map(str, version)), "build": version[2]}
        body = release.get("body")
        notes = body[:6000] if isinstance(body, str) else ""
        notes = re.sub(r"\[([^\]\n]{1,250})\]\([^\n)]*\)", r"\1", notes)
        return {"meta": meta, "notes": notes.strip(), "tag": release["tag_name"],
                "prerelease": release["prerelease"], "filename": file["name"], "size": file["size"],
                "sha256": file["digest"][7:], "checksumSha256": sidecar["digest"][7:],
                "checksumSize": sidecar["size"], "signatureSha256": signature["digest"][7:]}
    return None


def download(release: dict, directory: Path, progress) -> Path:
    """Download the exact in-memory result of latest() into a private staging directory."""
    meta = release["meta"]
    suffix, _ = _platform(meta)
    name = f"MaaFgoEnhanced-{meta['version']}-{meta['commit'][:8]}-{suffix}"
    tag, expected, total = release["tag"], release["sha256"], release["size"]
    if (name != release["filename"] or not isinstance(tag, str) or not _TAG.fullmatch(tag)
            or type(total) is not int or not 0 < total <= _MAX_PACKAGE
            or not 0 < release["checksumSize"] <= 512 or directory.is_symlink()):
        raise UpdateError("更新文件信息无效。")
    signature_digest = release.get("signatureSha256")
    if not isinstance(signature_digest, str) or not re.fullmatch(r"[a-f0-9]{64}", signature_digest):
        raise UpdateError("更新包缺少有效的签名信息，已停止下载。")
    url = _ASSETS + tag + "/" + name
    checksum = b"".join(_chunks(url + ".sha256", release["checksumSize"], time.monotonic() + 30))
    if (len(checksum) != release["checksumSize"] or hashlib.sha256(checksum).hexdigest() != release["checksumSha256"]
            or checksum.rstrip(b"\r\n") != f"{expected}  {name}".encode("ascii")):
        raise UpdateError("发布校验文件与 GitHub 记录不一致，已停止下载。")

    # Authenticate the expected digest and release identity before fetching
    # the installer. Recompute that digest from the actual download below.
    signature = b"".join(_chunks(url + ".sig", _SIGNATURE_SIZE, time.monotonic() + 30))
    if len(signature) != _SIGNATURE_SIZE or hashlib.sha256(signature).hexdigest() != signature_digest:
        raise UpdateError("更新包签名文件与发布记录不一致，已停止下载。")
    verifier = _signatures()
    try:
        verifier.verify(meta, name, total, expected, signature)
    except (ImportError, OSError):
        raise UpdateError("无法加载更新验签组件，请重新安装桌面版。") from None
    except ValueError:
        raise UpdateError("更新包签名验证失败，已停止下载。") from None

    path = directory.absolute() / name
    digest = hashlib.sha256()
    received = reported = 0
    progress(0, total)
    handle = path.open("xb")
    try:
        with handle:
            for block in _chunks(url, total, time.monotonic() + 1800):
                handle.write(block)
                digest.update(block)
                received += len(block)
                # TLS may split a 500 MiB download into tens of thousands of
                # small reads. Do not flood the GUI's progress stream.
                if received < total and received - reported >= 1024 * 1024:
                    progress(received, total)
                    reported = received
        if received != total or digest.hexdigest() != expected:
            raise UpdateError("安装包大小或 SHA-256 校验失败，请重新下载。")
        progress(received, total)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path
