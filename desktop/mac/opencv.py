"""Build the Mac console's image-only cv2 without a second AVFoundation delegate."""
import hashlib
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
# Official PyPI sdist. The stock headless wheel still enables AVFoundation.
SOURCE = (
    "https://files.pythonhosted.org/packages/6b/51/33b8c7255f3bdd920d6238aa478faf1e2136d5a51f17d826c13902ca7195/"
    "opencv_python_headless-5.1.0.95.tar.gz"
    "#sha256=9002add14b121b9a0d64dcaff48e5cac69a7987efcf2847f7db075c2d3b9633b"
)
# objdetect supplies both QR decoders used by the workshop. Build codecs from
# bundled sources so that the installed extension needs no Homebrew libraries.
CMAKE_ARGS = (
    "-DCMAKE_OSX_ARCHITECTURES=arm64 -DBUILD_LIST=core,imgproc,imgcodecs,objdetect,python3 "
    "-DWITH_AVFOUNDATION=OFF -DWITH_FFMPEG=OFF -DWITH_GSTREAMER=OFF "
    "-DBUILD_JPEG=ON -DBUILD_PNG=ON -DBUILD_WEBP=ON -DBUILD_ZLIB=ON "
    "-DWITH_OPENEXR=OFF -DWITH_OPENJPEG=OFF -DWITH_JASPER=OFF -DWITH_TIFF=OFF "
    "-DWITH_AVIF=OFF -DWITH_JPEGXL=OFF -DWITH_LAPACK=OFF -DWITH_KLEIDICV=OFF"
)


def _wheels(directory: Path) -> list[Path]:
    # Python.org's interpreter tags the wheel universal2 even with arm64 CMake
    # flags. The installer checks the actual Mach-O slices after extraction.
    return [path for path in directory.glob("opencv_python_headless-*.whl")
            if path.name.endswith(("_arm64.whl", "_universal2.whl"))]


def wheel() -> Path:
    if sys.platform != "darwin" or platform.machine() != "arm64" or sys.version_info[:2] != (3, 12):
        raise RuntimeError("Use native Apple Silicon Python 3.12 to build the Mac OpenCV wheel")
    key = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:16]
    # pip tags the wheel with the builder OS even when the dylib targets 13.0.
    macos = platform.mac_ver()[0].split(".")[0]
    cache = ROOT / "build/mac/opencv" / f"macos-{macos}-{key}"
    cache.mkdir(parents=True, exist_ok=True)
    cached = _wheels(cache)
    if cached:
        path, = cached
        return path

    env = dict(os.environ, CMAKE_ARGS=CMAKE_ARGS, ARCHFLAGS="-arch arm64",
               MACOSX_DEPLOYMENT_TARGET="13.0",
               CMAKE_BUILD_PARALLEL_LEVEL=str(min(8, os.cpu_count() or 2)))
    # pip's shared wheel cache does not distinguish different CMake options.
    with tempfile.TemporaryDirectory(dir=cache) as directory:
        subprocess.run([sys.executable, "-I", "-m", "pip", "wheel", "--no-cache-dir", "--no-deps",
                        "--wheel-dir", directory, SOURCE], env=env, check=True)
        outputs = _wheels(Path(directory))
        if len(outputs) != 1:
            raise RuntimeError(f"Expected one Apple Silicon OpenCV wheel, found {list(Path(directory).glob('*.whl'))}")
        built = outputs[0]
        return built.replace(cache / built.name)


def verify(python: Path) -> None:
    # Objective-C reports duplicate classes on the native stderr stream even
    # when both imports succeed. Force Maa's lazy loader in both import orders.
    maa = "from maa.library import Library; Library.version()"
    for imports in (f"import cv2; {maa}", f"{maa}; import cv2"):
        result = subprocess.run([python, "-IB", "-c", imports], text=True,
                                stderr=subprocess.PIPE, timeout=60)
        if result.stderr:
            print(result.stderr, end="", file=sys.stderr)
        result.check_returncode()
        if "Class CaptureDelegate is implemented in both" in result.stderr:
            raise RuntimeError("OpenCV and MaaFramework registered duplicate CaptureDelegate classes")


if __name__ == "__main__":
    if Path(sys.prefix).resolve() != (ROOT / ".venv").resolve() or sys.prefix == sys.base_prefix:
        raise SystemExit("请使用项目的 .venv/bin/python 安装 Mac 依赖。")
    pip = [sys.executable, "-I", "-m", "pip", "install"]
    # An existing PyPI wheel can have exactly the same version as our build.
    subprocess.run([*pip, "--force-reinstall", "--no-deps", wheel()], check=True)
    subprocess.run([*pip, "-r", ROOT / "requirements.txt"], check=True)
    verify(Path(sys.executable))
