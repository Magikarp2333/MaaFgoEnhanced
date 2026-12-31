"""Exercise the compiled Setup's update mode in a disposable Windows installation."""
import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from console import update_install
from desktop.windows.build import verify_install


def check(work):
    installed = work / "installed"
    installer, = (work / "output").glob("*-Setup.exe")
    meta = json.loads((installed / update_install.VERSION).read_bytes())
    verify_install(installed, meta["arch"])
    if not (installed / "unins000.dat").is_file():
        raise RuntimeError("Missing uninstaller from the initial install")

    # Never downgrade, start, or write test data to the registered installation.
    with tempfile.TemporaryDirectory(dir=work, prefix="Update 测试 ") as folder:
        target = Path(folder) / "MaaFgo Enhanced"
        shutil.copytree(installed, target)
        version = target / update_install.VERSION
        old = dict(meta, version="0.1.0", build=0, commit="0" * 40)
        version.write_text(json.dumps(old), encoding="utf-8")
        sentinel = target / "console/previous-release.txt"
        sentinel.touch()
        preserved = {path: path.read_bytes() for path in target.glob("unins*")}
        for name in ("config/gui-instances.json", "config/Inventory/box_cn.json",
                     "Instances/test/config/profile.json", "history/log.txt", "debug/a.png",
                     "cache/data", "BBchannel/data", "custom-file.txt"):
            path = target / name
            path.parent.mkdir(exist_ok=True, parents=True)
            preserved[path] = f"用户文件 {name}".encode()
            path.write_bytes(preserved[path])

        with update_install.prepare(target, installer, meta) as apply:
            if not sentinel.exists() or json.loads(version.read_bytes()) != old:
                raise RuntimeError("Setup changed the existing installation before commit")
            apply()
        verify_install(target, meta["arch"])
        if sentinel.exists() or json.loads(version.read_bytes()) != meta:
            raise RuntimeError("The installed version was not replaced")
        for path, content in preserved.items():
            if path.read_bytes() != content:
                raise RuntimeError(f"Update changed a user or uninstaller file: {path}")
        if any(target.parent.glob(".maafgo-*")):
            raise RuntimeError("Update left staging files behind")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    check(parser.parse_args().work.resolve(strict=True))
