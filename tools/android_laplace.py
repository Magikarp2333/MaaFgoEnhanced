"""Compile the shared Chaldea bridge and stage a private copy of the pinned MaaFwApp."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import build_laplace_bridge as shared

MOBILE = ROOT / "Android/laplace"
GROWTH = ROOT / "agent/modules/enhancement/growth_cn.json"
GROWTH_SOURCES = ("GrowthPlan.kt", "GrowthImport.kt", "GrowthSection.kt")
TARGETS = {"arm64-v8a": ("android-arm64", 183), "x86_64": ("android-x64", 62)}
PACKAGE = Path("src/main/java/com/aliothmoon/maafw/ui/settings")
SECTION = "                TaskSettingsGroup(state, onIntent)"
SEARCH = "static + SettingSearchIndex.projectEntries("
METADATA = "laplace/source.json"
GIT_VERSION = Path("build-logic/convention/src/main/kotlin/com/aliothmoon/maafw/gradle/GitVersion.kt")


def check_sdk(flutter, abi: str) -> Path:
    sdk = shared._sdk(flutter)
    if not _engine_jar(sdk, abi).is_file():
        raise ValueError(f"缺少 Flutter 的 {abi} 引擎，请先运行 flutter precache --android")
    return sdk


def _engine_jar(sdk: Path, abi: str) -> Path:
    platform, _ = TARGETS[abi]
    return sdk / "bin/cache/artifacts/engine" / (platform + "-release") / "flutter.jar"


def _check_elf(header: bytes, abi: str):
    if (len(header) < 20 or header[:6] != b"\x7fELF\x02\x01"
            or int.from_bytes(header[18:20], "little") != TARGETS[abi][1]):
        raise RuntimeError(f"Android 回放引擎架构不匹配，预期 {abi}")


def _embed_engine(sdk: Path, work: Path, app: Path, abi: str):
    """Use the embedding classes and the native engine from the same Flutter SDK as the AOT."""
    built = work / "build/bridge"
    assets = app / "src/main/assets"
    native = app / "src/main/jniLibs" / abi
    native.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(built / abi / "app.so", native / "libapp.so")
    shutil.copytree(built / "flutter_assets", assets / "flutter_assets")
    extra = json.loads((assets / "flutter_assets/NativeAssetsManifest.json").read_bytes())
    if extra["native-assets"]:
        raise RuntimeError("回放核心引入了额外的原生依赖，请核对 Android 运行库")
    (app / "libs").mkdir(exist_ok=True)
    with zipfile.ZipFile(_engine_jar(sdk, abi)) as archive:
        with archive.open(f"lib/{abi}/libflutter.so") as source, (native / "libflutter.so").open("xb") as dest:
            shutil.copyfileobj(source, dest)
        with zipfile.ZipFile(app / "libs/laplace-embedding.jar", "x", zipfile.ZIP_DEFLATED) as embedding:
            for name in archive.namelist():
                if name.endswith(".class"):
                    embedding.writestr(name, archive.read(name))
    for lib in ("libapp.so", "libflutter.so"):
        with (native / lib).open("rb") as file:
            _check_elf(file.read(20), abi)
    notice = assets / "laplace"
    notice.mkdir()
    shutil.copyfile(GROWTH, notice / GROWTH.name)
    shutil.copyfile(work / "LICENSE", notice / "Chaldea-LICENSE")
    shutil.copyfile(sdk / "LICENSE", notice / "Flutter-LICENSE")
    metadata = {"revision": shared.REVISION, "url": shared.SOURCE_URL, "sha256": shared.SOURCE_SHA,
                "abi": abi, "protocol": 4, "engine": (sdk / "bin/cache/engine.stamp").read_text().strip()}
    (assets / METADATA).write_text(json.dumps(metadata, indent=2), encoding="utf-8")


def _embed_settings(app: Path):
    folder = app / PACKAGE
    path = folder / "SettingsScreen.kt"
    settings = path.read_text(encoding="utf-8")
    if settings.count(SECTION) != 1 or settings.count(SEARCH) != 1:
        raise RuntimeError("MaaFwApp 设置页入口已变化，未能接入本地回放")
    settings = settings.replace(SEARCH, "static + growthSearchEntry + laplaceSearchEntry + SettingSearchIndex.projectEntries(")
    section = "                GrowthSection()\n                LaplaceSection()\n"
    path.write_text(settings.replace(SECTION, section + SECTION), encoding="utf-8")
    for name in GROWTH_SOURCES:
        with (folder / name).open("xb") as file:
            file.write((MOBILE / name).read_bytes())
    ui = (MOBILE / "LaplaceSection.kt").read_text(encoding="utf-8")
    for name in ("REVISION", "SOURCE_SHA", "SOURCE_URL", "SOURCE_SIZE"):
        ui = ui.replace("@" + name + "@", str(getattr(shared, name)))
    with (folder / "LaplaceSection.kt").open("x", encoding="utf-8") as file:
        file.write(ui)
    # Flutter's embedding also uses Fragment, lifecycle and WindowManager classes
    # already brought in by the host. No Chaldea app plugins are registered.
    with (app / "build.gradle.kts").open("a", encoding="utf-8") as file:
        file.write("""
