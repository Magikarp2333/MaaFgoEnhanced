"""Shared format for detached desktop installer signatures (binary Ed25519)."""
import json

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


# Pin the verification key in the installed updater. No downloaded key or
# certificate, including one packaged with a new release, can replace it.
PUBLIC_KEY = bytes.fromhex("e904dda5c4352303f4aeaa0369b70d354c04566add6411c8061e22e532141f13")


def message(meta: dict, filename: str, size: int, digest: str) -> bytes:
    manifest = {
        "platform": meta["platform"], "arch": meta["arch"], "commit": meta["commit"],
        "version": meta["version"], "build": meta["build"],
        "filename": filename, "size": size, "sha256": digest,
    }
    return b"MaaFgoEnhanced/desktop-update/v1\x00" + json.dumps(
        manifest, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")


def verify(meta: dict, filename: str, size: int, digest: str, signature: bytes) -> None:
    try:
        Ed25519PublicKey.from_public_bytes(PUBLIC_KEY).verify(signature, message(meta, filename, size, digest))
    except InvalidSignature:
        raise ValueError("更新包与内置公钥或签名内容不符") from None
