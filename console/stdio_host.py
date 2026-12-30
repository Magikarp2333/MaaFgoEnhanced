"""Start the existing stdio service for the local Flutter process."""
import json
import os
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory


def local_manifest(source: Path, folder: Path) -> Path:
    """Keep local data accessible if an emulator was removed or relocated.

    Do not search for, execute or silently select another ADB. Leave invalid
    manifests to the existing strict loader, and never write to the source.
    """
    if source.stat().st_size > 65536:
        return source

    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("实例配置存在重复字段")
        return result

    doc = json.loads(source.read_text("utf-8-sig"), object_pairs_hook=unique)
    changed = False
    for row in doc["instances"]:
        row["root"] = str(source.parent / row["root"])
        if "adb" in row:
            adb = source.parent / row["adb"]
            row["adb"] = str(adb)
            if not adb.is_file() and "device" in row:
                for key in ("adb", "device", "capture", "input", "avd", "autoReconnect"):
                    row.pop(key, None)
                changed = True
    if not changed:
        return source
    target = folder / "preview.json"
    target.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return target


def main():
    if sys.platform == "win32":
        # The inherited Dart pipe cannot be reconfigured by mfaalog in
        # Windows grandchildren. MCP replies use a separate stdout pipe.
        with open(os.devnull, "w") as sink:
            os.dup2(sink.fileno(), sys.stderr.fileno())
    entry = Path(__file__).resolve().parents[1] / "agent" / "project_mcp.py"
    with TemporaryDirectory(prefix="maafgo-console-") as directory:
        if len(sys.argv) >= 3 and sys.argv[1] == "--instances":
            sys.argv[2] = str(local_manifest(Path(sys.argv[2]).resolve(strict=True), Path(directory)))
        runpy.run_path(str(entry), run_name="__main__")


if __name__ == "__main__":
    main()
