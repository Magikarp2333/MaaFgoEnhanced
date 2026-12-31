"""Use the same task editor, real PI parser and run-plan builder as the Android package."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

if __package__:
    from . import android_laplace, android_tasks_ui
else:
    import android_laplace
    import android_tasks_ui

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "Android/MaaFwApp"


def main():
    if not (ROOT / "Android/assets/interface.json").is_file():
        raise RuntimeError("先运行 tools/prepare_android.py")
    env = dict(os.environ, MAAFGO_COMPAT_ASSETS=str(ROOT / "Android/assets"))
    with tempfile.TemporaryDirectory(prefix=".task-check-", dir=SHELL.parent) as folder:
        staged = Path(folder)
        android_laplace.copy_shell(SHELL, staged)
        android_tasks_ui.embed(staged / "app")
        gradle = staged / ("gradlew.bat" if os.name == "nt" else "gradlew")
        if os.name != "nt":
            gradle.chmod(gradle.stat().st_mode | 0o111)
        cmd = [str(gradle), "-p", str(staged), "--no-daemon", ":app:testDebugUnitTest"]
        for package, test in (("project", "MaaFgoCompatibilityTest"), ("runner", "MaaFgoTaskAdmissionTest"),
                              ("domain", "MaaFgoStatusTest")):
            target = staged / "app/src/test/java/com/aliothmoon/maafw" / package / f"{test}.kt"
            if target.exists():
                raise RuntimeError(f"外壳测试文件已存在: {target.name}")
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(ROOT / "tests/android" / target.name, target)
            cmd += ["--tests", f"com.aliothmoon.maafw.{package}.{test}"]
        # Run the shell's lifecycle tests on the injected launcher as well.
        for test in ("runner.RunLauncherTest", "session.SessionViewModelTest", "ui.ButtonPrimitiveBoundaryTest"):
            cmd += ["--tests", f"com.aliothmoon.maafw.{test}"]
        return subprocess.run(cmd, env=env).returncode


if __name__ == "__main__":
    raise SystemExit(main())
