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


QUEST_CHECK = """
from pathlib import Path
import sys
import cv2
import numpy as np
sys.path.insert(0, str(Path.cwd()))
from agent.battle_editor.current_quest_screen import inspect_quest_frame
from agent.battle_editor.current_quest import resolve_current_quest

profile = Path(sys.argv[1]).resolve()
frame = cv2.imdecode(np.fromfile(sys.argv[2], np.uint8), cv2.IMREAD_COLOR)
card = inspect_quest_frame(frame, project_root=profile)
quest = resolve_current_quest(card["lines"], project_root=profile, offline=True)
if (quest.get("questId"), quest.get("phase"), quest.get("ap")) != (93000211, 3, 15):
    raise RuntimeError(f"Installed OCR and quest catalogue failed: {quest}")
print("Current quest", quest["questId"], quest["phase"], quest["ap"])
"""


BRIDGE_CHECK = """
from pathlib import Path
import sys
sys.path.insert(0, str(Path.cwd()))
from console.components import Components
from agent.battle_editor.farm import bridge

profile = Path(sys.argv[1]).resolve()
manager = Components(profile)
status = manager.handle(dict(action="status"))
if manager.project != profile or any(status[k]["ready"] for k in ("bridge", "source", "runtime")):
    raise RuntimeError("Expected an isolated, empty Laplace profile")
manager.handle(dict(action="start", kind="bridge"))
manager.thread.join(420)
status = manager.handle(dict(action="status"))
if (status["job"]["state"] != "done" or not status["bridge"]["ready"]
        or not status["source"]["ready"] or status["runtime"]["ready"]):
    raise RuntimeError(status["job"])
result = bridge.replay(Path(status["bridge"]["path"]), profile, dict(mode="probe", protocol=4), {})
if result.get("success") is not True:
    raise RuntimeError("Unable to load the installed bridge after publication")
print("Laplace", status["revision"], "protocol", result["protocol"])
"""


def verify(root: Path, *, check_bridge=False) -> None:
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
        # Read a repository fixture from outside the release with the installed
        # OCR model, templates and local catalogue. Never connect a device.
        fixture = Path(__file__).resolve().parents[1] / "tests/fixtures/interlude/cn_map_free_only_live.png"
        run("-c", QUEST_CHECK, data, fixture)
        run(root / "tools/verify_enhanced_mcp.py", manifest, "--entry", root / "console/stdio_host.py", cwd=data)
        requests = [
            {"id": 1, "method": "projectMetadata", "params": {"task": "截图"}},
            {"id": 2, "method": "components", "params": {"action": "status"}},
            {"id": 3, "method": "growth", "params": {"action": "read"}},
            {"id": 4, "method": "farmStages", "params": {}},
        ]
        reply = run(root / "console/workshop_service.py", data, "cn", cwd=data,
                    input="".join(json.dumps(item) + "\n" for item in requests), stdout=subprocess.PIPE)
        catalog, components, growth, farm = (json.loads(line).get("result", {}) for line in reply.stdout.splitlines())
        routes = {row["questId"]: row["kind"] for row in farm.get("stages", [])}
        if routes.get(93000002) != "free" or routes.get(94061640) != "daily":
            raise RuntimeError("The installed CN auto-farm catalogue is missing map or daily routes")
        if not growth.get("servants") or not growth.get("items") or growth.get("profile") != "box":
            raise RuntimeError("The offline growth planner is missing its CN data")
        if catalog.get("task") != "截图":
            raise RuntimeError(f"Failed to read the offline task catalogue: {reply.stdout}")
        if (components.get("job", {}).get("state") != "idle" or components["bridge"]["issue"]
                or components["update"]["enabled"] or components["update"]["due"] or components["update"]["ready"]
                or any(not Path(components[kind]["path"]).is_relative_to(data / "config/Farm")
                       for kind in ("source", "runtime", "bridge"))):
            raise RuntimeError("The optional component manager must resolve the writable data directory offline")
        if check_bridge:
            # Even Windows must never write test data into the installation.
            profile = Path(home).resolve() / "Laplace test"
            subprocess.run([python, "-B", "-X", "utf8", "-c", BRIDGE_CHECK, profile],
                           cwd=root, env=env, check=True, timeout=480)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--check-bridge", action="store_true",
                        help="Download pinned public files and build and load Laplace in a disposable profile")
    args = parser.parse_args()
    verify(args.root.resolve(strict=True), check_bridge=args.check_bridge)
