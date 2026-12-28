"""Install only the pinned Chaldea Laplace worker, source notices and public data."""
import argparse
import hashlib
from pathlib import Path
import shutil
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RELEASE = "v1.0.0-preview.20261206"
URL = (f"https://github.com/FORSTNOVA/fgomaa/releases/download/{RELEASE}/"
       f"FGO-MAA-{RELEASE}-windows-x64.zip")
SHA = "4f1a65cdd9049939ca7edc6ecd2e6168de865f142e80dc28d2044101ab03fa5c"


def install(archive, project):
    base = project.resolve() / "config/Farm"
    base.mkdir(parents=True, exist_ok=True)
    target = base / RELEASE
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
    cli.add_argument("--archive", type=Path, help="已下载的 FGO-MAA 发布包")
    cli.add_argument("--project", type=Path, default=ROOT)
    args = cli.parse_args()
    install(args.archive, args.project)
