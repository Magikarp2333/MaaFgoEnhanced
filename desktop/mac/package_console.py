"""Build a signed, drag-installable Apple Silicon app and verify it off the DMG."""
import argparse
import hashlib
import os
from pathlib import Path
import platform
import plistlib
import subprocess
import sys
import tarfile

from desktop.mac import build_console, opencv, signing
from desktop.release_version import release_version

APP = f"{build_console.RELEASE_NAME}.app"
PAYLOAD = build_console.PAYLOAD
# Astral python-build-standalone 20261215, install_only_stripped, aarch64-apple-darwin.
PYTHON_SHA256 = "608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255"


def run(*args):
    subprocess.run(args, check=True)


def sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def native_python_files(runtime):
    yield runtime / "bin/python3.12"
    for path in (runtime / "lib").rglob("*"):
        # MaaAgentBinary also ships Android minicap.so files for the device.
        if path.suffix in {".so", ".dylib"} and "MaaAgentBinary" not in path.parts:
            yield path


def bundle_python(root, archive):
    if sha256(archive) != PYTHON_SHA256:
        raise ValueError("Unexpected Python archive SHA-256")
    with tarfile.open(archive) as source:
        source.extractall(root, filter="data")
    runtime = root / "python"
    executable = runtime / "bin/python3.12"
    (runtime / "python3").symlink_to("bin/python3.12")
    original = set(executable.parent.iterdir())
    run(executable, "-I", "-B", "-m", "pip", "install", "--disable-pip-version-check",
        "--no-compile", "--only-binary=:all:", opencv.wheel(), "-r", root / "requirements.txt")
    # pip generates optional CLI scripts (f2py, etc.) with absolute shebangs.
    for script in set(executable.parent.iterdir()) - original:
        script.unlink()
    # pip records the builder's absolute path for the locally compiled wheel.
    for origin in (runtime / "lib").glob("python*/site-packages/opencv*dist-info/direct_url.json"):
        origin.unlink()
    for binary in native_python_files(runtime):
        # Some universal wheels (e.g. protobuf) sign only their arm64 slice.
        if subprocess.check_output(["lipo", "-archs", binary]).strip() != b"arm64":
            run("lipo", binary, "-thin", "arm64", "-output", binary)
        if subprocess.run(["codesign", "--display", binary], stderr=subprocess.DEVNULL).returncode:
            run("codesign", "--sign", "-", "--timestamp=none", binary)


def verify_installation(app):
    root = app / PAYLOAD
    runtime = root / "python"
    for tree in (app, runtime):
        for link in tree.rglob("*"):
            if link.is_symlink() and (link.readlink().is_absolute()
                                      or not link.resolve(strict=True).is_relative_to(tree)):
                raise ValueError(f"Non-portable link: {link}")
    for entry in ("console/macos_data.py", "console/stdio_host.py", "agent/project_mcp.py",
                  "assets/interface.json", "python/python3"):
        if not (root / entry).is_file():
            raise FileNotFoundError(root / entry)
    run("codesign", "--verify", "--deep", "--strict", app)
    # Xcode 16's lipo treats every argument after -verify_arch as an architecture.
    run("lipo", app / "Contents/MacOS/MaaFgoConsole", "-verify_arch", "arm64")
    for framework in (app / "Contents/Frameworks").glob("*.framework"):
        run("lipo", framework / framework.stem, "-verify_arch", "arm64")
    for binary in native_python_files(runtime):
        run("lipo", binary, "-verify_arch", "arm64")
        run("codesign", "--verify", "--strict", binary)


def copy_from_image(mount, installed):
    visible = {item.name for item in mount.iterdir() if not item.name.startswith(".")}
    link = mount / "Applications"
    if (visible != {APP, "Applications"} or not link.is_symlink()
            or link.readlink() != Path("/Applications") or (mount / APP).is_symlink()):
        raise ValueError("The disk image must contain only the app and the Applications shortcut")
    installed.mkdir()
    run("ditto", mount / APP, installed / APP)


