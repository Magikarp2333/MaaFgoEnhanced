"""离线评估 battle_state。读取标注清单和 PNG，只运行内存控制器。

python -B tools/evaluate_battle_state.py --manifest labels.json --output report.json

{"version":1,"samples":[{"id":"main","image":"main.png","layer":"cn",
 "split":"calibration","expected":{"state.scene":"main_battle",
 "hud.servants[slot=1].hp":14806,"hud.enemies[slot=3].hp":576919}}]}

图片相对清单定位。layer 使用 cn 或 jp，split 使用 calibration 或 independent。
expected 相对于 sample，使用 [0] 表示数组首项，使用 [slot=3] 匹配指定槽位。
只标注有明确真值的字段，null 留空不标。重复图像及跨分组重复图像都会拒绝。
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import re
import statistics
import sys
import time

import cv2
import numpy as np


ROOT = Path(__file__).resolve().parents[1]
SPLITS = ("calibration", "independent")
MISSING = object()
_KEY = r"[A-Za-z_][A-Za-z_0-9]*"
_SEGMENT = re.compile(rf"({_KEY})(?:\[(?:({_KEY})=)?(0|[1-9][0-9]*)\])?")


def field(sample, path):
    """Sparse slots require an unambiguous match. Never execute a label expression."""
    value = sample
    for segment in path.split("."):
        match = _SEGMENT.fullmatch(segment)
        if not match:
            raise ValueError(f"无效字段路径 {path}")
        key, selector, number = match.groups()
        value = value.get(key, MISSING) if isinstance(value, dict) else MISSING
        if number is None:
            continue
        items = value if isinstance(value, (list, tuple)) else ()
        index = int(number)
        if selector:
            found = [r for r in items if isinstance(r, dict)
                     and type(r.get(selector)) is int and r[selector] == index]
            value = found[0] if len(found) == 1 else MISSING
        else:
            value = items[index] if index < len(items) else MISSING
    return value


def compare(sample, expected):
    checks = {}
    for path, truth in expected.items():
        value = field(sample, path)
        if value is MISSING or value is None or value == "unknown":
            verdict = "unknown"
        elif isinstance(value, (dict, list, tuple)):
            raise ValueError(f"请标注具体的数值、布尔或文字字段 {path}")
        else:
            # Python's True == 1 and False == 0 must not turn a type error into a hit.
            matches = value == truth and isinstance(value, bool) == isinstance(truth, bool)
            verdict = "correct" if matches else "wrong"
        checks[path] = dict(expected=truth, actual=None if value is MISSING else value, verdict=verdict)
    return checks


def _object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("清单存在重复 JSON 键")
    return obj


def _frame(path):
    raw = path.read_bytes()
    if path.suffix.lower() != ".png" or not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError(f"需要 PNG 截图 {path.name}")
    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"截图无法解码 {path.name}")
    height, width = image.shape[:2]
    if height < 360 or width * 9 != height * 16:
        raise ValueError(f"需要 16:9、至少 360p 的游戏画面 {path.name}")
    if height != 720:
        image = cv2.resize(image, (1280, 720), interpolation=cv2.INTER_AREA if height > 720 else cv2.INTER_LINEAR)
    return image, hashlib.sha256(image).hexdigest()


def load_manifest(path, output=None):
    data = json.loads(path.read_text("utf-8-sig"), object_pairs_hook=_object)
    if (not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1
            or not isinstance(data.get("samples"), list) or not data["samples"]):
        raise ValueError("清单需要 version=1 和非空 samples 数组")
    seen, names = {}, set()
    rows = []
    for row in data["samples"]:
        if not isinstance(row, dict) or any(not isinstance(row.get(k), str) or not row[k].strip()
                                            for k in ("id", "image", "layer", "split")):
            raise ValueError("每个样本需要 id、image、layer、split")
        name = row["id"]
        if name in names or row["layer"] not in ("cn", "jp") or row["split"] not in SPLITS:
            raise ValueError(f"样本 ID 重复或区服、分组无效 {name}")
        names.add(name)
        expected = row.get("expected")
        if not isinstance(expected, dict) or not expected:
            raise ValueError(f"样本缺少 expected 字段 {name}")
        for key, value in expected.items():
            field({}, key)
            if (not isinstance(value, (str, int, float, bool)) or value == "unknown"
                    or (isinstance(value, float) and not math.isfinite(value))):
                raise ValueError(f"字段缺少有效真值 {name} {key}")
        image = (path.parent / row["image"]).resolve(strict=True)
        if output and (output.resolve() in (image, path.resolve()) or
                       output.exists() and (output.samefile(path) or output.samefile(image))):
            raise ValueError("输出文件与清单或截图重复")
        # Hash decoded, normalized pixels, so metadata and PNG compression
        # differences cannot leak a calibration sample into the held-out set.
        pixels = _frame(image)[1]
        if pixels in seen:
            raise ValueError(f"重复游戏画面 {seen[pixels]} 和 {name}")
        seen[pixels] = name
        rows.append(dict(id=name, layer=row["layer"], split=row["split"],
                         path=image, pixelSha256=pixels, expected=expected))
    return rows


def _framework(maa_bin):
    if maa_bin is not None:
        os.environ["MAAFW_BINARY_PATH"] = str(maa_bin.resolve(strict=True))
    sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "agent/custom")]
    from maa.define import LoggingLevelEnum
    from maa.library import Library
    from maa.tasker import Tasker

    if maa_bin is not None:
        Library.open(maa_bin.resolve())
    version = Library.version()
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    Tasker.set_log_dir("")
    Tasker.set_save_draw(False)
    Tasker.set_save_on_error(False)
    return version


@contextmanager
def _reader(layer):
    from maa.controller import CustomController
    from maa.custom_action import CustomAction
    from maa.resource import Resource
    from maa.tasker import Tasker
    from battle_editor.battle_probe import inspect_frame
    from battle_editor.local_runner import resources

    class Memory(CustomController):
        frame = None
        attempted = False

        def connect(self): return True
        def request_uuid(self): return "battle-evaluation-memory"
        def get_features(self): return 0
        def screencap(self): return self.frame.copy()
        def reject(self, *args):
            self.attempted = True
            return False

        start_app = stop_app = click = swipe = touch_down = touch_move = touch_up = reject
        click_key = input_text = key_down = key_up = scroll = relative_move = reject

        def shell(self, *args):
            self.attempted = True
            return None

    controller = Memory()
    result = {}

    class Inspect(CustomAction):
        def run(self, ctx, argv):
            try:
                image = controller.post_screencap().wait().get()
                if image is None:
                    raise RuntimeError("内存截图失败")
                start = time.perf_counter()
                result.update(inspect_frame(ctx, image, time.time()))
                result["elapsedMs"] = round(1000 * (time.perf_counter() - start), 2)
                return True
            except Exception as exc:
                result["error"] = exc
                return False

    resource, tasker = Resource(), Tasker()
    resource.use_cpu()
    for package in ("base", layer):
        if not resource.post_bundle(resources(ROOT) / "resource" / package).wait().succeeded:
            raise RuntimeError(f"无法加载资源 {package}")
    node = "EvaluateBattleFrame"
    if (not resource.register_custom_action(node, Inspect()) or
            not controller.post_connection().wait().succeeded or not tasker.bind(resource, controller)):
        raise RuntimeError("内存控制器初始化失败")
    override = {node: {"pre_delay": 0, "post_delay": 0, "next": [], "on_error": [],
                       "action": {"type": "Custom", "param": {"custom_action": node}}}}

    def read(image):
        result.clear()
        controller.frame = image
        success = tasker.post_task(node, override).wait().succeeded
        if controller.attempted:
            raise RuntimeError("检测到意外的游戏输入请求，已拒绝")
        if "error" in result:
            raise result["error"]
        if not success or "sample" not in result:
            raise RuntimeError("识别流程未返回快照")
        return result["sample"], result["elapsedMs"]

    try:
        yield read
    finally:
        tasker.post_stop().wait()


def metrics(samples):
    counts = dict(correct=0, wrong=0, unknown=0)
    by_field = {}
    for row in samples:
        for path, result in row["checks"].items():
            verdict = result["verdict"]
            counts[verdict] += 1
            by_field.setdefault(path, dict.fromkeys(counts, 0))[verdict] += 1
    times = [r["elapsedMs"] for r in samples]
    return dict(samples=len(samples), fields=sum(counts.values()), **counts, byField=by_field,
                medianMs=round(statistics.median(times), 2) if times else None,
                maxMs=max(times, default=None))


def evaluate(manifest, *, maa_bin=None, output=None):
    rows = load_manifest(Path(manifest), output)
    version = _framework(maa_bin)
    samples = []
    for layer in dict.fromkeys(r["layer"] for r in rows):
        with _reader(layer) as read:
            for row in rows:
                if row["layer"] != layer:
                    continue
                image, pixels = _frame(row["path"])
                if pixels != row["pixelSha256"]:
                    raise ValueError(f"截图在评估期间发生变化 {row['id']}")
                sample, elapsed = read(image)
                samples.append(dict(id=row["id"], split=row["split"], layer=layer, pixelSha256=pixels,
                                    elapsedMs=elapsed, samplingErrors=sample.get("samplingErrors", []),
                                    checks=compare(sample, row["expected"])))
    return dict(version=1, framework=version, timingScope="inspect_frame",
                metrics=metrics(samples), bySplit={s: metrics([r for r in samples if r["split"] == s])
                                                   for s in SPLITS}, samples=samples)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--maa-bin", type=Path, help="可选的本地 MaaFramework 动态库目录")
    parser.add_argument("--strict", action="store_true", help="存在未知字段时也返回失败")
    args = parser.parse_args(argv)
    try:
        report = evaluate(args.manifest, maa_bin=args.maa_bin, output=args.output)
        text = json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
    except (OSError, ValueError, ImportError, RuntimeError, cv2.error) as exc:
        print(f"评估未完成，{exc}", file=sys.stderr)
        return 2
    summary = {k: v for k, v in report["metrics"].items() if k != "byField"}
    print(json.dumps(summary))
    return int(bool(summary["wrong"] or (args.strict and summary["unknown"])
                    or any(r["samplingErrors"] for r in report["samples"])))


if __name__ == "__main__":
    raise SystemExit(main())
