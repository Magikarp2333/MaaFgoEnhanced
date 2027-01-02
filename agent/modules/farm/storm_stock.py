"""Read the CN terminal's bottom-left Storm Pod and AP counters."""
from pathlib import Path
import re


def load_reader(root):
    if __package__ and __package__.endswith(".modules.farm"):
        from ...utils.line_ocr import load_reader as load
    else:
        from utils.line_ocr import load_reader as load
    return load(root)


def _read_pair(image, first, second, *, reader=None):
    import numpy as np
    if (not isinstance(image, np.ndarray) or image.dtype != np.uint8
            or image.shape not in ((720, 1280, 3), (720, 1280, 4))):
        return None
    try:
        if reader is None:
            reader = load_reader(str(Path(__file__).resolve().parents[3]))
        result = []
        for x, y, w, h in (first, second):
            text, score = reader.read(image[y:y+h, x:x+w, :3])
            if not isinstance(text, str) or not 0 <= score <= 1:
                return None
            result.append((text, score))
        return result
    except Exception:
        # Missing model, failed inference or malformed OCR result.
        return None


def read_stock(image) -> int | None:
    """Read one normalized frame. The caller verifies the scene and repeats the read."""
    # An isolated 0 often resembles a letter. Keep the slash and capacity in
    # both crops and never guess a quantity from a partial or conflicting read.
    # Keep the top of the slash in view and avoid the changing portrait
    # under the counter. Verify at two widths with the same left margin.
    pair = _read_pair(image, (347, 662, 40, 21), (347, 662, 38, 21))
    if not pair:
        return None
    (text, score), (other, confidence) = pair
    if other != text or not re.fullmatch(r"[0-9]/9", text):
        return None
    # A zero still needs a second frame and matching shop and order counters.
    minimum = .85 if text == "0/9" and max(score, confidence) >= .92 else .90
    return int(text[0]) if min(score, confidence) >= minimum else None


def read_energy(image, *, reader=None) -> tuple[int, int] | None:
    """Require the labelled AP line and a separate numbers-only read to agree."""
    pair = _read_pair(image, (173, 663, 142, 22), (237, 663, 77, 22), reader=reader)
    if pair and any("/" not in text for text, _ in pair) and pair[1][0]:
        # The narrow 1080p HUD crops can clip the slash. Require the same
        # digits and reject a different slash position on the wider read.
        original = pair
        pair = _read_pair(image, (168, 660, 149, 27), (238, 661, 74, 22), reader=reader)
        if pair and any(old not in (new, new.replace("/", "")) for (old, _), (new, _) in zip(original, pair)):
            return None
    if not pair:
        return None
    (line, score), (value, confidence) = pair
    if min(score, confidence) < .95 or line != "行动力" + value:
        return None
    # AP can exceed the displayed recovery cap. Never infer a missing slash.
    match = re.fullmatch(r"(0|[1-9][0-9]{0,2})/([1-9][0-9]{0,2})", value)
    return (int(match[1]), int(match[2])) if match else None


def read_ap(image) -> int | None:
    reading = read_energy(image)
    return reading[0] if reading else None


def read_home_counter(tour, read_counter):
    """Read the verified terminal twice, without opening menus or retaining frames."""
    def read():
        image = tour.s._frame()
        return read_counter(image) if tour.at_home(image) else None

    first = read()
    return first if first is not None and read() == first else None


def read_home_ap(tour) -> int | None:
    energy = read_home_counter(tour, read_energy)
    return energy[0] if energy else None


def read_home_stock(tour) -> int | None:
    return read_home_counter(tour, read_stock)
