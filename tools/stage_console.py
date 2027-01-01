"""Stage the project files shared by the Windows and macOS Flutter installers."""
import argparse
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]

# Only indexed files belong in a package. In particular, don't copy local
# instances, credentials, build caches or the entire OCR model submodule.
PATHS = (
    "agent", "assets", ":(exclude)assets/MaaCommonAssets",
    ":(glob)console/*.py", "console/README.md", "console/WORKSHOP.md",
    ":(glob)docs/*.md", "docs/images", "LICENSE", "README.md",
    "Android/README.md", "Android/TESTING.md", "Android/COMPATIBILITY.md", "Android/versions.json",
    "Android/patches/README.md", "Android/signing/README.md",
    "requirements.txt", "requirements-maafw.txt",
    "tools/evaluate_battle_state.py", "tools/verify_enhanced_mcp.py", "tools/export_android_grand.py",
    "tools/install_farm_laplace.py", "tools/build_grand_laplace.py",
    "tools/grand_laplace.dart", "tools/build_laplace_bridge.py",
    ":(glob)tools/laplace_bridge/*.dart", "tools/laplace_bridge/pubspec.lock", "tools/laplace_bridge/pubspec.yaml",
)
REQUIRED = (
    "agent/project_mcp.py", "agent/main.py", "console/stdio_host.py",
    "agent/battle_editor/mcp_batch.py", "agent/battle_editor/mcp_tasks.py",
    "agent/battle_editor/current_quest.py", "agent/battle_editor/current_quest_screen.py",
    "agent/modules/farm/current_quests_cn.json", "agent/modules/farm/quest_catalog.py", "agent/modules/farm/quest_match.py",
    "agent/modules/farm/quest_screen.py", "agent/utils/line_ocr.py",
    "agent/custom/storm_exchange.py", "agent/custom/storm_navigation.py", "agent/custom/storm_shop.py",
    "agent/modules/farm/storm_pods.py", "agent/modules/farm/storm_stock.py",
    "agent/core/android_session.py", "agent/battle_editor/farm/mobile.py", "tools/export_android_grand.py",
    "console/components.py", "console/source_updates.py",
    "agent/battle_editor/growth.py", "agent/battle_editor/growth_data.py",
    "agent/battle_editor/farm/chaldea_box.py", "agent/modules/enhancement/growth_cn.json",
    "agent/battle_editor/farm/bridge.py", "agent/battle_editor/farm/bridge_data.py",
    "tools/build_laplace_bridge.py", "tools/laplace_bridge/main.dart", "tools/laplace_bridge/replay.dart",
    "tools/laplace_bridge/pubspec.yaml", "tools/laplace_bridge/pubspec.lock",
    "console/desktop_update.py", "console/update_feed.py", "console/update_install.py", "console/update_signatures.py",
    "console/workshop_service.py", "agent/battle_editor/data/catalog.json",
    "assets/interface.json", "assets/resource/model/ocr/det.onnx",
    "assets/resource/model/ocr/rec.onnx", "assets/resource/model/ocr/keys.txt",
)


def _stage_android_guide(output: Path) -> None:
    # Installed Windows updaters own only a fixed set of top-level directories.
    # Keep Android docs inside docs/ and leave the repository's links untouched.
    guide = output / "Android"
    if not guide.exists():
        return
    docs = output / "docs"
    docs.mkdir(exist_ok=True)
    guide.rename(docs / "Android")
    for folder, old, new in (
        (output, b"](Android/", b"](docs/Android/"),
        (output / "console", b"](../Android/", b"](../docs/Android/"),
        (docs, b"](../Android/", b"](Android/"),
    ):
        for path in folder.glob("*.md"):
            content = path.read_bytes()
            if old in content:
                path.write_bytes(content.replace(old, new))


def stage(root: Path, output: Path) -> None:
    if output.is_symlink() or (output.exists() and any(output.iterdir())):
        raise ValueError(f"安装包暂存目录必须为空：{output}")
    output.mkdir(parents=True, exist_ok=True)
    files = subprocess.check_output(["git", "ls-files", "-z", "--", *PATHS], cwd=root)
    subprocess.run(
        ["git", "checkout-index", "-z", "--stdin", f"--prefix={output.resolve().as_posix()}/"],
        input=files, cwd=root, check=True,
    )
    _stage_android_guide(output)
    for name in REQUIRED:
        path = output / name
        if not path.is_file() or not path.stat().st_size:
            raise FileNotFoundError(f"安装包缺少运行文件：{name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    stage(ROOT, parser.parse_args().output)
