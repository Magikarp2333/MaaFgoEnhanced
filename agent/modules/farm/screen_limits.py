"""Read only labelled counters. No roster, account or raw OCR data leave this module."""
import re
import unicodedata

from .storm_stock import load_reader, read_energy, read_home_counter


_N = r"(0|[1-9][0-9]{0,2})"
_PAIR = _N + r"/([1-9][0-9]{0,2})"
_COST = r"(?:总消耗|总COST|TOTALCOST|COST)"
_ENERGY = r"(?:行动力|AP|AP当前|当前AP|剩余AP)"
_FEE = r"(?:AP消耗|消耗AP|AP)"


def _text(value, score=1.0):
    if (not isinstance(value, str) or len(value) > 64 or type(score) not in (int, float)
            or not .95 <= score <= 1):
        return ""
    return "".join(unicodedata.normalize("NFKC", value).upper().split())


def _lines(lines):
    """Join split labels only when their OCR boxes establish a common counter."""
    labels, numbers = [], []
    for line in lines:
        if isinstance(line, str):
            yield _text(line)
            continue
        get = line.get if isinstance(line, dict) else lambda k, v=None: getattr(line, k, v)
        text = _text(get("text"), get("score", 1.0))
        yield text
        box = get("box")
        if (not text or not isinstance(box, (list, tuple)) or len(box) != 4
                or not all(type(v) in (float, int) and 0 <= v <= 10000 for v in box)
                or min(box[2:]) <= 0):
            continue
        if re.fullmatch(f"(?:{_ENERGY}|{_COST}|{_FEE}):?", text):
            labels.append((text, box))
        elif re.fullmatch(f"{_N}|{_PAIR}", text):
            numbers.append((text, box))
    for label, (x, y, w, h) in labels:
        for value, (nx, ny, nw, nh) in numbers:
            inline = abs(y + h / 2 - ny - nh / 2) < min(h, nh) / 2 and -4 <= nx - x - w <= h
            below = (re.fullmatch(_COST, label.rstrip(":")) and "/" in value
                     and -4 <= ny - y - h <= h and abs(x + w / 2 - nx - nw / 2) < nw / 3)
            if inline or below:
                yield label + value


def read_limits(lines):
    """Parse quest-card AP, terminal AP and total party COST independently."""
    if isinstance(lines, dict) and "lines" in lines:
        lines = lines["lines"]
    if isinstance(lines, (str, dict)):
        lines = [lines]
    fees, energy, costs = set(), set(), set()
    for text in _lines(lines or ()):
        if match := re.fullmatch(_FEE + ":?" + _N, text):
            fees.add(int(match[1]))
        elif match := re.fullmatch(_ENERGY + ":?" + _PAIR, text):
            energy.add((int(match[1]), int(match[2])))
        elif match := re.fullmatch(_COST + ":?" + _PAIR, text):
            costs.add((int(match[1]), int(match[2])))
    result = {}
    if len(fees) == 1:
        result["apCost"] = fees.pop()
    if len(energy) == 1:
        result["apCurrent"], result["apMax"] = energy.pop()
    if len(costs) == 1:
        used, cap = costs.pop()
        if used <= 300 and cap <= 300:
            result.update(costUsed=used, costMax=cap)
    return result


def _frame(image):
    import numpy as np
    return (isinstance(image, np.ndarray) and image.dtype == np.uint8
            and image.shape in ((720, 1280, 3), (720, 1280, 4)))


def _crop(reader, image, left, top, right, bottom):
    try:
        return _text(*reader.read(image[top:bottom, left:right, :3]))
    except Exception:
        return ""


def _labelled(reader, image, label, whole, digits):
    """Require the text label and a second read of just its value to agree."""
    line = _crop(reader, image, *whole)
    if not line.startswith(label):
        return ""
    value = line.removeprefix(label).removeprefix(":")
    return value if value and _crop(reader, image, *digits) == value else ""


def read_current_ap(reader, image):
    """The HUD moves down slightly on wide displays with a centred game area."""
    pair = read_energy(image, reader=reader)
    if pair:
        return dict(apCurrent=pair[0], apMax=pair[1])
    if reader is None or not _frame(image):
        return {}
    value = _labelled(reader, image, "行动力", (164, 672, 316, 700), (228, 672, 317, 700))
    return read_limits("行动力" + value)


def read_master_level(reader, image):
    """The player's level is the left number above the bottom-left AP gauge."""
    if not _frame(image):
        return {}
    level = _labelled(reader, image, "等级", (212, 610, 324, 644), (254, 609, 321, 643))
    if not re.fullmatch(r"[1-9][0-9]{0,2}", level):
        return {}
    maximum = _crop(reader, image, 331, 612, 378, 644)
    if not re.fullmatch(r"[1-9][0-9]{2}", maximum) or not int(level) <= int(maximum) <= 200:
        return {}
    return {"masterLevel": int(level)}


def read_home_level(tour):
    """Read a verified account's level in this task only. Never reuse another task's frame."""
    try:
        reader = load_reader(str(tour.root))
    except Exception:
        return None
    return read_home_counter(tour, lambda image: read_master_level(reader, image).get("masterLevel"))


def read_confirmation_limits(reader, image):
    """Read the four foreground counters after the caller confirms a quest dialog."""
    if not _frame(image):
        return {}
    # Keep the digit crop clear of map markers on the translucent dialog.
    fee = _labelled(reader, image, "AP消耗", (478, 255, 801, 303), (713, 263, 786, 300))
    ap = _labelled(reader, image, "AP当前", (478, 301, 801, 341), (635, 302, 795, 336))
    result = read_limits(["AP消耗" + fee, "AP当前" + ap])
    pod = _labelled(reader, image, "风暴罐消耗", (578, 355, 839, 391), (788, 357, 840, 393))
    held = _labelled(reader, image, "风暴罐持有", (578, 391, 848, 430), (788, 393, 840, 424))
    if pod == "1":
        result["podsCost"] = 1
    if re.fullmatch("[0-9]", held):
        result["podsCurrent"] = int(held)
    return result


def read_formation_cost(reader, image):
    """After identifying the party screen, read its bottom-right total twice."""
    if not _frame(image):
        return {}
    label = _crop(reader, image, 940, 646, 1068, 674)
    if label not in ("总消耗", "TOTALCOST"):
        return {}
    first = _crop(reader, image, 913, 675, 1069, 712)
    second = _crop(reader, image, 916, 672, 1066, 711)
    return read_limits([label + first]) if first and first == second else {}
