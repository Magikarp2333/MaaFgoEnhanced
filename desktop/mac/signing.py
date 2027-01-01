"""Native code signing with a disposable keychain and a pinned leaf certificate."""
from __future__ import annotations

import base64
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import secrets
import shlex
import subprocess
import tempfile


CERTIFICATE = Path(__file__).resolve().parents[1] / "signing/macos.cer"
SECURITY = "/usr/bin/security"
CODESIGN = "/usr/bin/codesign"


def credentials():
    """Remove CI secrets before launching any child, including the build tools."""
    encoded = os.environ.pop("MACOS_P12_BASE64", "")
    password = os.environ.pop("MACOS_P12_PASSWORD", "")
    keychain = os.environ.get("MAAFGO_MAC_KEYCHAIN")
    required = os.environ.get("MAAFGO_MAC_REQUIRE_SIGNING") == "1"
    if keychain:
        path = Path(keychain)
        if encoded or password or not path.is_absolute() or not path.is_file():
            raise ValueError("Specify only an existing absolute signing keychain path")
        return path
    if not encoded and not password and not required:
        return None
    # security -i reads one command at a time. Limit the password to a single
    # unquoted token and never put it in process arguments or error messages.
    if not encoded or not re.fullmatch(r"[A-Za-z0-9_+=./-]+", password):
        raise ValueError("Missing or invalid macOS signing configuration")
    return base64.b64decode(encoded, validate=True), password


def _security(operation, parameters):
    if os.environ.get("GITHUB_ACTIONS") == "true":
        # On disposable hosted builders use noninteractive security commands
        # with single-use passphrases only. Never log arguments on failure.
        result = subprocess.run([SECURITY, operation, *parameters.split()],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        result = subprocess.run([SECURITY, "-i"], input=f"{operation} {parameters}\n".encode(),
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode:
        raise RuntimeError(f"Temporary signing keychain operation failed: {operation}")


def _import_copy(data, password):
    """Validate the fixed identity before passing a one-use copy to Security."""
    from cryptography.hazmat.primitives import hashes, serialization as ser
    from cryptography.hazmat.primitives.serialization import pkcs12

    key, cert, _ = pkcs12.load_key_and_certificates(data, password.encode())
    if (key is None or cert is None or cert.public_bytes(ser.Encoding.DER) != CERTIFICATE.read_bytes()
            or key.public_key() != cert.public_key()):
        raise ValueError("Unexpected macOS signing credential")
    # The native import tool on older runners requires the legacy P12 format.
    temporary = secrets.token_hex(16)
    encryption = (ser.PrivateFormat.PKCS12.encryption_builder().kdf_rounds(50000)
                  .key_cert_algorithm(pkcs12.PBES.PBESv1SHA1And3KeyTripleDESCBC)
                  .hmac_hash(hashes.SHA1()).build(temporary.encode()))
    return pkcs12.serialize_key_and_certificates(b"MaaFgo Enhanced", key, cert, None, encryption), temporary


@contextmanager
def _search_list(keychain):
    if os.environ.get("GITHUB_ACTIONS") != "true":
        yield
        return
    command = [SECURITY, "list-keychains", "-d", "user"]
    previous = shlex.split(subprocess.check_output(command, text=True))
    try:
        subprocess.run([*command, "-s", keychain, *previous], check=True)
        yield
    finally:
        subprocess.run([*command, "-s", *previous], check=True)


def _fingerprint():
    return hashlib.sha1(CERTIFICATE.read_bytes(), usedforsecurity=False).hexdigest().upper()


@contextmanager
def identity(config):
    if config is None or isinstance(config, Path):
        yield config
        return
    data, password = _import_copy(*config)
    # mkdtemp private to the builder. A fixed parent keeps paths passed to the
    # security command interpreter independent of the caller's TMPDIR.
    with tempfile.TemporaryDirectory(dir="/private/tmp", prefix="maafgo-sign-") as tmp:
        certificate = Path(tmp) / "identity.p12"
        keychain = Path(tmp) / "temporary.keychain-db"
        secret = secrets.token_hex(16)
        _security("create-keychain", f"-p {secret} {keychain}")
        try:
            _security("unlock-keychain", f"-p {secret} {keychain}")
            certificate.write_bytes(data)
            _security("import", f"{certificate} -k {keychain} -f pkcs12 -P {password} -T {CODESIGN}")
            certificate.unlink()
            _security("set-key-partition-list", f"-S apple-tool:,apple: -s -k {secret} {keychain}")
            with _search_list(keychain):
                # -v would filter out self-signed identities. Validate the
                # pinned identity without granting trust to any certificate.
                identities = subprocess.check_output(
                    [SECURITY, "find-identity", "-p", "codesigning", keychain], text=True)
                if _fingerprint() not in identities.upper().split():
                    raise ValueError("Temporary keychain lacks the expected code signing identity")
                yield keychain
        finally:
            subprocess.run([SECURITY, "delete-keychain", keychain], check=True)


def sign(path, keychain):
    # codesign selects an identity by its SHA-1 name. Verify the actual DER
    # certificate byte-for-byte after signing, including on the mounted copy.
    subprocess.run([CODESIGN, "--force", "--sign", _fingerprint(), "--keychain", keychain,
                    "--timestamp=none", path], check=True)


def verify_leaf(path):
    with tempfile.TemporaryDirectory() as tmp:
        prefix = Path(tmp) / "leaf"
        subprocess.run([CODESIGN, "--display", f"--extract-certificates={prefix}", path],
                       check=True, stderr=subprocess.PIPE)
        if (Path(tmp) / "leaf0").read_bytes() != CERTIFICATE.read_bytes():
            raise ValueError(f"Unexpected macOS signing certificate: {path.name}")