dependencies {
    implementation(files("libs/laplace-embedding.jar"))
    implementation("androidx.window:window-java:${libs.versions.window.get()}")
    implementation("com.getkeepsafe.relinker:relinker:1.4.5")
}
""")
    # JNI looks up Flutter classes by name. Deferred Play delivery is never enabled.
    with (app / "proguard-rules.pro").open("a", encoding="utf-8") as file:
        file.write("""
-keep class io.flutter.** { *; }
-dontwarn com.google.android.play.core.**
""")


def compile_engine(work: Path, sdk: Path, abi: str, source: Path | None, offline: bool):
    shared.prepare_android(work, source, flutter=sdk, offline=offline)
    shutil.copyfile(MOBILE / "android.dart", work / "lib/maafgo/android.dart")
    # The simulator never opens desktop windows. Skip cnativeapi's optional
    # window-management library on Android using its supported build-hook setting.
    with (work / "pubspec.yaml").open("a", encoding="utf-8") as file:
        file.write("\nhooks:\n  user_defines:\n    cnativeapi:\n      skip_platforms: [android]\n")
    platform, _ = TARGETS[abi]
    flutter = sdk / "bin" / ("flutter.bat" if os.name == "nt" else "flutter")
    subprocess.run([
        flutter, "--no-version-check", "--suppress-analytics", "assemble", "--output=build/bridge",
        "-dTargetFile=lib/maafgo/android.dart", "-dTargetPlatform=android", "-dBuildMode=release",
        f"-dAndroidArchs={platform}", "-dMinSdkVersion=28", f"android_aot_bundle_release_{platform}",
    ], cwd=work, check=True, timeout=1200)


def copy_shell(shell: Path, target: Path):
    """Copy only build inputs. Gradle resolves versions against the original Git checkout."""
    ignore = shutil.ignore_patterns(".git", ".gradle", ".kotlin", ".idea", ".cxx", ".maafw", ".maa-cache",
                                    "build", "__pycache__", "*.jks", "*.keystore")
    shutil.copytree(shell, target, dirs_exist_ok=True, ignore=ignore)
    # The staging directory has no gitlink. Ask the existing version code to
    # resolve both version names from the original shell and its superproject.
    if (shell / ".git").exists():
        version_file = target / GIT_VERSION
        version = version_file.read_text(encoding="utf-8")
        if version.count("rootProject.projectDir") != 3:
            raise RuntimeError("MaaFwApp 版本读取方式已变化，请核对外壳和主工程版本")
        version_file.write_text(version.replace("rootProject.projectDir", 'rootProject.file("../MaaFwApp")'),
                                encoding="utf-8")


@contextmanager
def staged_shell(shell: Path, abi: str, flutter=None, source=None, offline=False):
    """Keep the submodule intact and resolve ../profile.yaml against the same Android folder."""
    sdk = check_sdk(flutter, abi)
    with tempfile.TemporaryDirectory(prefix=".laplace-", dir=shell.parent) as folder, \
            tempfile.TemporaryDirectory(prefix="laplace-aot-") as temp:
        work = Path(temp) / "chaldea"
        target = Path(folder)
        compile_engine(work, sdk, abi, source, offline)
        copy_shell(shell, target)
        _embed_settings(target / "app")
        _embed_engine(sdk, work, target / "app", abi)
        yield target


def validate_bridge(archive: zipfile.ZipFile, abi: str):
    if archive.read("assets/laplace/" + GROWTH.name) != GROWTH.read_bytes():
        raise RuntimeError("APK 中的国服养成规划数据与本次构建版本不一致")
    for lib in ("libapp.so", "libflutter.so"):
        with archive.open(f"lib/{abi}/{lib}") as file:
            _check_elf(file.read(20), abi)
    for name in ("flutter_assets/AssetManifest.bin", "flutter_assets/NOTICES.Z",
                 "laplace/Chaldea-LICENSE", "laplace/Flutter-LICENSE"):
        if not archive.getinfo("assets/" + name).file_size:
            raise RuntimeError("Android 回放资源为空 " + name)
    metadata = json.loads(archive.read("assets/" + METADATA))
    if (metadata["abi"] != abi or metadata["revision"] != shared.REVISION
            or metadata["sha256"] != shared.SOURCE_SHA or metadata["protocol"] != 4):
        raise RuntimeError("APK 中的 Android 回放引擎与本次构建版本不一致")
