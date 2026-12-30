"""Two independent, temporary native runners with real Agents and synthetic frames only."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

if __package__:
    from .agent_tcp import require_agent_tcp
else:
    from agent_tcp import require_agent_tcp

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve()
QUEUE = [{"name": "截图"}, {"name": "__MXU_SLEEP__", "options": {"__MXU_SLEEP_OPTION__": 1}},
         {"name": "截图"}]


def _prepare(root):
    def ignore(folder, names):
        return [name for name in names if name == "__pycache__"
                or ((Path(folder) / name).is_file() and not name.endswith((".py", ".json")))]

    shutil.copytree(ROOT / "agent", root / "agent", ignore=ignore)
    # Copy the actual PI and just the pipelines the test can use. No saved
    # profile, GUI settings, user inventory, controller or external executable.
    assets = ROOT / "assets"
    imports = json.loads((assets / "interface.json").read_bytes())["import"]
    for relative in ["interface.json", *imports, "resource/base/pipeline/截图.json",
                     "resource/base/pipeline/资源包配置.json", "resource/cn/pipeline/资源包配置.json"]:
        dest = root / "assets" / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(assets / relative, dest)


def _run(root, shade):
    # Workers run as scripts, so only the parent can report a unittest skip.
    try:
        require_agent_tcp()
    except unittest.SkipTest as exc:
        print("RESULT=" + json.dumps({"skip": str(exc)}))
        return
    import maa
    import numpy as np
    from maa.controller import CustomController
    from maa.define import LoggingLevelEnum
    from maa.library import Library
    from maa.tasker import Tasker
    sys.path[:0] = [str(root / "agent"), str(root / "agent/custom")]
    from battle_editor import local_runner, run_history
    from project_mcp import Backend

    class Memory(CustomController):
        inputs = 0

        def connect(self):
            return True

        def request_uuid(self):
            return f"memory-{shade}"

        def get_features(self):
            return 0

        def screencap(self):
            return np.full((720, 1280, 3), shade, np.uint8)

        def reject(self, *args):
            self.inputs += 1
            return False

        start_app = stop_app = click = swipe = touch_down = touch_move = touch_up = reject
        click_key = input_text = key_down = key_up = reject

    Library.open(Path(os.environ.get("MAAFW_BINARY_PATH", Path(maa.__file__).parent / "bin")))
    Tasker.set_log_dir("")
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    test = unittest.TestCase()
    runner = local_runner.NativeRunner(root, "dummy", f"memory-{shade}")
    backend = Backend(root, runner)
    ctrl = Memory()
    with patch.object(local_runner, "controller_for", return_value=ctrl) as controller:
        try:
            plan = backend.call("preview_job", {"kind": "project", "options": {"tasks": QUEUE}})
            test.assertTrue(plan["canStart"], plan["blockers"])
            test.assertFalse((root / "debug/screencap").exists())
            result = backend.call("start_job", {"planId": plan["planId"], "request_id": "screenshot-queue"})
            runner.thread.join(timeout=50)
            status = runner.status()
            test.assertFalse(runner.thread.is_alive(), status)
            controller.assert_called_once()
            test.assertEqual(ctrl.inputs, 0)
            history = run_history.read(runner, result["runId"])
            for row in (history, status):
                test.assertEqual(row["status"], "completed", row)
                test.assertEqual(row["requested"], 3)
                test.assertEqual(row["progress"]["stepsCompleted"], 3)
                test.assertEqual(row["progress"]["stepName"], "截图")
            test.assertEqual(status["stepsCompleted"], 3)
            test.assertEqual(history["options"]["tasks"], [item["name"] for item in QUEUE])
            receipt = backend.call("job_history", {"request_id": "screenshot-queue"})
            test.assertEqual(receipt["runId"], result["runId"])
            test.assertEqual(receipt["status"], "completed")
            print("RESULT=" + json.dumps({"run": result["runId"], "started": history["startedAt"],
                                          "ended": history["endedAt"]}))
        finally:
            runner.close()


class ProjectQueueMemoryTests(unittest.TestCase):
    def test_two_real_agents_keep_screenshots_and_history_separate(self):
        require_agent_tcp()
        import cv2
        import numpy as np

        # Each worker owns its actual native library state. On Windows the
        # logger keeps maafw.log open until that worker exits.
        with TemporaryDirectory() as temp:
            user = Path(temp).resolve()
            env = {k: v for k, v in os.environ.items() if not k.startswith("MAAFGO_")}
            env.update(USERPROFILE=temp, HOME=temp, TEMP=temp, TMP=temp, TMPDIR=temp)
            shades = (42, 177)
            for shade in shades:
                _prepare(user / str(shade))

            def run(shade):
                root = user / str(shade)
                proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(HERE), "--worker", str(shade)],
                                      cwd=root, env=env, timeout=90, capture_output=True,
                                      encoding="utf8", errors="replace")
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                result = json.loads(next(line[7:] for line in proc.stdout.splitlines() if line.startswith("RESULT=")))
                if "skip" in result:
                    return result
                images = list((root / "debug/screencap").glob("*.png"))
                self.assertEqual(len(images), 2)
                for png in images:
                    frame = cv2.imdecode(np.fromfile(png, np.uint8), cv2.IMREAD_COLOR)
                    self.assertEqual(frame.shape, (720, 1280, 3))
                    self.assertTrue((frame == shade).all())
                return result

            with ThreadPoolExecutor(max_workers=2) as pool:
                first, second = pool.map(run, shades)
            # Check both workers before skipping so a real failure still wins.
            for result in (first, second):
                if "skip" in result:
                    self.skipTest(result["skip"])
            self.assertNotEqual(first["run"], second["run"])
            self.assertLess(max(first["started"], second["started"]), min(first["ended"], second["ended"]))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        _run(Path.cwd(), int(sys.argv[2]))
    else:
        unittest.main()
