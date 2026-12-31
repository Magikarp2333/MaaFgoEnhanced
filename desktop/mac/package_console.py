"""Package the staged Flutter console as a portable Apple Silicon disk image."""
import argparse
import hashlib
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile

from desktop.mac import build_console, opencv

FOLDER = "MaaFgo Enhanced"
INSTALLER = "安装到个人应用程序.command"
ARTIFACT = "MaaFgoEnhanced-macOS-arm64.dmg"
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
    for binary in native_python_files(runtime):
        # Some universal wheels (e.g. protobuf) sign only their arm64 slice.
        if subprocess.check_output(["lipo", "-archs", binary]).strip() != b"arm64":
            run("lipo", binary, "-thin", "arm64", "-output", binary)
        if subprocess.run(["codesign", "--display", binary], stderr=subprocess.DEVNULL).returncode:
            run("codesign", "--sign", "-", "--timestamp=none", binary)


def verify_installation(root):
    app = root / f"{build_console.NAME}.app"
    runtime = root / "python"
    for tree in (app, runtime):
        for link in tree.rglob("*"):
            if link.is_symlink() and (link.readlink().is_absolute()
                                      or not link.resolve(strict=True).is_relative_to(tree)):
                raise ValueError(f"Non-portable link: {link}")
    run("codesign", "--verify", "--deep", "--strict", app)
    # Xcode 16's lipo treats every argument after -verify_arch as an architecture.
    run("lipo", app / "Contents/MacOS/MaaFgoConsole", "-verify_arch", "arm64")
    for framework in (app / "Contents/Frameworks").glob("*.framework"):
        run("lipo", framework / framework.stem, "-verify_arch", "arm64")
    for binary in native_python_files(runtime):
        run("lipo", binary, "-verify_arch", "arm64")
        run("codesign", "--verify", "--strict", binary)
    with tempfile.TemporaryDirectory(dir=root, prefix=".writable-"):
        pass


def install_image(dmg, work):
    run("hdiutil", "verify", dmg)
    run("codesign", "--verify", "--strict", dmg)
    mount = work / "mount"
    mount.mkdir()
    installed = work / "installed"
    run("hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen", "-mountpoint", mount, dmg)
    try:
        # Exercise the user-facing installer without touching the builder's home.
        run("/usr/bin/env", f"HOME={work}", mount / INSTALLER)
    finally:
        run("hdiutil", "detach", mount)
    (work / "Applications" / FOLDER).rename(installed)
    verify_installation(installed)


def build(work, *, offline=False):
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise RuntimeError("Use an Apple Silicon macOS runner and native Python")
    root = work / "stage"
    build_console.assemble(offline=offline)
    # Keep the published minimum separate from the local source build target.
    build_console.package(destination=root, minimum_macos="15.0")
    bundle_python(root, work / "python.tar.gz")
    output = work / "output"
    output.mkdir()
    dmg = output / ARTIFACT
    # Moving the stage invalidates any references to the original build path.
    source = work / "image"
    source.mkdir()
    root.rename(source / FOLDER)
    shutil.copyfile(Path(__file__).with_name("安装说明.txt"), source / "安装说明.txt")
    shutil.copyfile(Path(__file__).with_name(INSTALLER), source / INSTALLER)
    (source / INSTALLER).chmod(0o755)
    # HFS+ adds FinderInfo to Flutter's .otf files and breaks strict signature checks.
    run("hdiutil", "create", "-volname", FOLDER, "-fs", "APFS", "-format", "UDZO",
        "-srcfolder", source, dmg)
    run("codesign", "--sign", "-", "--timestamp=none", dmg)
    install_image(dmg, work)
    opencv.verify(work / "installed/python/python3")
    (output / f"{ARTIFACT}.sha256").write_text(f"{sha256(dmg)}  {ARTIFACT}\n", encoding="ascii")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--offline", action="store_true", help="Only use cached Flutter packages")
    args = parser.parse_args()
    build(args.work.resolve(strict=True), offline=args.offline)
