"""Extra perception requested by tactical plans only. All coordinates use Maa's 720p frame."""
from dataclasses import replace
from functools import lru_cache
import re
import time

from ..core.tactics import label, require
from ..core.enums import Scene
from . import perception

if __package__ and __package__.endswith(".battle.perception"):
    from ...core.paths import instance_root
else:
    from core.paths import instance_root


ROOT = instance_root()
TEMPLATES = ROOT / "config" / "Tactics"


@lru_cache(maxsize=128)
def template(group, name):
    import cv2
    import numpy as np
    directory = (TEMPLATES / group).resolve()
    path = (directory / (label(name) + ".png")).resolve()
    require(path.parent == directory and path.is_file() and path.stat().st_size <= 4_000_000,
            f"缺少或无效模板 {group}/{name}.png")
    image = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    require(image is not None and image.std(axis=(0, 1)).max() > 3, f"模板不可用 {name}")
    return image


def match(image, roi, icon, threshold=.86):
    import cv2
    x, y, w, h = roi
    if x < 0 or y < 0 or x+w > image.shape[1] or y+h > image.shape[0]:
        return None
    if h < icon.shape[0] or w < icon.shape[1]:
        return None
    region = image[y:y+h, x:x+w]
    score = float(cv2.matchTemplate(region, icon, cv2.TM_CCOEFF_NORMED).max())
    if score >= threshold:
        return True
    return False if score < threshold - .08 else None


def ocr(ctx, frame, roi, pattern, *, line=False):
    node = "战斗_指令卡_暴击率"
    param = {"roi": list(roi), "only_rec": line, "expected": pattern, "threshold": .86}
    result = ctx.run_recognition(node, frame, {node: {"recognition": {"param": param}}})
    if result and result.hit and result.best_result:
        return result.best_result.text.strip()
    return None


def read_numbers(ctx, frame, slots):
    numbers = {}
    for slot in slots:
        x = (232, 548, 866)[slot-1]
        text = ocr(ctx, frame, (x-3, 654, 57, 27), r"^[0-9]{1,3}%?$", line=True)
        if text and re.fullmatch(r"[0-9]{1,3}%?", text):
            value = int(text.rstrip("%"))
            if value <= 300:
                numbers[slot] = value
    return numbers


def sample(runtime, scene, read):
    """Require two agreeing samples from the same scene. Never combine different hands."""
    values = []
    for attempt in range(3):
        if runtime.ctx.tasker.stopping:
            raise ValueError("stopped")
        if attempt:
            time.sleep(.5)
            image = runtime.controller.post_screencap().wait().get()
            if image is None or perception.detect_scene(runtime.ctx, image) is not scene:
                continue
        else:
            image = runtime._observation_image
        values.append(read(image))
    return {key: value for row in values for key, value in row.items()
            if value is not None and sum(r.get(key) == value for r in values) >= 2}


def main_evidence(runtime, cond):
    slots = {r[0] for r in cond.get("np", ())}
    slots.update(slot for slot, mode, _ in cond.get("ready", ()) if mode == "number")
    status = cond.get("statuses", ())
    if not slots and not status:
        return {}, {}

    def observe(image):
        result = read_numbers(runtime.ctx, image, slots)
        for slot, name, _ in status:
            result[slot, name] = match(image, (20 + (slot - 1)*317, 480, 287, 73), template("status", name))
        return result

    values = sample(runtime, Scene.MAIN_BATTLE, observe)
    return ({k: v for k, v in values.items() if isinstance(k, int)},
            {k: v for k, v in values.items() if isinstance(k, tuple)})


def gauge_evidence(runtime, slots):
    def observe(image):
        import cv2
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        return {(i, "gauge"): float(gray[676:684, x:x+8].mean()) >= 127.5
                for i, x in enumerate((301, 617, 936), 1) if i in slots}
    return sample(runtime, Scene.COMMAND_SELECTION, observe)


def enrich(runtime, state, rows):
    selectors = [s for row in rows for group in (*row["slots"], row.get("include", ()), row.get("exclude", ()))
                 for s in group]
    codes = {s["code"]: template("codes", s["code"]) for s in selectors if "code" in s}
    need_crit = any("maxCrit" in s or "minCrit" in s for s in selectors)
    cards = []
    for card in state.cards:
        if card.can_attack:
            x = (card.ui_slot - 1) * 256
            evidence = {k: match(runtime._observation_image, (x+148, 346, 108, 175), icon)
                        for k, icon in codes.items()}
            require(None not in evidence.values(), "纹章读数不确定")
            crit = card.crit_percent
            if crit is None and need_crit:
                crit = perception._detect_crit_percent(runtime.ctx, runtime._observation_image, card.ui_slot)
            card = replace(card, crit_percent=crit, codes=tuple(k for k, hit in evidence.items() if hit))
        cards.append(card)
    return replace(state, cards=tuple(cards))
