"""Install only the pinned Chaldea Laplace worker, source notices and public data."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from agent.battle_editor.farm.laplace import KERNEL_SHA, MAC_PIN, REVISION, VERSION as RELEASE, verify_runtime
from agent.battle_editor.storage import EditorError
from agent.core.paths import installation_data_root
from tools.build_grand_laplace import SOURCE_SHA

URL = (f"https://github.com/FORSTNOVA/fgomaa/releases/download/{RELEASE}/"
       f"FGO-MAA-{RELEASE}-windows-x64.zip")
SHA = "4f1a65cdd9049939ca7edc6ecd2e6168de865f142e80dc28d2044101ab03fa5c"
# The pinned Windows release supplies the portable Dart kernel, public data
# and corresponding sources. The matching Mac runner comes from Flutter.
MAC_URL = ("https://storage.googleapis.com/flutter_infra_release/flutter/"
           "af7e796e161ae0bb1ff0758c71a7105418bd9ded/darwin-arm64/artifacts.zip")
MAC_SHA = "e2198581a6dfec588932caa4e77d57cd431884307f6ff620d5fe429658a253dd"
ADAPTER_SHA = "7a7932983a5aed56fdb62148cfa428f727594a4d84e8b3a3794cfc3205baeeb0"
MAC_FILES = ("flutter_tester", "icudtl.dat", "LICENSE.artifacts.md")
SHARED_FILES = ("manifest.json", "NOTICE.txt", "assets/NOTICES.Z", "licenses/Chaldea-AGPL-3.0.txt",
                "licenses/Flutter-LICENSE.txt", "sources/chaldea-source.zip", "sources/fgomaa-adapter-source.zip")


def _copy_mac(source, staging):
    # Only copy engine files, notices, corresponding sources and public game IDs.
    source = source.resolve(strict=True)
    engine = source / "runtime/laplace"
    public = source / "data/laplace/public"

    def copy(path, destination):
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError(f"Laplace 来源不是常规文件：{path}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(path, destination)

    for name in (*MAC_PIN, "LICENSE.artifacts.md", *SHARED_FILES):
        copy(engine / name, staging / "engine" / name)
    for path in (engine / "licenses").glob("license.*.md"):
        copy(path, staging / "engine/licenses" / path.name)
    copy(public / "constData.json", staging / "public/constData.json")
    for path in public.glob("*/*/*.json"):
        relative = path.relative_to(public)
        if re.fullmatch(r"(CN|JP)/(servant|equip|MC|quest|skill|function)/[0-9]+(_[0-9]+)?\.json",
                        relative.as_posix()):
            copy(path, staging / "public" / relative)


def _verify_mac(release):
    verify_runtime(release, mac=True)
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", release / "engine/flutter_tester"],
                   check=True, stdout=subprocess.DEVNULL, timeout=30)


def _destination(project):
    base = project.resolve() / "config/Farm"
    if base.resolve() != base:
        raise ValueError("Laplace 安装目录不能重定向")
    base.mkdir(parents=True, exist_ok=True)
    target = base / RELEASE
    if target.is_symlink() or target.resolve() != target:
        raise ValueError("Laplace 安装目录不能重定向")
    return target


def _release_file(name, mac):
    if name.startswith("FGO-MAA/runtime/laplace/"):
        relative = name.removeprefix("FGO-MAA/runtime/laplace/")
        if not mac or relative in SHARED_FILES or relative == "assets/kernel_blob.bin" or re.fullmatch(
            r"licenses/license\.[\w.-]+\.md", relative
        ):
            return "engine/" + relative
    if name.startswith("FGO-MAA/data/laplace/public/") and name.endswith(".json"):
        return "public/" + name.removeprefix("FGO-MAA/data/laplace/public/")
    return None


def _unpack(archive, expected, staging, select, checkpoint):
    # Verify and read the same open file. Never install the host application.
    with archive.open("rb") as stream:
        digest = hashlib.sha256()
        while chunk := stream.read(1024 * 1024):
            checkpoint()
            digest.update(chunk)
        if digest.hexdigest() != expected:
            raise ValueError(f"Laplace 发布包校验失败：{archive.name}")
        stream.seek(0)
        with zipfile.ZipFile(stream) as bundle:
            for item in bundle.infolist():
                if item.is_dir():
                    continue
                name = item.filename
                if (name != item.orig_filename or "\\" in name or ":" in name
                        or any(not part or part.endswith((" ", ".")) for part in name.split("/"))):
                    raise ValueError("发布包路径无效")
                relative = select(name)
                if relative is None:
                    continue
                checkpoint()
                path = staging / relative
                if stat.S_ISLNK(item.external_attr >> 16) or path.resolve() != path or path.is_reserved():
                    raise ValueError("发布包路径无效")
                path.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(item) as source, path.open("xb") as dest:
                    while chunk := source.read(1024 * 1024):
                        checkpoint()
                        dest.write(chunk)


def _verify_downloaded(staging, mac):
    engine = staging / "engine"
    required = SHARED_FILES + (MAC_FILES if mac else ("icudtl.dat",))
    for name in required:
        if not (engine / name).stat().st_size:
            raise ValueError(f"Laplace 组件为空：{name}")
    for name, digest in (("chaldea-source.zip", SOURCE_SHA), ("fgomaa-adapter-source.zip", ADAPTER_SHA)):
        with (engine / "sources" / name).open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != digest:
                raise ValueError(f"Laplace 源码校验失败：{name}")
    if mac:
        (engine / "flutter_tester").chmod(0o755)
        _verify_mac(staging)
    else:
        info = json.loads((engine / "manifest.json").read_bytes())
        if (not isinstance(info, dict) or info.get("protocol") != 4 or info.get("revision") != REVISION
                or info.get("kernel_sha256") != KERNEL_SHA or not isinstance(info.get("features"), list)
                or "manual_plan_v1" not in info["features"]):
            raise ValueError("需要与当前版本匹配的 Laplace 协议 4 引擎")
        verify_runtime(staging, mac=False)


def install_downloaded(archive: Path, project: Path, *, mac_archive: Path | None = None,
                       checkpoint=lambda: None) -> Path:
    """Install verified downloads offline. A checkpoint may raise to cancel before publication."""
    target = _destination(project)
    if target.exists():
        raise FileExistsError(f"已安装或目录已存在，未覆盖 {target}")
    mac = mac_archive is not None
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        staging = Path(temp) / "package"
        try:
            _unpack(archive, SHA, staging, lambda name: _release_file(name, mac), checkpoint)
            if mac:
                _unpack(mac_archive, MAC_SHA, staging,
                        lambda name: "engine/" + name if name in MAC_FILES else None, checkpoint)
        except zipfile.BadZipFile as exc:
            raise ValueError("Laplace 压缩包损坏") from exc
        checkpoint()
        _verify_downloaded(staging, mac)
        checkpoint()
        if _destination(project) != target or target.exists():
            raise FileExistsError(f"安装目录已更改，未覆盖 {target}")
        staging.rename(target)
    return target


def install(archive, project, *, mac_source=None):
    target = _destination(project)
    base = target.parent
    if mac_source is not None:
        if target.exists():
            _verify_mac(target)
            print(f"已核验现有 Chaldea Laplace：{target}")
            return
        with tempfile.TemporaryDirectory(dir=base) as temp:
            staging = Path(temp) / "package"
            _copy_mac(mac_source, staging)
            _verify_mac(staging)
            staging.rename(target)
        print(f"Chaldea Laplace 已安装到 {target}")
        return
    if target.exists():
        raise SystemExit(f"已安装或目录已存在，未覆盖 {target}")
    with tempfile.TemporaryDirectory(dir=base) as temp:
        if archive is None:
            archive = Path(temp) / "release.zip"
            with urllib.request.urlopen(URL, timeout=90) as response, archive.open("xb") as stream:
                shutil.copyfileobj(response, stream)
        install_downloaded(archive, project)
    print(f"Chaldea Laplace 已安装到 {target}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--archive", type=Path, help="已下载的 Windows FGO-MAA 发布包")
    mode.add_argument("--mac-source", type=Path, help="本机 Apple Silicon 版 fgomaa 根目录，含 runtime/laplace 和 data/laplace/public")
    cli.add_argument("--project", type=Path, default=installation_data_root())
    args = cli.parse_args()
    if sys.platform == "darwin" and args.mac_source is None:
        cli.error("macOS 请指定 --mac-source <本机 fgomaa 目录>")
    if sys.platform != "darwin" and args.mac_source is not None:
        cli.error("--mac-source 需要在 macOS 上验证引擎签名")
    try:
        install(args.archive, args.project, mac_source=args.mac_source)
    except (OSError, ValueError, EditorError, subprocess.CalledProcessError) as exc:
        cli.error(str(exc))
