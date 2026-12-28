"""Raid and Merlin evidence checks. Only host actions can capture frames, spend or click."""
from __future__ import annotations


LIMIT = 9_800_000_000
NODES = ("作战成功_结束战斗", "作战成功_结束战斗_继续")
ROI = (920, 580, 340, 120)
ACTION = "raid_loot_guard"
MERLIN_SWIPES = 5


def require(test, reason):
    if not test:
        raise ValueError(reason)


def next_box(box, roi):
    x, y, w, h = tuple(box)
    left, top, width, height = roi
    require(all(type(n) is int for n in (x, y, w, h)) and w > 0 and h > 0
            and left <= x < x+w <= left+width and top <= y < y+h <= top+height, "下一步位置异常")
    return x, y, w, h


def loot_reading(result, box, *, confirmed, minimum):
    """The held balance must be confirmed, even when only the gain will be rechecked."""
    require(result is not None, "未确认战利品页量子标签")
    held, earned = result["qp"], result["qpGain"]
    require(type(held["value"]) is int and confirmed <= held["confidence"] <= 1,
            f"qp 未核实 {held['reason'] or 'low_confidence'} score={held['confidence']}")
    require(type(earned["value"]) is int and minimum <= earned["confidence"] <= 1,
            f"qpGain 未核实 {earned['reason'] or 'low_confidence'} score={earned['confidence']}")
    balance, gain = held["value"], earned["value"]
    require(0 < gain <= balance, "持有量子和获得量子不符")
    return (balance, gain, box), earned["confidence"]


def recheck_index(first, second, original, score1, score2, *, confirmed) -> int | None:
    """Return the strong frame's index for a gain-only recheck. Conflicts always stop."""
    require(first == second and second[2] == original, "两次量子或下一步位置不一致")
    if min(score1, score2) < confirmed:
        scores = f"{score1:.5f}/{score2:.5f}"
        require(max(score1, score2) >= confirmed, f"两帧获得量子均未核实 {scores}")
        return 0 if score1 >= confirmed else 1
    return None


def verify_extra(second, third, score3, *, confirmed):
    require(third == second, "量子复核值或下一步位置不一致")
    require(score3 >= confirmed, f"量子复核置信度不足 {score3:.5f}")


def overflow_allowed(options):
    return options.get("raid_qp_guard") is True and options.get("raid_qp_overflow") is True


def verify_balance(balance, previous, *, limit):
    if balance < limit:
        require(previous is None or balance > previous, "重复结算或持有量子未递增")


def verify_merlin_party(slots):
    third = slots[2]
    require(third.slot == 3 and third.status == "identified" and third.servant_id == "500800"
            and third.is_support is True and sum(s.is_support is True for s in slots) == 1,
            "三号位未核实为唯一助战梅林，停止出击")


def merlin_detail(score_at, brightness, locate_row):
    """Return None for an uncertain page, False for no match, or the matched skill row and score.

    Query the close button and servant details before looking for skill 2. Read each part of
    the row at the same shift. An arrow from the support list alone cannot authorize entry.
    """
    if (score_at(1142, 5, 108, 55) < .95 or
            score_at(1183, 62, 68, 25) < .92 or
            score_at(4, 5, 67, 71) < .94 or
            score_at(500, 104, 167, 60) < .90 or
            brightness() < 175):
        return None
    score, left, top = locate_row()
    shift = top + 176 - 188
    if (score < .93 or abs(left - 31) > 2 or
            score_at(535, 191, 76, 28, shift) < .89 or  # 第二技能
            score_at(847, 189, 27, 29, shift) < .90 or  # A+
            score_at(927, 189, 41, 30, shift) < .90 or  # 10
            score_at(968, 188, 34, 31, shift) < .89):   # 强化标识
        return False
    return top + 176, score


def stable_merlin(previous, value):
    """Only two consecutive matching readings may request a swipe or pass the detail check."""
    if value is False and previous is False:
        return False
    if value and previous and abs(value[0] - previous[0]) <= 2:
        return min(value[1], previous[1])
    return None
