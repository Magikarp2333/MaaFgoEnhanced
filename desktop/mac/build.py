"""Build the Windows project's MXU frontend locally and run against this checkout."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import sysconfig
import tempfile

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from tools.mac_adb import avo_instances
from tools.mxu_runtime import configure_agent

VERSION = "1.13.10"
REVISION = "feb711d8e18f879a56c3144112765b1ba7253507"
REPOSITORY = "https://github.com/xlxyvergil/MXU-scan_select-.git"
IDENTIFIER = "local.maafgo.enhanced.mxu"
SOURCE = ROOT / "build/mac/mxu"
BINARY = SOURCE / "src-tauri/target/release/mxu"
PATCH = Path(__file__).with_name("mxu.patch").resolve()
NAME = "MaaFgo MXU"


def build_mxu():
    def run(*args, **kwargs):
        subprocess.run(args, cwd=SOURCE, check=True, **kwargs)

    if not SOURCE.exists():
        SOURCE.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--branch", f"v{VERSION}", "--depth", "1",
                        REPOSITORY, SOURCE], check=True)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=SOURCE, text=True).strip()
    if revision != REVISION:
        raise RuntimeError(f"MXU 版本不匹配，请移走 {SOURCE} 再重试")
    applied = subprocess.run(["git", "apply", "--check", "--reverse", PATCH],
                             cwd=SOURCE, stderr=subprocess.DEVNULL)
    if applied.returncode:
        run("git", "apply", PATCH)
    # Upstream applies the release tag to its manifests before building.
    for filename, prefix in (
        ("package.json", '"version": '), ("src-tauri/tauri.conf.json", '"version": '),
        ("src-tauri/Cargo.toml", "version = "),
        ("src-tauri/Cargo.lock", 'name = "mxu"\nversion = '),
    ):
        path = SOURCE / filename
        text = path.read_text(encoding="utf-8")
        old, new = prefix + '"0.1.0"', prefix + f'"{VERSION}"'
        if new not in text:
            if old not in text:
                raise RuntimeError(f"无法识别 MXU 版本字段 {path}")
            path.write_text(text.replace(old, new, 1), encoding="utf-8")
    run("npx", "--yes", "pnpm@10.28.0", "install", "--frozen-lockfile", "--ignore-scripts")
    conf = {"identifier": IDENTIFIER, "build": {"beforeBuildCommand": "npm run build"},
            "bundle": {"macOS": {"minimumSystemVersion": "13.0"}}}
    run("node_modules/.bin/tauri", "build", "--ci", "--no-bundle", "--config",
        json.dumps(conf), "--", "--locked",
        env={**os.environ, "CARGO_PROFILE_RELEASE_DEBUG": "0", "CARGO_PROFILE_RELEASE_OPT_LEVEL": "1"})


def link(path, source, *, absolute=False):
    """Rebuild links we own without replacing a user's files."""
    target = str(source) if absolute else os.path.relpath(source, path.parent)
    if path.is_symlink():
        if os.readlink(path) == target:
            return
        if not absolute:
            raise FileExistsError(f"已有其他链接，请先检查 {path}")
        path.unlink()
    elif path.exists():
        raise FileExistsError(f"已有文件或目录，请先检查 {path}")
    path.symlink_to(target, target_is_directory=source.is_dir())


def initial_profile(interface, instances):
    profiles = []
    for vm, port in instances or [(None, None)]:
        profile = {
            "id": f"avo{vm}" if vm else "adb",
            "name": f"Avo VM {vm} · {port}" if vm else "Android · ADB",
            "controllerName": next(c["name"] for c in interface["controller"] if c["type"] == "Adb"),
            "resourceName": interface["resource"][0]["name"],
            "tasks": [{"id": f"shot{vm or 1}", "taskName": "截图", "enabled": True, "optionValues": {}}],
        }
        if port:
            address = f"127.0.0.1:{port}"
            profile["savedDevice"] = {"adbDeviceName": address, "adbDeviceAddress": address}
        profiles.append(profile)
    return {"version": "1.0", "presetInitialized": True, "instances": profiles,
            "lastActiveInstanceId": profiles[0]["id"],
            "settings": {"theme": "system", "language": "zh-CN", "tcpCompatMode": True,
                         "skinBbDubaiAnimated": False, "windowSize": {"width": 1200, "height": 730},
                         "webServerEnabled": False, "allowLanAccess": False,
                         "autoRunOnLaunch": False, "helpImproveSoftware": False,
                         "mirrorChyan": {"cdk": "", "channel": "stable", "autoUpdateEnabled": False}}}


