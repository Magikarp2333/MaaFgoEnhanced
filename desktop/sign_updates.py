"""Sign or independently verify a final desktop installer and its SHA-256 sidecar."""
import argparse
import base64
from dataclasses import asdict
import hashlib
import os
from pathlib import Path
import re
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from console import update_signatures
from desktop.release_version import Release, pubspec_version


def metadata(platform, arch, commit, build):
    if (platform, arch) not in {("macos", "arm64"), ("windows", "arm64"), ("windows", "x64")}:
        raise ValueError("不支持的桌面平台或架构")
    if not re.fullmatch(r"[0-9a-f]{40}", commit) or not 1 <= build <= 65535:
        raise ValueError("构建编号或完整提交不正确")
    base = pubspec_version()[0].rsplit(".", 1)[0]
    return Release(f"{base}.{build}", build, commit, platform, arch)


def read_installer(directory, release):
    package = directory / release.filename
    sidecar = directory / (package.name + ".sha256")
    for path in (package, sidecar):
        if path.is_symlink() or not path.is_file():
            raise ValueError("安装包或校验文件缺失，或包含链接")
    total = package.stat().st_size
    if not 0 < total <= 2 * 1024**3 or sidecar.stat().st_size > 512:
        raise ValueError("文件大小无效")
    with package.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if sidecar.read_bytes().rstrip(b"\r\n") != f"{digest}  {package.name}".encode("ascii"):
        raise ValueError("安装包和 SHA-256 校验文件不一致")
    return asdict(release), package.name, total, digest


def sign(directory, release, key):
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("更新密钥类型不正确")
    args = read_installer(directory, release)
    signature = key.sign(update_signatures.message(*args))
    # Even a misconfigured CI credential must not produce a publishable sidecar.
    update_signatures.verify(*args, signature)
    with (directory / (release.filename + ".sig")).open("xb") as stream:
        stream.write(signature)


def verify(directory, release):
    path = directory / (release.filename + ".sig")
    if path.is_symlink() or not path.is_file() or path.stat().st_size != 64:
        raise ValueError("更新签名缺失或大小不正确")
    update_signatures.verify(*read_installer(directory, release), path.read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--sign", action="store_true")
    mode.add_argument("--verify", action="store_true")
    parser.add_argument("--platform", choices=("windows", "macos"), required=True)
    parser.add_argument("--arch", choices=("x64", "arm64"), required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--build", type=int, required=True)
    parser.add_argument("--directory", required=True, type=Path)
    args = parser.parse_args()
    release = metadata(args.platform, args.arch, args.commit, args.build)
    directory = args.directory.resolve(strict=True)
    if args.sign:
        # CI publishes this directory as an artifact. Never include extra files.
        if {p.name for p in directory.iterdir()} != {release.filename, release.filename + ".sha256"}:
            parser.error("输入目录必须仅包含本次构建的安装包和 SHA-256 文件")
        encoded = os.environ.pop("UPDATE_KEY_BASE64", "")
        password = os.environ.pop("UPDATE_KEY_PASSWORD", "")
        if not encoded or not password:
            parser.error("缺少桌面更新签名凭据")
        key = serialization.load_pem_private_key(base64.b64decode(encoded, validate=True), password.encode())
        sign(directory, release, key)
    verify(directory, release)
    print("Verified Ed25519 and SHA-256:", release.filename)


if __name__ == "__main__":
    main()
