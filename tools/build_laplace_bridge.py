"""Prepare the shared Android entry or build the desktop compiler kit and a local kernel.

No build script or dependency manifest from the downloaded archive is executed.
The frozen dependency graph is resolved on the packaging host, before distribution.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import url2pathname, urlopen
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from agent.battle_editor.farm import bridge
from agent.battle_editor.farm.bridge import ADAPTER, REVISION, SOURCE_SHA, SOURCE_SIZE, SOURCE_URL


def _sdk(flutter):
    configured = flutter or os.environ.get("FLUTTER_ROOT")
    executable = shutil.which("flutter")
    sdk = Path(configured) if configured else (
        Path(executable).resolve().parents[1] if executable else ROOT.parent / ".chaldea-tools/flutter")
    if not (sdk / "bin/cache/dart-sdk").is_dir():
        raise ValueError("请先准备 Flutter SDK 或使用自带编译工具的 Enhanced 安装包。")
    return sdk.resolve()


def _packages(work, flutter, offline):
    for name in ("pubspec.yaml", "pubspec.lock"):
        shutil.copyfile(ADAPTER / name, work / name)
    cmd = [flutter / "bin" / ("flutter.bat" if os.name == "nt" else "flutter"),
           "--no-version-check", "--suppress-analytics", "pub", "get", "--enforce-lockfile"]
    if offline:
        cmd.append("--offline")
    subprocess.run(cmd, cwd=work, check=True, timeout=900, stdout=subprocess.DEVNULL)
    return json.loads((work / ".dart_tool/package_config.json").read_bytes())


def _pack_dependencies(work, config, dest):
    # Only library sources and notices are needed by the frontend server. Do not ship
    # plugin binaries, native build hooks, platform projects or a developer's pub cache.
    packages = []
    with zipfile.ZipFile(dest, "x", zipfile.ZIP_DEFLATED, compresslevel=5) as bundle:
        for row in config["packages"]:
            name = row["name"]
            if name == "chaldea":
                packages.append(dict(row, rootUri="../"))
                continue
            loc = urlsplit(row["rootUri"])
            base = (work / ".dart_tool" / url2pathname(loc.path)).resolve()
            if loc.scheme not in ("", "file") or loc.netloc or not base.is_dir():
                raise ValueError(f"依赖路径错误 {name}")
            if not (base / "lib").is_dir():
                continue  # platform-only plugin without a Dart library
            prefix = f"deps/{name}/"
            for file in sorted((base / "lib").rglob("*.dart")):
                if not file.resolve().is_relative_to(base):
                    raise ValueError(f"依赖路径重定向 {name}")
                bundle.write(file, prefix + file.relative_to(base).as_posix())
            for file in base.iterdir():
                if file.is_file() and file.name.upper().startswith(("LICENSE", "COPYING", "NOTICE", "AUTHORS")):
                    bundle.write(file, prefix + file.name)
            packages.append(dict(row, rootUri="../" + prefix))
        bundle.writestr(".dart_tool/package_config.json", json.dumps(dict(configVersion=2, packages=packages)))


def make_kit(output, *, flutter=None, offline=False):
    """Build-machine step. No Chaldea code, player data or combat snapshots in the kit."""
    sdk = _sdk(flutter)
    cache = sdk / "bin/cache"
    engines = cache / "artifacts/engine"
    arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"
    host = {"darwin": "darwin-x64", "win32": f"windows-{arch}", "linux": f"linux-{arch}"}[sys.platform]
    runner = engines / host
    if not (runner / bridge.RUNNER).exists() and sys.platform == "win32":
        runner = engines / "windows-x64"
    output = output.absolute()
    if output.exists() or output.resolve() != output:
        raise ValueError(f"编译工具目标目录已存在或重定向 {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        work = Path(temp)
        package = work / "kit"
        package.mkdir()
        config = _packages(work, sdk, offline)
        _pack_dependencies(work, config, package / "packages.zip")
        files = {
            bridge.COMPILER: cache / "dart-sdk/bin" / bridge.COMPILER,
            bridge.SNAPSHOT: cache / "dart-sdk/bin/snapshots" / bridge.SNAPSHOT,
            bridge.RUNNER: runner / bridge.RUNNER,
            "icudtl.dat": runner / "icudtl.dat",
            "Flutter-LICENSE": sdk / "LICENSE",
            "Dart-LICENSE": cache / "dart-sdk/LICENSE",
            "Sky-LICENSE": cache / "pkg/sky_engine/LICENSE",
        }
        for item in (engines / "common/flutter_patched_sdk").glob("*.dill"):
            files["sdk/" + item.name] = item
        for item in runner.iterdir():
            if item.name.lower().startswith("license.") and item.is_file():
                files[item.name] = item
        for name, source in files.items():
            target = package / name
            target.parent.mkdir(exist_ok=True)
            shutil.copy(source, target)
        if sys.platform == "darwin":
            for name in (bridge.RUNNER, bridge.COMPILER):
                subprocess.run(["/usr/bin/codesign", "--verify", "--strict", package / name], check=True)
        manifest = dict(engine=(cache / "engine.stamp").read_text().strip(),
                        packages=bridge.checksum(ADAPTER / "pubspec.lock"),
                        files={name: bridge.checksum(package / name) for name in sorted([*files, "packages.zip"])})
        (package / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf8")
        package.rename(output)


def prepare_source(archive, work, *, revision=REVISION):
    """Extract only verified Dart source and upstream notices. Never run an upstream installer."""
    if revision not in bridge.SOURCES:
        raise ValueError("此源码尚未通过兼容性验证。")
    size, digest = bridge.SOURCES[revision]
    with archive.open("rb") as stream:
        if os.fstat(stream.fileno()).st_size != size or hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError("Chaldea 官方源码版本或 SHA-256 不匹配。")
        stream.seek(0)
        with zipfile.ZipFile(stream) as bundle:
            prefix = "chaldea-" + revision + "/"
            for item in bundle.infolist():
                name = item.filename.removeprefix(prefix)
                if name == item.filename or item.is_dir():
                    continue
                if name not in ("LICENSE", "CONTRIBUTORS", "README.md") and not (
                        name.startswith("lib/") and name.endswith(".dart")):
                    continue
                path = work / name
                if not path.resolve().is_relative_to(work) or path.resolve() != path:
                    raise ValueError("源码路径无效。")
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as dest, bundle.open(item) as src:
                    shutil.copyfileobj(src, dest)
    lib = work / "lib"

    def change(name, before, after):
        file = lib / name
        text = file.read_text(encoding="utf8")
        if text.count(before) != 1:
            raise ValueError(f"不兼容的 Chaldea 源码 {name}")
        file.write_text(text.replace(before, after), encoding="utf8")

    change("packages/ads/ads.dart", " if (dart.library.io) 'ad_mobile.dart'", "")
    if revision == REVISION:
        for name in ("app_window.dart", "desktop_updater.dart"):
            change("app/tools/" + name, "window_manager/window_manager.dart", "window_manager/legacy.dart")
    # The optional material-farming JS optimizer is unrelated to battle simulation.
    # Keep it unavailable rather than registering a native JS plugin in the runner.
    (lib / "packages/js_engine/js_engine_io.dart").write_text("""
