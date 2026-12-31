"""Build the shared Flutter console locally with Flutter and Apple Command Line Tools."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from desktop.release_version import pubspec_version, release_version
from tools.mac_adb import avo_instances

CONSOLE = ROOT / "console"
RUNNER = CONSOLE / "macos/Runner"
OUTPUT = CONSOLE / "build/local"
NAME = "MaaFgo Console"
RELEASE_NAME = "MaaFgo Enhanced"
PAYLOAD = Path("Contents/Resources/MaaFgo")
BUNDLE_ID = "local.maafgo.enhanced.console"


def flutter_bin():
    # An explicit SDK takes precedence over PATH. The local Chaldea checkout
    # already has a compatible SDK and cached desktop engine on this Mac.
    if os.environ.get("FLUTTER_ROOT"):
        return Path(os.environ["FLUTTER_ROOT"]).expanduser().absolute() / "bin/flutter"
    return Path(shutil.which("flutter") or ROOT.parent / ".chaldea-tools/flutter/bin/flutter")


def run(*command):
    subprocess.run(command, cwd=CONSOLE, check=True)


def assemble(offline):
    sdk = flutter_bin()
    if not sdk.is_file():
        raise SystemExit("请安装带 macOS 引擎的 Flutter 3.50，或用 FLUTTER_ROOT 指向 SDK。")
    run(sdk, "--no-version-check", "pub", "get", "--enforce-lockfile", *(["--offline"] if offline else []))
    root = subprocess.check_output(["xcrun", "--show-sdk-path"], text=True).strip()
    run(sdk, "assemble", "--no-version-check", f"--output={OUTPUT}",
        "-dTargetPlatform=darwin", "-dTargetFile=lib/main.dart", "-dBuildMode=release",
        "-dConfiguration=Release", f"-dDarwinArchs={platform.machine()}", f"-dSdkRoot={root}",
        "-dTreeShakeIcons=false", "-dTrackWidgetCreation=false", "-dDartObfuscation=false",
        "-dAction=build", f"-dSrcRoot={CONSOLE / 'macos'}", "-dXcodeBuildScript=build",
        "release_macos_bundle_flutter_assets")


def configure_avo(root, adb):
    """An Enhanced worker must have its own project root. Seed only one VM."""
    path = root / "config/gui-instances.json"
    if path.exists() or path.is_symlink() or not adb:
        return
    instances = avo_instances(root)
    if not instances:
        return
    vm, port = instances[0]
    profile = {"alias": f"avo{vm}", "root": "..", "layer": "cn",
               "adb": str(Path(adb).absolute()), "device": f"127.0.0.1:{port}",
               "capture": "RawWithGzip", "input": "AdbShell"}
    path.parent.mkdir(exist_ok=True)
    with path.open("x", encoding="utf-8") as f:
        json.dump({"instances": [profile], "maxParallel": 1}, f, ensure_ascii=False, indent=2)
        f.write("\n")


def install_bundle(app, target):
    # Copy to a fresh directory. Merging a release over old Flutter assets can
    # leave files that are absent from the new code signature.
    if target.exists() or target.is_symlink():
        if target.is_symlink() or plistlib.loads((target / "Contents/Info.plist").read_bytes()).get(
                "CFBundleIdentifier") != BUNDLE_ID:
            raise FileExistsError(f"已有其他应用，请先检查 {target}")
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".console-build-") as folder:
        staged = Path(folder) / target.name
        run("ditto", "--norsrc", "--noextattr", app, staged)
        run("codesign", "--verify", "--deep", staged)
        previous = Path(folder) / "previous.app"
        if target.exists():
            target.rename(previous)
        try:
            staged.rename(target)
        except OSError:
            if previous.exists():
                previous.rename(target)
            raise


def package(*, destination=ROOT, minimum_macos="13.0", payload=None):
    from PIL import Image

    # Source builds run beside the checkout. The DMG instead carries a complete
    # runtime sealed inside the app, independent of its name and install location.
    name = RELEASE_NAME if payload is not None else NAME
    target = destination / f"{name}.app"
    release = release_version("macos", "arm64") if payload is not None else None
    version, number = (release.version, release.build) if release else pubspec_version()
    with tempfile.TemporaryDirectory(prefix="MaaFgo-console-") as folder:
        app = Path(folder) / target.name
        contents = app / "Contents"
        for directory in ("MacOS", "Resources", "Frameworks"):
            (contents / directory).mkdir(parents=True)
        info = plistlib.loads((RUNNER / "Info.plist").read_bytes())
        info.update(CFBundleDevelopmentRegion="zh_CN", CFBundleLocalizations=["zh-Hans", "en"],
                    CFBundleName=name, CFBundleExecutable="MaaFgoConsole", CFBundleIdentifier=BUNDLE_ID,
                    CFBundleVersion=str(number), CFBundleShortVersionString=version,
                    NSHumanReadableCopyright="MaaFgo Enhanced contributors",
                    CFBundleIconFile="AppIcon.icns", LSMinimumSystemVersion=minimum_macos)
        (contents / "Info.plist").write_bytes(plistlib.dumps(info))
        with Image.open(ROOT / "assets/resource/icon.png") as icon:
            icon.save(contents / "Resources/AppIcon.icns", format="ICNS")
        cache = CONSOLE / "build/swiftcache"
        cache.mkdir(parents=True, exist_ok=True)
        run("xcrun", "swiftc", "-swift-version", "5", "-parse-as-library", "-O",
            "-target", f"{platform.machine()}-apple-macosx{minimum_macos}", "-F", OUTPUT,
            "-framework", "FlutterMacOS", "-framework", "Cocoa",
            "-Xlinker", "-rpath", "-Xlinker", "@executable_path/../Frameworks",
            "-module-cache-path", cache, *sorted(RUNNER.glob("*.swift")),
            "macos/Flutter/GeneratedPluginRegistrant.swift", "-o", contents / "MacOS/MaaFgoConsole")
        for framework in (OUTPUT / "App.framework", OUTPUT / "FlutterMacOS.framework",
                          *sorted((OUTPUT / "native_assets").glob("*.framework"))):
            dst = contents / "Frameworks" / framework.name
            run("ditto", "--norsrc", "--noextattr", framework, dst)
            run("codesign", "--force", "--sign", "-", "--timestamp=none", dst)
        if release:
            run("ditto", "--norsrc", "--noextattr", payload, app / PAYLOAD)
            release.write(app / PAYLOAD)
        run("codesign", "--force", "--sign", "-", "--timestamp=none", app)
        run("codesign", "--verify", "--deep", "--strict", app)
        install_bundle(app, target)
    print(target)
    return release


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="仅使用本机 Flutter 缓存")
    parser.add_argument("--reuse-frameworks", action="store_true", help="仅改动 Swift 时复用已编译的 Dart 代码")
    args = parser.parse_args()
    if sys.platform != "darwin" or Path(sys.prefix).resolve() != (ROOT / ".venv").resolve():
        parser.error("请在 Mac 上用项目的 .venv/bin/python 运行此脚本。")
    if not args.reuse_frameworks:
        assemble(args.offline)
    package()
    configure_avo(ROOT, shutil.which("adb"))


if __name__ == "__main__":
    main()
