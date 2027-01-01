"""Build and install one native Windows console on a matching Windows host."""

import argparse
import hashlib
import io
from pathlib import Path
import os
import shutil
import struct
import subprocess
import sys
import sysconfig
from urllib.request import urlopen
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from desktop.release_version import Release, release_version

UI = Path("console/build/workshop-release")
PYTHON = "3.12.10"
# SHA-256 from the corresponding python.org/ftp/python/3.12.10/*.zip.sigstore.
EMBED = {
    "x64": ("amd64", "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"),
    "arm64": ("arm64", "3065efc3d382d1cda66757ac71ade11904fa6e350f5a97eb74811acd71ba5532"),
}
MACHINE = {"x64": 0x8664, "arm64": 0xAA64}


def check_machine(path: Path, arch: str) -> None:
    with path.open("rb") as stream:
        header = stream.read(64)
        if len(header) == 64 and header[:2] == b"MZ":
            stream.seek(struct.unpack_from("<I", header, 60)[0])
            if stream.read(6) == struct.pack("<4sH", b"PE\0\0", MACHINE[arch]):
                return
    raise ValueError(f"Expected a native {arch} PE file: {path}")


def verify_install(root: Path, arch: str) -> None:
    runtime = root / "python"
    maa = runtime / "Lib/site-packages/maa/bin"
    for folder, files in (
        (root / UI, ("maafgo_enhanced.exe", "flutter_windows.dll")),
        (runtime, ("python.exe", "python312.dll")),
        (maa, ("MaaFramework.dll", "MaaAgentClient.dll", "MaaAgentServer.dll")),
    ):
        for filename in files:
            check_machine(folder / filename, arch)
    for name in ("app.so", "icudtl.dat", "flutter_assets/AssetManifest.bin"):
        path = root / UI / "data" / name
        if not path.is_file() or not path.stat().st_size:
            raise FileNotFoundError(path)


def add_python(stage: Path, arch: str) -> None:
    runtime = stage / "python"
    suffix, digest = EMBED[arch]
    url = f"https://www.python.org/ftp/python/{PYTHON}/python-{PYTHON}-embed-{suffix}.zip"
    with urlopen(url, timeout=90) as response:
        archive = response.read()
    if hashlib.sha256(archive).hexdigest() != digest:
        raise ValueError(f"Unexpected embedded Python archive from {url}")
    with ZipFile(io.BytesIO(archive)) as bundle:
        bundle.extractall(runtime)
    # Keep embedded Python isolated from system packages and the current directory.
    (runtime / "python312._pth").write_text(
        "python312.zip\n.\nLib/site-packages\nimport site\n", encoding="ascii"
    )
    subprocess.run([
        sys.executable, "-m", "pip", "install", "--only-binary=:all:", "--no-compile",
        "--target", runtime / "Lib/site-packages", "-r", stage / "requirements.txt",
    ], check=True)


def add_runtime(stage: Path, arch: str) -> None:
    """Ship the matching Visual C++ redistributable DLLs beside both executables."""
    vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    installation = subprocess.check_output([
        vswhere, "-latest", "-products", "*", "-property", "installationPath", "-utf8",
    ], encoding="utf-8").strip()
    redist = Path(installation) / "VC/Redist/MSVC"
    folders = list(redist.glob(f"*/{arch}/Microsoft.VC*.CRT"))
    if not installation or not folders:
        raise FileNotFoundError(f"Missing {arch} Visual C++ redistributables under {redist}")
    crt = max(folders, key=lambda path: tuple(map(int, path.parents[1].name.split("."))))
    for name in ("vcruntime140.dll", "msvcp140.dll"):
        if not (crt / name).is_file():
            raise FileNotFoundError(crt / name)
    for library in crt.glob("*.dll"):
        for folder in (stage / UI, stage / "python"):
            shutil.copyfile(library, folder / library.name)


def compile_setup(work: Path, release: Release) -> Path:
    compiler = shutil.which("ISCC.exe")
    if not compiler:
        for key in ("ProgramFiles(x86)", "ProgramFiles"):
            candidate = Path(os.environ[key]) / "Inno Setup 6/ISCC.exe"
            if candidate.is_file():
                compiler = candidate
                break
    if not compiler:
        raise FileNotFoundError("Install Inno Setup 6.3 or later")
    output = work / "output"
    output.mkdir()
    installer = output / release.filename
    subprocess.run([
        compiler, "/Qp", f"/DArch={release.arch}", f"/DVersion={release.version}", f"/DSourceRoot={work / 'stage'}",
        f"/O{output}", f"/F{installer.stem}", Path(__file__).with_name("installer.iss").resolve(),
    ], check=True)
    return installer


def write_checksum(installer: Path) -> None:
    # Authenticode adds a certificate table to the completed Setup binary.
    with installer.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    (installer.parent / (installer.name + ".sha256")).write_text(
        f"{digest}  {installer.name}\n", encoding="ascii", newline="\n",
    )


def build(work: Path, arch: str, phase: str = "all") -> None:
    if sysconfig.get_platform() != f"win-{EMBED[arch][0]}" or sys.version.split()[0] != PYTHON:
        raise RuntimeError(f"Build with native Windows {arch} Python {PYTHON}")
    stage, installed = work / "stage", work / "installed"
    if installed.exists() or not (stage / "console/stdio_host.py").is_file():
        raise ValueError("Use a fresh work directory populated by tools/stage_console.py")
    release = release_version("windows", arch)
    if phase != "install":
        for name in ("打开增强控制台.cmd", "打开编队编辑器.cmd"):
            shutil.copyfile(ROOT / name, stage / name)
        release.write(stage)
        shutil.copytree(ROOT / "console/build/windows" / arch / "runner/Release", stage / UI)
        add_python(stage, arch)
        add_runtime(stage, arch)
        verify_install(stage, arch)
        compile_setup(work, release)
    if phase == "assemble":
        return
    release.verify(stage)
    installer = work / "output" / release.filename
    write_checksum(installer)
    subprocess.run([
        installer, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", f"/DIR={installed}",
    ], check=True, timeout=600)
    verify_install(installed, arch)
    release.verify(installed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arch", choices=EMBED, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--phase", choices=("all", "assemble", "install"), default="all",
                        help="CI signs Setup between assembly and installation")
    options = parser.parse_args()
    build(options.work.resolve(), options.arch, options.phase)
