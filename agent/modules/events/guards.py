"""Raid and Merlin evidence checks. Only host actions can capture frames, spend or click."""
from __future__ import annotations


LIMIT = 9_800_000_000
NODES = ("作战成功_结束战斗", "作战成功_结束战斗_继续")
ROI = (920, 580, 340, 120)
ACTION = "raid_loot_guard"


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


def verify_merlin_party(slots, expected_face):
    require(len(slots) == 6, "编队号位不全，停止出击")
    third = slots[2]
    require(third.slot == 3 and third.status == "identified" and third.servant_id == "500800"
            and all(s.is_support is (index == 2) for index, s in enumerate(slots)),
            "三号位未核实为唯一助战梅林，停止出击")
    require(expected_face and third.matched_template.rsplit("/", 1)[-1] == expected_face,
            "三号位头像与本场助战选择不符，停止出击")
