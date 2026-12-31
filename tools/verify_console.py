"""Check an installed console with its own Python, without contacting a device."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile


RUNTIME_CHECK = """
from pathlib import Path
import sys
import cv2, highspy, maa, numpy, onnxruntime, PIL.Image, psutil
from maa.library import Library

root = Path.cwd()
for module in (cv2, highspy, maa, numpy, onnxruntime, PIL.Image, psutil):
    if not Path(module.__file__).resolve().is_relative_to(root):
        raise RuntimeError(f"Dependency outside installation: {module.__file__}")
pin = (root / 'requirements-maafw.txt').read_text().strip()
if pin != 'maafw==' + Library.version().removeprefix('v'):
    raise RuntimeError(f"Expected {pin}, got {Library.version()}")
print(sys.executable, Library.version())
"""


def verify(root: Path) -> None:
    mac_app = root.suffix.lower() == ".app"
    if mac_app:
        root = root / "Contents/Resources/MaaFgo"
    python = root / "python" / ("python.exe" if os.name == "nt" else "python3")
    if not python.resolve(strict=True).is_relative_to(root):
        raise ValueError("Python interpreter must be bundled with the console")
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("PYTHON", "MAAFGO_", "MAAFW_", "VIRTUAL_ENV"))}

    def run(*args, cwd=root, **kwargs):
        return subprocess.run([python, "-B", "-X", "utf8", *args], cwd=cwd, env=env,
                              check=True, timeout=120, encoding="utf-8", **kwargs)

    with tempfile.TemporaryDirectory() as home:
        env.update(HOME=home, USERPROFILE=home, PYTHONNOUSERSITE="1")
        run("-c", RUNTIME_CHECK)
        updater = root / "console/desktop_update.py"
        helper = python
        if os.name == "nt":
            info = run("-I", updater, "runtime", cwd=home, stdout=subprocess.PIPE)
            helper = Path(json.loads(info.stdout)["python"])
            if helper.is_relative_to(root):
                raise RuntimeError("Updater runtime must be outside the installation")
        check = subprocess.run([helper, "-I", "-B", "-X", "utf8", updater, "verify"],
                               cwd=home, env=env, capture_output=True, check=True, timeout=45)
        meta = json.loads((root / "desktop-version.json").read_bytes())
        if json.loads(check.stdout) != {"event": "verified", "meta": meta}:
            raise RuntimeError("Installed updater could not read the desktop release version")
        data = root
        manifest = Path(home) / "instances.json"
        profiles = [{"root": str(data), "alias": "smoke"}]
        if mac_app:
            data = Path(home).resolve() / "Library/Application Support/MaaFgo Enhanced"
            helper = root / "console/macos_data.py"
            result = run("-I", helper, cwd=home, stdout=subprocess.PIPE)
            if result.stdout.strip() != str(data) or not data.is_dir():
                raise RuntimeError("The app did not initialize an independent data directory")
            manifest = data / "config/gui-instances.json"
            manifest.parent.mkdir(exist_ok=True)
            second = data / "Instances/other"
            second.mkdir(parents=True)
            (second / ".shared-runtime").touch()
            profiles = [{"root": "..", "alias": "smoke"}, {"root": "../Instances/other", "alias": "other"}]
        settings = json.dumps({"instances": profiles})
        manifest.write_text(settings, encoding="utf-8")
        if mac_app:
            run("-I", helper, cwd=home, stdout=subprocess.PIPE)
            if manifest.read_text(encoding="utf-8") != settings:
                raise RuntimeError("Restart changed saved instances")
        run(root / "tools/verify_enhanced_mcp.py", manifest, "--entry", root / "console/stdio_host.py", cwd=data)
        request = {"id": 1, "method": "projectMetadata", "params": {"task": "截图"}}
        reply = run(root / "console/workshop_service.py", data, "cn", cwd=data,
                    input=json.dumps(request) + "\n", stdout=subprocess.PIPE)
        if json.loads(reply.stdout).get("result", {}).get("task") != "截图":
            raise RuntimeError(f"Failed to read the offline task catalogue: {reply.stdout}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    verify(parser.parse_args().root.resolve(strict=True))
