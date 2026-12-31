"""The application owns the compiler/runner. Profiles can only supply data."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid


REVISION = "9970a57a7d150d5d551f583f6b2c4862a9f7e798"
SOURCE_URL = f"https://codeload.github.com/chaldea-center/chaldea/zip/{REVISION}"
SOURCE_SHA = "64181ce32a6eef4e9e1414f864bffb318294615d90f51e132c7ccbf1b32715bc"
SOURCE_SIZE = 4_974_233
# Only these audited archives can be compiled. A newer official release may
# be saved for inspection without gaining permission to run in the bridge.
STABLE_TAG = "v2.6.3"
STABLE_REVISION = "d6bb511e59ece9e8140358c4f5615099138f142b"
STABLE_SHA = "4dbb1d5a9b677bf65abff7f5932ca95667163f3420f8f74871e54301af3ae531"
STABLE_SIZE = 5_331_012
SOURCES = {REVISION: (SOURCE_SIZE, SOURCE_SHA), STABLE_REVISION: (STABLE_SIZE, STABLE_SHA)}
TOOLS = Path(__file__).resolve().parents[3] / "tools"
ADAPTER = TOOLS / "laplace_bridge"
KIT = TOOLS / "laplace-kit"
SUFFIX = ".exe" if sys.platform == "win32" else ""
RUNNER = "flutter_tester" + SUFFIX
COMPILER = "dartaotruntime" + SUFFIX
SNAPSHOT = "frontend_server_aot.dart.snapshot"
KERNEL = "assets/kernel_blob.bin"


def checksum(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _file(root, name):
    file = root / name
    if file.resolve() != file or not file.is_file():
        raise ValueError(f"组件缺失或已重定向 {name}")
    return file


def _manifest(root):
    path = _file(root, "manifest.json")
    if path.stat().st_size > 65536:
        raise ValueError("组件清单过大")
    doc = json.loads(path.read_bytes())
    if not isinstance(doc, dict):
        raise ValueError("组件清单无效")
    return doc


def kit_id():
    return checksum(_file(KIT, "manifest.json"))


def verify_kit(*, compile=False):
    doc = _manifest(KIT)
    files = doc.get("files")
    if doc.get("packages") != checksum(ADAPTER / "pubspec.lock"):
        raise ValueError("编译组件与依赖版本不一致。")
    expected = [RUNNER, "icudtl.dat"]
    if compile:
        expected += [COMPILER, SNAPSHOT, "packages.zip", "sdk/platform_strong.dill", "sdk/vm_outline_strong.dill"]
    for name in expected:
        if not isinstance(files, dict) or checksum(_file(KIT, name)) != files.get(name):
            raise ValueError(f"编译组件校验失败 {name}，请重新安装 Enhanced。")


def identity(revision=REVISION, *, previous=False):
    from . import bridge_data

    # Rebuild on an SDK, builder or adapter change without overwriting the last build.
    if revision not in SOURCES:
        raise ValueError("当前版本尚未适配该 Chaldea 源码。")
    inputs = [ADAPTER / "pubspec.lock", *sorted(ADAPTER.glob("*.dart"))]
    if not previous:
        inputs.insert(0, TOOLS / "build_laplace_bridge.py")
    digest = hashlib.sha256()
    for file in inputs:
        digest.update(file.name.encode() + b"\0" + file.read_bytes())
    adapter = digest.hexdigest()
    if previous:
        # The pre-updater builder had a different file digest. Recognize its
        # published kernel only with the exact original adapter and lockfile.
        if revision != REVISION or adapter != "a63493206f3796524c4903cfd9716b939ed2b8110d73d5372648955e42294ee4":
            return None
        adapter = "abae05442f7bab8ffc5db239d664b723a5cc33f03a87126a2292146bcc7b40c8"
    return dict(protocol=4, revision=revision, source=SOURCES[revision][1], constants=bridge_data.SHA256,
                kit=kit_id(), adapter=adapter)


def destination(base, revision=REVISION, *, previous=False):
    spec = identity(revision, previous=previous)
    if spec is None:
        return None
    key = hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:24]
    directory = base / "EnhancedBridge" / key
    if directory.resolve() != directory:
        raise ValueError("桥接器目录不能重定向。")
    return directory


def available(base):
    if not (base / "EnhancedBridge").exists() or not (KIT / "manifest.json").is_file():
        return None
    # Publication is the final atomic rename in build(). An interrupted or
    # failed upgrade never takes precedence over the already working version.
    for revision in (STABLE_REVISION, REVISION):
        directory = destination(base, revision)
        if directory.exists():
            return directory
    old = destination(base, previous=True)
    return old if old and old.exists() else None


def verify(directory, *, revision=None):
    from . import bridge_data

    verify_kit()
    info = _manifest(directory)
    if revision is None:
        # The selected directory, not the mutable metadata, determines the expected source.
        revision = STABLE_REVISION if directory == destination(directory.parent.parent, STABLE_REVISION) else REVISION
    expected = identity(revision)
    if (revision == REVISION and info.get("adapter") != expected["adapter"]
            and directory == destination(directory.parent.parent, previous=True)):
        expected = identity(previous=True)
    if any(info.get(k) != v for k, v in expected.items()):
        raise ValueError("桥接器或编译工具已更新，请重新编译。")
    if checksum(_file(directory, KERNEL)) != info.get("kernel"):
        raise ValueError("本地编译的 Laplace 内核校验失败。")
    return bridge_data.verify(directory)


def replay(directory, home, request, data):
    """No executable path from the job or from the mutable build directory."""
    job_id = uuid.uuid4().hex
    raw = json.dumps(dict(request=request, data=data), ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    digest = hashlib.sha256(raw.encode()).hexdigest()
    home.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="enhanced-replay-", dir=home) as temp:
        job = Path(temp) / "job.json"
        job.write_text('{"job_id":"' + job_id + '","input_digest":"' + digest + '",' + raw[1:], encoding="utf8")
        env = {key: val for key, val in os.environ.items() if key.upper() in ("WINDIR", "SYSTEMROOT")}
        env.update(HOME=temp, TMPDIR=temp + os.sep, TEMP=temp, TMP=temp, USERPROFILE=temp,
                   LOCALAPPDATA=temp, APPDATA=temp, MAAFGO_LAPLACE_JOB=str(job))
        runner = _file(KIT, RUNNER)
        cmd = [str(runner), "--disable-vm-service", "--non-interactive", "--enable-software-rendering",
               f"--icu-data-file-path={KIT / 'icudtl.dat'}", f"--flutter-assets-dir={directory / 'assets'}",
               str(_file(directory, KERNEL))]
        try:
            subprocess.run(cmd, cwd=KIT, env=env, check=True, timeout=35, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError("Enhanced 桥接器启动失败或超时。") from exc
        output = _file(Path(temp), "result.json")
        if output.stat().st_size > 16 * 1024**2:
            raise ValueError("桥接器返回的数据过大。")
        reply = json.loads(output.read_bytes())
        if (not isinstance(reply, dict) or reply.get("job_id") != job_id or reply.get("input_digest") != digest
                or reply.get("protocol") != 4 or reply.get("mode") != request["mode"]):
            raise ValueError("Enhanced 桥接器响应与请求不一致。")
        return reply
