"""One version per desktop installer workflow run, shared across platforms and retries."""
import argparse
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
import subprocess


ROOT = Path(__file__).resolve().parents[1]
METADATA = "desktop-version.json"


def pubspec_version() -> tuple[str, int]:
    text = (ROOT / "console/pubspec.yaml").read_text("utf-8")
    match = re.search(r"^version:\s*([0-9]+\.[0-9]+\.[0-9]+)\+([0-9]+)\s*$", text, re.M)
    if not match:
        raise ValueError("无法读取 console/pubspec.yaml 版本号")
    return match[1], int(match[2])


@dataclass(frozen=True)
class Release:
    version: str
    build: int
    commit: str
    platform: str
    arch: str

    @property
    def filename(self) -> str:
        suffix = "macOS-arm64.dmg" if self.platform == "macos" else f"Windows-{self.arch}-Setup.exe"
        return f"MaaFgoEnhanced-{self.version}-{self.commit[:8]}-{suffix}"

    def write(self, root: Path) -> None:
        (root / METADATA).write_text(json.dumps(asdict(self)) + "\n", encoding="utf-8", newline="\n")

    def verify(self, root: Path) -> None:
        if json.loads((root / METADATA).read_bytes()) != asdict(self):
            raise ValueError("安装包版本与构建信息不一致")


def release_version(platform: str, arch: str) -> Release:
    if (platform, arch) not in {("macos", "arm64"), ("windows", "arm64"), ("windows", "x64")}:
        raise ValueError("不支持的桌面平台或架构")
    base, default_build = pubspec_version()
    # workflow_call inherits the caller's run number. Re-running a failed
    # job increments GITHUB_RUN_ATTEMPT only, so its published version is stable.
    local = os.environ.get("MAAFGO_BUILD_NUMBER", str(default_build))
    number = os.environ.get("GITHUB_RUN_NUMBER", "" if os.environ.get("GITHUB_ACTIONS") else local)
    # Runner.rc uses 16-bit FILEVERSION fields. Never silently wrap a version.
    if not re.fullmatch(r"[1-9][0-9]{0,4}", number) or int(number) > 65535:
        raise ValueError("桌面构建编号须在 1 至 65535 之间")
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if not re.fullmatch(r"[0-9a-f]{40}", commit) or os.environ.get("GITHUB_SHA", commit) != commit:
        raise ValueError("当前提交与构建来源不一致")
    version = f"{base.rsplit('.', 1)[0]}.{number}"
    return Release(version, int(number), commit, platform, arch)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("platform", choices=("macos", "windows"))
    parser.add_argument("arch", choices=("arm64", "x64"))
    args = parser.parse_args()
    print(json.dumps(asdict(release_version(args.platform, args.arch))))
