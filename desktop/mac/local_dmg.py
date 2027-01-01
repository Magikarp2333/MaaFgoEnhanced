"""Build a signed Enhanced DMG from an isolated snapshot of this Mac's main branch."""
import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "build/mac"
REPO = "Magikarp2333/MaaFgoEnhanced"
BACKUP = Path.home() / "Library/Application Support/MaaFgo Enhanced Desktop Signing"
PYTHON_URL = ("https://releases.astral.sh/github/python-build-standalone/releases/download/20261215/"
              "cpython-3.12.16%2B20261215-aarch64-apple-darwin-install_only_stripped.tar.gz")


def run(*args, cwd=ROOT):
    subprocess.run(args, cwd=cwd, check=True)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def run_number(rows, commit):
    numbers = [row["run_number"] for row in rows
               if row.get("head_sha") == commit and row.get("head_branch") == "main"
               and row.get("event") == "push" and row.get("path") == ".github/workflows/packages.yml"
               and type(row.get("run_number")) is int and 1 <= row["run_number"] <= 65535]
    return max(numbers, default=None)


def lookup_build(commit):
    # Match Windows by the full revision, never by the most recent run or tag.
    url = f"repos/{REPO}/actions/workflows/packages.yml/runs?head_sha={commit}&branch=main&event=push"
    for attempt in range(12):
        if attempt:
            time.sleep(5)
        result = subprocess.check_output(["gh", "api", "--hostname", "github.com", url], cwd=ROOT)
        number = run_number(json.loads(result)["workflow_runs"], commit)
        if number:
            return number
    raise ValueError("未找到此提交的 main 推送构建。请检查推送结果或用 --build 指定对应的构建号。")


def credential(name):
    filename = {"macos": "macos.p12", "update": "update.pem"}[name]
    path = BACKUP / filename
    if (path.resolve(strict=True) != path or not path.is_file()
            or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077):
        raise ValueError(f"本机签名备份路径或权限异常：{filename}")
    password = subprocess.check_output(
        ["/usr/bin/security", "find-generic-password", "-a", REPO,
         "-s", f"MaaFgo Enhanced {name} signing", "-w"]).rstrip(b"\n")
    if not password:
        raise ValueError("签名密码为空")
    return path.read_bytes(), password


def prepare_runtime(work, package):
    folder = CACHE / "runtime"
    folder.mkdir(parents=True, exist_ok=True)
    cached = folder / f"python-{package.PYTHON_SHA256[:16]}.tar.gz"
    if not cached.exists() or package.sha256(cached) != package.PYTHON_SHA256:
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            download = Path(tmp) / "python.tar.gz"
            run("/usr/bin/curl", "-fsSL", "--proto", "=https", "--retry", "3",
                "-o", download, PYTHON_URL)
            if package.sha256(download) != package.PYTHON_SHA256:
                raise ValueError("便携 Python 的 SHA-256 校验失败")
            download.replace(cached)
    # bundle_python independently rechecks the hash before extraction.
    shutil.copyfile(cached, work / "python.tar.gz")


@contextmanager
def snapshot(commit):
    # A private clone keeps local config, untracked files and concurrent edits
    # out of both Flutter compilation and the checkout-index payload.
    with tempfile.TemporaryDirectory(prefix="mfe-dmg-", dir="/private/tmp") as tmp:
        work = Path(tmp)
        source = work / "source"
        run("git", "clone", "-q", "--shared", "--no-checkout", ROOT, source)
        run("git", "-c", "core.hooksPath=/dev/null", "checkout", "-q", "--detach", commit, cwd=source)
        (source / "build/mac").mkdir(parents=True, exist_ok=True)
        (CACHE / "opencv").mkdir(parents=True, exist_ok=True)
        (source / "build/mac/opencv").symlink_to(CACHE / "opencv", target_is_directory=True)
        yield work, source


def publish(output, dest, filename):
    # Only export the three verified files, preserving sibling platform packages.
    names = [filename + suffix for suffix in ("", ".sha256", ".sig")]
    if dest.is_symlink():
        raise ValueError("输出目录不能是符号链接")
    dest.mkdir(parents=True, exist_ok=True)
    if any((dest / n).exists() or (dest / n).is_symlink() for n in names):
        raise FileExistsError("同名产物已存在，未覆盖。请指定其他 --output 目录。")
    created = []
    try:
        with tempfile.TemporaryDirectory(dir=dest) as tmp:
            for name in names:
                shutil.copyfile(output / name, Path(tmp) / name)
            for name in names:
                os.link(Path(tmp) / name, dest / name)
                created.append(dest / name)
    except BaseException:
        for path in reversed(created):
            path.unlink(missing_ok=True)
        raise


