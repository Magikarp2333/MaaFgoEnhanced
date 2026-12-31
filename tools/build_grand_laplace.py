"""Build the separate protocol-4 Grand replay worker offline.

Requires the installed Laplace source archive, a Flutter SDK with host artifacts
and a Chaldea checkout with its package cache already prepared (flutter pub get).
The pinned adapter and simulator are unpacked into a temporary build directory.
No changes are made to the source archive, checkout or standard replay worker.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from agent.core.paths import installation_data_root

FARM = installation_data_root() / "config" / "Farm"
SOURCE = FARM / "v1.0.0-preview.20261206" / "engine" / "sources" / "chaldea-source.zip"
SOURCE_SHA = "bff8cb5d1d7e13394a6d4e0d5780e973a598e18450c6f1f6fc586657eab9c573"
TEMPLATE = Path(__file__).with_name("grand_laplace.dart")


def sha256(file: Path) -> str:
    digest = hashlib.sha256()
    with file.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def replace(file: Path, before: str, after: str) -> None:
    source = file.read_text(encoding="utf-8")
    if source.count(before) != 1:
        raise ValueError(f"Unexpected adapter source in {file.name}: {before!r}")
    file.write_text(source.replace(before, after), encoding="utf-8")


def prepare(source: Path, packages: Path, work: Path) -> None:
    if sha256(source) != SOURCE_SHA:
        raise ValueError("Laplace source archive does not match the pinned protocol-4 version")
    with zipfile.ZipFile(source) as archive:
        for name in archive.namelist():
            if name.startswith("lib/") and name.endswith(".dart"):
                archive.extract(name, work)
    config = json.loads(packages.read_text(encoding="utf-8"))
    for package in config["packages"]:
        if package["name"] == "chaldea":
            package["rootUri"] = "../"
        elif not package["rootUri"].startswith("file:"):
            package["rootUri"] = (packages.parent / package["rootUri"]).resolve().as_uri()
    (work / ".dart_tool").mkdir()
    (work / ".dart_tool" / "package_config.json").write_text(json.dumps(config), encoding="utf-8")
    lib = work / "lib"
    # The headless executable uses the upstream no-ads stub. The local 0.7.x
    # window_manager dependency exports its 0.5.x interface under legacy.dart.
    replace(lib / "packages/ads/ads.dart", " if (dart.library.io) 'ad_mobile.dart'", "")
    for ui in ["app_window.dart", "desktop_updater.dart"]:
        replace(lib / "app/tools" / ui, "window_manager/window_manager.dart", "window_manager/legacy.dart")

    adapter = lib / "fgomaa"
    shutil.copyfile(TEMPLATE, adapter / TEMPLATE.name)
    replace(adapter / "main.dart", "    db.gameData = GameData(", """    db.gameData = GameData(
      grandGraphs: grandGraphsFromJob(),
      classBoards: classBoardsFromJob(),""")
    sim = adapter / "simulator.dart"
    replace(sim, "import 'enemy_ai.dart';", """import 'enemy_ai.dart';
import 'package:chaldea/app/battle/models/ai.dart';

part 'grand_laplace.dart';""")
    replace(sim, "    team.add(p);", "    configureGrandPlayer(p, item, quest);\n    team.add(p);")
    replace(sim, "  final battle = BattleData();", """  final battle = BattleData();
  FieldAiManager.frozenAis = aiFromJob('field_ais');
  SvtAiManager.frozenAis = aiFromJob('svt_ais');
  battle.options.simulateAi = FieldAiManager.frozenAis.isNotEmpty || SvtAiManager.frozenAis.isNotEmpty;""")
    manual = adapter / "manual_simulator.dart"
    replace(manual, "  battle.options.simulateEnemy = false;", """  final grand = grandEvidence(battle);
  battle.options.simulateEnemy = false;""")
    # Only the resolved probability reflects death resistance. Check the full
    # replay after player actions, outside the per-turn exception handler.
    replace(manual, "  return {'passed':battle.isBattleWin", """  for (final record in battle.recorder.records.whereType<BattleInstantDeathRecord>()) {
    for (final target in record.targets) {
      final rate = target.params.activateRate;
      if (rate > 0 && rate < 1000) throw StateError('即死判定含随机分支，无法验证稳定通关');
    }
  }
  return {'grand':grand,'passed':battle.isBattleWin""")

    # Supply only the public AI rows selected by the planner. The native
    # wave/turn hooks still decide which skills activate and when.
    ai = lib / "app/battle/models/ai.dart"
    for kind in ("Field", "Svt"):
        header = f"class {kind}AiManager with _AiManagerBase {{"
        replace(ai, header, header + "\n  static Map<int, NiceAiCollection> frozenAis = {};")
    replace(ai, "await showEasyLoading(() => AtlasApi.ai(AiType.field, aiId.id), mask: true)", "frozenAis[aiId.id]")
    replace(ai, "await showEasyLoading(() => AtlasApi.ai(AiType.svt, aiId), mask: true)", "frozenAis[aiId]")


def build(source: Path, flutter: Path, packages: Path, output: Path) -> None:
    if output.exists():
        raise FileExistsError(f"Choose a new empty destination with --output. Already exists: {output}")
    cache = flutter / "bin/cache"
    sdk = cache / "dart-sdk/bin"
    engine = cache / "artifacts/engine"
    host = {"darwin": "darwin-x64", "linux": "linux-x64", "win32": "windows-x64"}[sys.platform]
    suffix = ".exe" if sys.platform == "win32" else ""
    runner = "flutter_tester" + suffix
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="laplace-src-") as wd, tempfile.TemporaryDirectory(
        prefix=".grand-build-", dir=output.parent
    ) as stage:
        work, target = Path(wd), Path(stage) / "engine"
        prepare(source, packages, work)
        (target / "assets").mkdir(parents=True)
        files = [runner, "icudtl.dat", "assets/kernel_blob.bin"]
        for name in files[:2]:
            shutil.copy2(engine / host / name, target / name)
        cmd = [
            sdk / ("dartaotruntime" + suffix), sdk / "snapshots/frontend_server_aot.dart.snapshot",
            "--sdk-root", engine / "common/flutter_patched_sdk",
            "--target=flutter", "--no-print-incremental-dependencies",
            "--packages=.dart_tool/package_config.json", f"--output-dill={target / files[2]}",
            "--verbosity=error", "package:chaldea/fgomaa/main.dart",
        ]
        subprocess.run(cmd, cwd=work, check=True, timeout=240)
        manifest = {
            "protocol": 4, "features": ["manual_plan_v1", "grand_v1"],
            "source_sha256": SOURCE_SHA,
            "adapter_sha256": sha256(TEMPLATE),
            "builder_sha256": sha256(Path(__file__)),
            "files": {name: sha256(target / name) for name in files},
        }
        (target / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        target.rename(output)
    print(f"Installed {output}\nManifest SHA-256: {sha256(output / 'manifest.json')}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--flutter", type=Path, default=os.environ.get("FLUTTER_ROOT") or ROOT.parent / ".chaldea-tools/flutter")
    parser.add_argument("--packages", type=Path, default=ROOT.parent / "chaldea-v2.6.3/.dart_tool/package_config.json")
    parser.add_argument("--output", type=Path, default=FARM / "grand-engine")
    args = parser.parse_args()
    build(args.source.resolve(), args.flutter.resolve(), args.packages.resolve(), args.output.resolve())


if __name__ == "__main__":
    main()