import 'js_engine_interface.dart';
class JsEngine implements JsEngineInterface {
  @override Future<void> init([Function? callback]) async => throw UnsupportedError('JS');
  @override Future<void> ensureInitiated() async => throw UnsupportedError('JS');
  @override Future<String?> eval(String command, {String? name}) async => throw UnsupportedError('JS');
  @override void dispose() {}
}
""", encoding="utf8")
    dest = lib / "maafgo"
    dest.mkdir()
    for source in ADAPTER.glob("*.dart"):
        shutil.copyfile(source, dest / source.name)


def prepare_android(output, source=None, *, flutter=None, offline=False):
    sdk = _sdk(flutter)
    output = output.resolve()
    output.parent.mkdir(exist_ok=True, parents=True)
    if output.exists():
        raise FileExistsError(output)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        if source is None:
            if offline:
                raise ValueError("离线构建需要 --source 指定已下载的官方 ZIP。")
            source = Path(temp) / "upstream.zip"
            with urlopen(SOURCE_URL, timeout=90) as response:
                source.write_bytes(response.read(SOURCE_SIZE + 1))
        work = Path(temp) / "android"
        work.mkdir()
        prepare_source(source, work)
        _packages(work, sdk, offline)
        work.rename(output)


def compile_kernel(work, output, checkpoint):
    kit = bridge.KIT
    with zipfile.ZipFile(kit / "packages.zip") as bundle:
        for item in bundle.infolist():
            checkpoint()
            if not item.filename.startswith(("deps/", ".dart_tool/")) or ".." in item.filename.split("/"):
                raise ValueError("依赖目录无效。")
            bundle.extract(item, work)
    output.parent.mkdir(exist_ok=True, parents=True)
    command = [kit / bridge.COMPILER, kit / bridge.SNAPSHOT, "--sdk-root", kit / "sdk",
               "--target=flutter", "--no-print-incremental-dependencies", "--packages=.dart_tool/package_config.json",
               f"--output-dill={output}", "--verbosity=error", "package:chaldea/maafgo/main.dart"]
    checkpoint()
    with (work / "compiler.log").open("w+b") as log:
        with subprocess.Popen(command, cwd=work, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
            try:
                deadline = time.monotonic() + 300
                while process.poll() is None:
                    checkpoint()
                    if time.monotonic() > deadline:
                        raise ValueError("编译超时，请关闭其他高负载任务后重试。")
                    time.sleep(0.15)
            finally:
                if process.poll() is None:
                    process.kill()
        if process.returncode or not output.exists() or not output.stat().st_size:
            log.seek(0)
            reason = log.read(1200).decode("utf8", "replace").replace(str(work), ".")
            raise ValueError("编译 Chaldea 失败 " + reason[:700])


def build(archive, base, *, revision=REVISION, checkpoint=lambda: None, report=lambda message, received: None):
    """Compile in isolation and publish only after a successful end-to-end startup."""
    from agent.battle_editor.farm import bridge_data

    checkpoint()
    bridge.verify_kit(compile=True)
    target = bridge.destination(base, revision)
    if target.exists():
        bridge.verify(target)
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".bridge-", dir=target.parent) as stage, \
            tempfile.TemporaryDirectory(prefix="mfe-") as temp:
        package, work = Path(stage) / "release", Path(temp).resolve()
        report("正在校验并准备 Chaldea 源码", 0)
        prepare_source(archive, work, revision=revision)
        bridge_data.install(package, checkpoint=checkpoint, progress=lambda n: report("正在下载公开战斗常量", n))
        report("正在编译 Chaldea 和 Enhanced 桥接器", bridge_data.SIZE)
        output = package / bridge.KERNEL
        compile_kernel(work, output, checkpoint)
        checkpoint()
        report("正在加载和验证模拟引擎", bridge_data.SIZE)
        metadata = dict(bridge.identity(revision), kernel=bridge.checksum(output))
        (package / "manifest.json").write_text(json.dumps(metadata, indent=2), encoding="utf8")
        bridge.verify(package, revision=revision)
        probe = bridge.replay(package, work, dict(protocol=4, mode="probe"), {})
        if probe.get("success") is not True:
            raise ValueError("桥接器自检失败 " + str(probe.get("message", ""))[:170])
        checkpoint()
        if target.exists() or bridge.destination(base, revision) != target:
            raise ValueError("组件目录或版本已改变，原有文件已保留。")
        package.rename(target)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--kit", type=Path, help="Build the portable desktop compiler kit into a new directory")
    mode.add_argument("--prepare-android", type=Path, help="Prepare the official sources for Flutter AOT")
    parser.add_argument("--flutter", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    if args.kit:
        make_kit(args.kit, flutter=args.flutter, offline=args.offline)
    else:
        prepare_android(args.prepare_android, args.source, flutter=args.flutter, offline=args.offline)


if __name__ == "__main__":
    main()