def build(work, source, dest, offline):
    # The command runs in an isolated interpreter. Load tooling only from
    # the selected revision. The original checkout may change during a build.
    sys.path.insert(0, str(source))
    from desktop import sign_updates
    from desktop.mac import build_console, package_console as package
    from desktop.release_version import release_version
    from tools import build_laplace_bridge, stage_console, verify_console
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    release = release_version("macos", "arm64")
    print(f"正在本机编译 {release.filename}")
    if (dest / release.filename).exists():
        sign_updates.verify(dest, release)
        print("已有匹配的签名安装包，已重新验签。")
        return
    prepare_runtime(work, package)
    run(sys.executable, "-B", "-m", "unittest", "desktop.test_release_version",
        "desktop.test_update_feed", "desktop.test_desktop_update", "desktop.test_sign_updates", cwd=source)
    run(sys.executable, "-B", "-m", "unittest", "discover", "-s", "desktop/mac", cwd=source)
    stage_console.stage(source, work / "stage")
    build_laplace_bridge.make_kit(work / "stage/tools/laplace-kit", offline=offline)
    package.build(work, offline=offline, prepare_only=True)
    run(build_console.flutter_bin(), "--no-version-check", "test", "--no-pub", "--reporter", "expanded",
        cwd=source / "console")

    print("使用本机固定证书签署框架、App 和 DMG")
    p12, password = credential("macos")
    package.seal_image(work, (p12, password.decode("ascii")))
    del p12, password
    package.check_image(work, signed=True)
    installed = work / "installed" / package.APP
    verify_console.verify(installed, check_bridge=True)
    run(installed / package.PAYLOAD / "python/python3", "-B", "-m", "unittest",
        "tests.test_battle_editor_share_image.ShareImageRecognitionTests.test_real_png_and_recompressed_scaled_jpeg_roundtrip",
        "tests.test_bb_dubai_np_recognition.BbDubaiNpRecognitionTests.test_real_attack_and_defense_np_identify_without_lowering_gates",
        cwd=source)
    run("/bin/bash", source / "desktop/mac/check_gui.sh", installed)
    run("/usr/bin/codesign", "--verify", "--deep", "--strict", installed)
    output = work / "output"
    sign_updates.sign(output, release, load_pem_private_key(*credential("update")))
    sign_updates.verify(output, release)
    publish(output, dest, release.filename)
    sign_updates.verify(dest, release)


def main():
    parser = argparse.ArgumentParser(description="从本机 main 提交编译和签署 Apple Silicon 版 DMG")
    parser.add_argument("--build", type=int, help="手动指定同一提交的 Enhanced installers 构建号")
    parser.add_argument("--output", type=Path, help="安装包输出目录，默认 ../安装包/<提交前八位>")
    parser.add_argument("--offline", action="store_true", help="Flutter 依赖只用本机缓存")
    args = parser.parse_args()
    if sys.platform != "darwin" or platform.machine() != "arm64" or sys.version_info[:2] != (3, 12):
        parser.error("请在 Apple Silicon Mac 上使用 Python 3.12")
    if os.environ.get("GITHUB_ACTIONS") or git("branch", "--show-current") != "main":
        parser.error("请在本机 main 分支执行正式签名打包")
    commit = git("rev-parse", "HEAD")
    if not re.fullmatch("[a-f0-9]{40}", commit):
        parser.error("无法确认本次构建的提交")
    if git("status", "--porcelain", "--untracked-files=no"):
        parser.error("有尚未提交的跟踪文件变动。请先确认 main 代码，再生成签名包。")
    number = args.build if args.build is not None else lookup_build(commit)
    if not 1 <= number <= 65535:
        parser.error("无效的构建编号")
    if not os.environ.get("FLUTTER_ROOT") and not shutil.which("flutter"):
        os.environ["FLUTTER_ROOT"] = str(ROOT.parent / ".chaldea-tools/flutter")
    os.environ.update(GITHUB_SHA=commit, GITHUB_RUN_NUMBER=str(number), PYTHONDONTWRITEBYTECODE="1",
                      FLUTTER_SUPPRESS_ANALYTICS="true", CI="true")
    dest = args.output or ROOT.parent / "安装包" / commit[:8]
    CACHE.mkdir(parents=True, exist_ok=True)
    with (CACHE / "package.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with snapshot(commit) as (work, source):
            build(work, source, dest, args.offline)
    print(f"签名和校验完成：{dest}")


if __name__ == "__main__":
    main()