def prepare_runtime(root, packages, adb):
    local = root / "build/mac"
    libraries = local / "maafw"
    libraries.mkdir(parents=True, exist_ok=True)
    for item in (packages / "maa/bin").iterdir():
        link(libraries / item.name, item)
    link(libraries / "MaaAgentBinary", packages / "MaaAgentBinary")
    link(libraries / "adb", adb, absolute=True)
    link(root / "maafw", libraries)
    for name in ("tasks", "options", "i18n", "resource", "Announcement.md"):
        link(root / name, root / "assets" / name)

    interface = json.loads((root / "assets/interface.json").read_text(encoding="utf-8"))
    configure_agent(interface, "darwin", python="./.venv/bin/python")
    # Never let the upstream binary updater overwrite the source checkout.
    for field in ("github", "mirrorchyan_rid", "mirrorchyan_multiplatform"):
        interface.pop(field, None)
    interface["version"] += "-local"
    for folder in ("config/Battle", "BBchannel/settings"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    generated = local / "interface.json"
    generated.write_text(json.dumps(interface, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    link(root / "interface.json", generated)
    profile = root / "config" / f'mxu-{interface["name"]}.json'
    if not profile.exists():
        profile.parent.mkdir(exist_ok=True)
        with profile.open("x", encoding="utf-8") as f:
            json.dump(initial_profile(interface, avo_instances(root)), f, ensure_ascii=False, indent=2)


def package():
    from PIL import Image

    target = ROOT / f"{NAME}.app"
    if target.exists():
        with (target / "Contents/Info.plist").open("rb") as f:
            if plistlib.load(f).get("CFBundleIdentifier") != IDENTIFIER:
                raise FileExistsError(f"请先移走旧版应用 {target}")
    # Sign outside iCloud-backed Documents to avoid Finder metadata in the seal.
    with tempfile.TemporaryDirectory(prefix="MaaFgo-") as tmp:
        bundle = Path(tmp) / target.name
        contents = bundle / "Contents"
        (contents / "MacOS").mkdir(parents=True)
        (contents / "Resources").mkdir()
        with (contents / "Info.plist").open("wb") as f:
            plistlib.dump({"CFBundleName": NAME, "CFBundleExecutable": "mxu",
                           "CFBundleIdentifier": IDENTIFIER, "CFBundleIconFile": "AppIcon.icns",
                           "CFBundlePackageType": "APPL", "CFBundleVersion": VERSION,
                           "CFBundleShortVersionString": VERSION, "LSMinimumSystemVersion": "13.0",
                           "CFBundleDevelopmentRegion": "zh_CN", "NSHighResolutionCapable": True,
                           "NSPrincipalClass": "NSApplication"}, f)
        with Image.open(ROOT / "assets/resource/icon.png") as icon:
            icon.save(contents / "Resources/AppIcon.icns", format="ICNS")
        shutil.copyfile(SOURCE / "LICENSE", contents / "Resources/MXU-LICENSE")
        shutil.copy(BINARY, contents / "MacOS/mxu")
        subprocess.run(["codesign", "--force", "--sign", "-", bundle], check=True)
        subprocess.run(["codesign", "--verify", "--strict", bundle], check=True)
        subprocess.run(["ditto", bundle, target], check=True)
        subprocess.run(["codesign", "--verify", target], check=True)
        print(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reuse-binary", action="store_true", help="复用已编译的本地 MXU")
    args = parser.parse_args()
    adb = shutil.which("adb")
    if sys.platform != "darwin" or not adb or Path(sys.prefix).resolve() != (ROOT / ".venv").resolve():
        parser.error("请在已安装 adb 的 macOS 上使用项目的 .venv/bin/python")
    if not args.reuse_binary:
        build_mxu()
    prepare_runtime(ROOT, Path(sysconfig.get_path("purelib")), Path(adb).absolute())
    package()


if __name__ == "__main__":
    main()