def arrange_icons(source):
    """Use Finder's native icon view without opening a GUI on the CI runner."""
    from ds_store import DSStore

    (source / "Applications").symlink_to("/Applications", target_is_directory=True)
    with DSStore.open(str(source / ".DS_Store"), "w+") as store:
        store["."]["vSrn"] = ("long", 1)
        store["."]["vstl"] = ("type", b"icnv")
        store["."]["bwsp"] = {
            "WindowBounds": "{{180, 160}, {560, 270}}", "ShowSidebar": False,
            "ShowToolbar": False, "ShowPathbar": False, "ShowStatusBar": False,
        }
        store["."]["icvp"] = {
            "viewOptionsVersion": 1, "arrangeBy": "none", "backgroundType": 0,
            "iconSize": 104.0, "textSize": 13.0, "labelOnBottom": True,
            "showIconPreview": True, "showItemInfo": False,
        }
        store[APP]["Iloc"] = (146, 113)
        store["Applications"]["Iloc"] = (414, 113)


def install_image(dmg, work):
    run("hdiutil", "verify", dmg)
    run("codesign", "--verify", "--strict", dmg)
    mount = work / "mount"
    mount.mkdir()
    installed = work / "installed"
    run("hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen", "-mountpoint", mount, dmg)
    try:
        copy_from_image(mount, installed)
    finally:
        run("hdiutil", "detach", mount)
    verify_installation(installed / APP)


def build(work, *, offline=False, prepare_only=False):
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise RuntimeError("Use an Apple Silicon macOS runner and native Python")
    config = None if prepare_only else signing.credentials()
    root = work / "stage"
    build_console.assemble(offline=offline)
    bundle_python(root, work / "python.tar.gz")
    prepare_image(work)
    if not prepare_only:
        seal_image(work, config)
        check_image(work, signed=config is not None)


def create_image(work):
    """Build locally from an already assembled console and staged runtime."""
    config = signing.credentials()
    prepare_image(work)
    seal_image(work, config)
    check_image(work, signed=config is not None)


def prepare_image(work):
    source = work / "image"
    source.mkdir()
    build_console.package(destination=source, minimum_macos="15.0", payload=work / "stage")
    arrange_icons(source)


def seal_image(work, config):
    source = work / "image"
    app = source / APP
    release = release_version("macos", "arm64")
    release.verify(app / PAYLOAD)
    output = work / "output"
    output.mkdir()
    dmg = output / release.filename
    with signing.identity(config) as keychain:
        if keychain is not None:
            for framework in (app / "Contents/Frameworks").glob("*.framework"):
                signing.sign(framework, keychain)
            signing.sign(app, keychain)
            run("/usr/bin/codesign", "--verify", "--deep", "--strict", app)
        # HFS+ adds FinderInfo to Flutter's .otf files and breaks strict signature checks.
        run("/usr/bin/hdiutil", "create", "-volname", f"安装 {build_console.RELEASE_NAME}", "-fs", "APFS",
            "-format", "UDZO", "-srcfolder", source, dmg)
        if keychain is not None:
            signing.sign(dmg, keychain)
        else:
            run("codesign", "--sign", "-", "--timestamp=none", dmg)


def check_image(work, *, signed):
    # No private key is needed for verification or for executing packaged code.
    release = release_version("macos", "arm64")
    output = work / "output"
    dmg = output / release.filename
    if signed:
        signing.verify_leaf(dmg)
    install_image(dmg, work)
    installed = work / "installed" / APP
    if signed:
        signing.verify_leaf(installed)
        for framework in (installed / "Contents/Frameworks").glob("*.framework"):
            signing.verify_leaf(framework)
        print("macOS certificate SHA-256:", sha256(signing.CERTIFICATE))
    release.verify(installed / PAYLOAD)
    info = plistlib.loads((installed / "Contents/Info.plist").read_bytes())
    if (info["CFBundleVersion"], info["CFBundleShortVersionString"]) != (str(release.build), release.version):
        raise ValueError("App 内部版本与发布版本不一致")
    opencv.verify(installed / PAYLOAD / "python/python3")
    (output / f"{dmg.name}.sha256").write_text(f"{sha256(dmg)}  {dmg.name}\n", encoding="ascii")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--offline", action="store_true", help="Only use cached Flutter packages")
    parser.add_argument("--phase", choices=("prepare", "sign", "check"))
    args = parser.parse_args()
    work = args.work.resolve(strict=True)
    if args.phase == "sign":
        seal_image(work, signing.credentials())
    elif args.phase == "check":
        check_image(work, signed=os.environ.get("MAAFGO_MAC_REQUIRE_SIGNING") == "1")
    else:
        build(work, offline=args.offline, prepare_only=args.phase == "prepare")
