"""Pure CN loot-screen QP parsing shared by live guards and offline replay."""
import math
import re
import unicodedata


NUMBER = r"(?:0|[1-9][0-9]{0,2}(?:,[0-9]{3})+|[1-9][0-9]*)"
MIN_SCORE = .94
CONFIRMED_SCORE = .97
LOOT_ROI = (90, 474, 540, 135)


def _clean(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


def _value(value=None, confidence=0., reason=None):
    return {"value": value, "confidence": round(float(confidence), 5), "reason": reason}


def _number(text, earned=False):
    text = _clean(text)
    if earned:
        if not text.startswith("+"):
            return None
        text = text[1:]
    if len(text) > 13 or not re.fullmatch(NUMBER, text):
        return None
    value = int(text.replace(",", ""))
    return value if value < 10_000_000_000 else None


def _unique(hits, parse):
    # High-confidence digits alone are insufficient. Match the expected
    # anchored field as a whole and reject multiple candidates in one region.
    candidates = [(v, hit.score) for hit in hits if (v := parse(hit.text)) is not None]
    if len(candidates) != 1:
        return _value(reason="ambiguous" if candidates else "unreadable")
    value, score = candidates[0]
    if not math.isfinite(score) or not MIN_SCORE <= score <= 1:
        return _value(reason="low_confidence")
    return _value(value, score)


def _confirmed(first, second):
    if first["value"] is None:
        return first
    if second["value"] is None:
        return second
    if first["value"] != second["value"]:
        return _value(reason="conflicting_values")
    return _value(first["value"], min(first["confidence"], second["confidence"]))


def _qp(hits, ocr, *, earned=False, enhancement=False):
    # The loot panel expands from 90% to 100%. Align each number with
    # the named row before running a second, recognition-only crop.
    label = "获得量子合计" if earned else "持有量子"
    split = 690 if enhancement else 327
    low, high = (672, 711) if enhancement else (490, 531) if earned else (535, 598)
    labels = [h for h in hits if h.box[0] < split and _clean(h.text) == label
              and low <= h.box[1] + h.box[3]/2 <= high]
    if len(labels) != 1 or not MIN_SCORE <= labels[0].score <= 1:
        return _value(reason="label_unconfirmed")

    def parse(text):
        return _number(text, earned)

    center = labels[0].box[1] + labels[0].box[3]/2
    numbers = [h for h in hits if h.box[0] >= split and abs(h.box[1]+h.box[3]/2-center) <= 8
               and parse(h.text) is not None]
    detected = _unique(numbers, parse)
    # A spaced "+" can depress the panel OCR score even on a clean row.
    # Its box is a locator only. Both independent crop reads must confirm
    # the same digits, and any contradictory read vetoes the frame.
    spaced = (earned and len(numbers) == 1 and 0 <= numbers[0].score < CONFIRMED_SCORE
              and labels[0].score >= CONFIRMED_SCORE
              and re.fullmatch(r"\+\s+" + NUMBER, unicodedata.normalize("NFKC", numbers[0].text).strip()))
    if detected["value"] is None and not spaced:
        return detected
    x, y, w, h = numbers[0].box
    roi = (x-5, y-3, w+10, h+6)
    line = _unique(ocr(roi, True), parse)
    result = _confirmed(detected, line)
    if spaced and line["confidence"] >= CONFIRMED_SCORE:
        if parse(numbers[0].text) != line["value"]:
            return _value(reason="conflicting_values")
        # Tight padding avoids merging the leading plus with the row's
        # background. Never promote the weak panel hit on its own.
        local = ocr((x-4, y-4, w+8, h+8), False)
        if local:
            if len(local) != 1:
                return _value(reason="ambiguous")
            rx, ry, rw, rh = local[0].box
            if max(abs(rx-x), abs(ry-y), abs(rx+rw-x-w), abs(ry+rh-y-h)) > 8:
                return _value(reason="gain_box_changed")
            checked = _confirmed(_unique(local, parse), line)
            if detected["value"] is not None or checked["confidence"] >= CONFIRMED_SCORE:
                result = checked
    if result["value"] is not None:
        result["confidence"] = min(result["confidence"], round(labels[0].score, 5))
    return result


def read_loot(ocr):
    """Return separate numeric observations for held and newly earned QP."""
    hits = ocr(LOOT_ROI, False)
    if not any(_clean(hit.text) in ("获得量子合计", "持有量子") for hit in hits):
        return None
    balance = _qp(hits, ocr)
    earned = _qp(hits, ocr, earned=True)
    if "label_unconfirmed" in (balance["reason"], earned["reason"]):
        # A lone label can belong to an enhancement confirmation instead.
        balance = earned = _value(reason="loot_labels_unconfirmed")
    return {"scene": "battle_loot", "qp": balance, "qpGain": earned}
