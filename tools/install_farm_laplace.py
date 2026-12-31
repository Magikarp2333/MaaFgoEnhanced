"""Install only the pinned Chaldea Laplace worker, source notices and public data."""
import argparse
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from agent.battle_editor.farm.laplace import MAC_PIN, VERSION as RELEASE, verify_runtime
from agent.battle_editor.storage import EditorError
from agent.core.paths import installation_data_root

URL = (f"https://github.com/FORSTNOVA/fgomaa/releases/download/{RELEASE}/"
       f"FGO-MAA-{RELEASE}-windows-x64.zip")
SHA = "4f1a65cdd9049939ca7edc6ecd2e6168de865f142e80dc28d2044101ab03fa5c"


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

    for name in (*MAC_PIN, "manifest.json", "NOTICE.txt", "LICENSE.artifacts.md", "assets/NOTICES.Z",
                 "licenses/Chaldea-AGPL-3.0.txt", "licenses/Flutter-LICENSE.txt",
                 "sources/chaldea-source.zip", "sources/fgomaa-adapter-source.zip"):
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
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", release / "engine/flutter_tester"], check=True)


def install(archive, project, *, mac_source=None):
    base = project.resolve() / "config/Farm"
    if base.resolve() != base:
        raise ValueError("Laplace 安装目录不能重定向")
    base.mkdir(parents=True, exist_ok=True)
    target = base / RELEASE
    if mac_source is not None:
        if target.is_symlink():
            raise ValueError("Laplace 安装目录不能重定向")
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
        with archive.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != SHA:
            raise ValueError("Laplace 发布包校验失败")
        staging = Path(temp) / "package"
        with zipfile.ZipFile(archive) as bundle:
            for item in bundle.infolist():
                name = item.filename
                if name.startswith("FGO-MAA/runtime/laplace/"):
                    rel = "engine/" + name.removeprefix("FGO-MAA/runtime/laplace/")
                elif name.startswith("FGO-MAA/data/laplace/public/") and name.endswith(".json"):
                    rel = "public/" + name.removeprefix("FGO-MAA/data/laplace/public/")
                else:
                    continue
                path = (staging / rel).resolve()
                if not path.is_relative_to(staging.resolve()):
                    raise ValueError("发布包路径无效")
                if not item.is_dir():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with bundle.open(item) as source, path.open("xb") as dest:
                        shutil.copyfileobj(source, dest)
        staging.rename(target)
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
