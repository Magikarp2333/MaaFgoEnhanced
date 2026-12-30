"""自动编队和手动核对共享的六槽规则。输入和返回的位置索引均从 0 开始。"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

if __package__ and __package__.endswith(".modules.formation"):
    from ...battle.data.chaldea_roster import SUPPORT_TYPES, is_empty_member, requires_empty_equip
else:
    from battle.data.chaldea_roster import SUPPORT_TYPES, is_empty_member, requires_empty_equip


class FormationPlanError(ValueError):
    """将方案错误和无法确认的助战位置交给动作层报告。"""

    def __init__(self, message, *, unknown_support=None):
        super().__init__(message)
        self.unknown_support = unknown_support


def extract_equip(item):
    """兼容 Chaldea 当前的 equip1 与旧版 ceId/ceLimitBreak 字段。"""
    equip1 = item.get("equip1")
    if isinstance(equip1, dict) and equip1.get("id") is not None:
        equip_id = equip1.get("id")
        limit_break = equip1.get("limitBreak", item.get("ceLimitBreak", False))
    else:
        equip_id = item.get("ceId")
        limit_break = item.get("ceLimitBreak", False)
    try:
        equip_id = int(equip_id) if equip_id is not None else None
    except (TypeError, ValueError):
        equip_id = None
    return equip_id, bool(limit_break)


def farm_grand_preset(data):
    """出击和重新读取作业时核对同一份本人冠位预设。助战可与本人同 ID。"""
    meta = data.get("_maaFarm")
    proof = meta.get("grand") if isinstance(meta, dict) else None
    if (not isinstance(proof, dict) or proof.get("verified") is not True
            or proof.get("switchRequired") is not False or proof.get("bondMode") not in ("np50", "bond")
            or type(proof.get("grandGraphId")) is not int or not 10001 <= proof["grandGraphId"] <= 10011
            or type(proof.get("slot")) is not int or not 1 <= proof["slot"] <= 6):
        raise FormationPlanError("冠位作业缺少已核验的本人预设，或仍需手动切换羁绊礼装效果")
    team = data.get("team")
    parts = [team.get(key) if isinstance(team, dict) else None for key in ("onFieldSvts", "backupSvts")]
    if not all(isinstance(part, list) and len(part) == 3 for part in parts):
        raise FormationPlanError("冠位作业需要完整的六人阵容")
    rows = parts[0] + parts[1]
    if (not all(isinstance(m, dict) and type(m.get("svtId")) is int and m["svtId"] > 0
                and m.get("supportType") in ("none", "friend") for m in rows)
            or sum(m.get("supportType") == "friend" for m in rows) != 1):
        raise FormationPlanError("冠位作业需要六位指定从者和唯一指定助战")
    for slot, member in enumerate(rows, 1):
        if member.get("supportType") == "friend":
            if slot == proof["slot"] or member.get("maaSwapCE"):
                raise FormationPlanError("冠位作业不能用助战替代本人冠位或互换助战礼装")
        elif bool(member.get("grandSvt")) != (slot == proof["slot"]):
            raise FormationPlanError("本人冠位从者位置与方案不符")
        for key in ("equip1", "equip2", "equip3"):
            ce = member.get(key)
            if ce is not None and (not isinstance(ce, dict) or ce.get("candidates")):
                raise FormationPlanError("冠位作业不能替换已核验的礼装")
    owner = rows[proof["slot"] - 1]
    board = owner.get("classBoardData")
    if (owner.get("grandSvt") is not True or type(proof.get("svtId")) is not int or owner["svtId"] != proof["svtId"]
            or not isinstance(board, dict) or board.get("grandBondEquipSkillChange") is not (proof["bondMode"] == "np50")):
        raise FormationPlanError("本人冠位从者或羁绊效果与方案不符")
    for key in ("equip1", "equip2", "equip3"):
        ce = owner.get(key)
        if (not isinstance(ce, dict) or type(ce.get("id")) is not int or ce["id"] <= 0
                or type(ce.get("lv")) is not int or not 1 <= ce["lv"] <= 100
                or type(ce.get("limitBreak")) is not bool
                or proof.get(key) != {k: ce[k] for k in ("id", "lv", "limitBreak")}
                or any(type(proof[key][k]) is not type(ce[k]) for k in ("id", "lv", "limitBreak"))):
            raise FormationPlanError(f"本人冠位 {key} 的礼装、等级或满破状态与预设不符")
    return proof


def build_expected(share_data, servant_info, *, read_equip=extract_equip) -> list[dict]:
    """前排、候补分别填充至三格，保留旧礼装字段及同名副本、冠位要求。"""
    if not isinstance(share_data, dict):
        raise FormationPlanError(
            "未能加载方案，无法核对编队。请检查任务中填写的分享链接、队伍 ID 或方案文件名，"
            "也可以重新导入原方案后重试。"
        )
    if not isinstance(share_data.get("team"), dict):
        raise FormationPlanError(
            "已读取方案，但其中没有可用的编队。请在 Chaldea 或编队与战斗编辑器中"
            "补齐队伍，重新导出并导入后再试。"
        )
    team = share_data["team"]
    raw_slots = []
    for key in ("onFieldSvts", "backupSvts"):
        slots = list(team.get(key) or [])[:3]
        raw_slots.extend(slots + [None] * (3 - len(slots)))
    expected = []
    for index, item in enumerate(raw_slots):
        empty_equip = isinstance(item, dict) and requires_empty_equip(item)
        if is_empty_member(item):
            expected.append({
                "kind": "EMPTY", "svt_id": None, "equip_id": None,
                "equip_limit_break": False, "grand_svt": False, "slot": index,
            })
            continue
        if not isinstance(item, dict):
            raise FormationPlanError(f"invalid_chaldea_team: 槽位{index + 1}数据类型错误")
        support_type = str(item.get("supportType") or "").lower()
        svt_id = item.get("svtId")
        equip_id, equip_limit_break = read_equip(item)
        grand_svt = item.get("grandSvt") is True
        if support_type in SUPPORT_TYPES:
            any_servant = (support_type == "friend"
                           and (svt_id is None or type(svt_id) is int and svt_id == 0))
            if not any_servant and (type(svt_id) is not int or svt_id <= 0):
                raise FormationPlanError(
                    f"invalid_chaldea_team: 助战槽位{index + 1}没有有效 svtId"
                )
            servant = servant_info(svt_id) if not any_servant else None
            canonical_id = (None if any_servant else
                            int(servant["id"]) if servant is not None else svt_id)
            expected.append({
                "kind": "SUPPORT", "svt_id": canonical_id, "equip_id": equip_id,
                "equip_limit_break": equip_limit_break, "grand_svt": grand_svt,
                "slot": index,
            })
            continue
        if not isinstance(svt_id, int) or svt_id <= 0:
            raise FormationPlanError(f"invalid_chaldea_team: 槽位{index + 1}没有有效 svtId")
        servant = servant_info(svt_id)
        canonical_id = int(servant["id"]) if servant is not None else svt_id
        expected.append({
            "kind": "LOCAL", "svt_id": canonical_id, "equip_id": equip_id,
            "empty_equip": empty_equip,
            "copy_spec": (item.get("lv"), item.get("limitCount"), item.get("maaCopyFace")),
            "copy_np": item.get("tdLv"), "copy_skills": tuple(item.get("skillLvs") or ()),
            **({"verify_grand": tuple((item.get(f"equip{i}") or {}).get("id") for i in (1, 2, 3))}
               if grand_svt and item.get("maaVerifyGrand") is True else {}),
            "equip_limit_break": equip_limit_break, "grand_svt": grand_svt,
            "slot": index,
        })
    return expected


def matches(expected, current):
    if expected["kind"] == "LOCAL":
        return current["kind"] == "LOCAL" and current["svt_id"] == expected["svt_id"]
    if expected["kind"] == "SUPPORT":
        return (
            current["kind"] == "SUPPORT"
            and (
                expected.get("svt_id") is None
                or current.get("svt_id") == expected["svt_id"]
            )
        )
    # 未指定的槽位可保留原成员，也可作为拖动来源。
    return True


def first_mismatch(expected, current, *, match=matches):
    return next((i for i, (target, actual) in enumerate(zip(expected, current))
                 if not match(target, actual)), None)


def _local_counts(slots):
    return Counter(item["svt_id"] for item in slots if item["kind"] == "LOCAL")


@dataclass(frozen=True)
class LocalCoverage:
    total: int
    missing: int

    @property
    def should_clear(self):
        return self.total > 0 and self.missing * 2 >= self.total


def local_coverage(expected, current) -> LocalCoverage:
    """只按自有从者及所需副本数比较。位置偏差可由拖动修正。"""
    required = _local_counts(expected)
    missing = required - _local_counts(current)
    return LocalCoverage(sum(required.values()), sum(missing.values()))


def can_move_from(expected, actual, *, match=matches):
    """不移动已匹配的从者。未指定槽位中的候选可以移出。"""
    if expected["kind"] == "EMPTY":
        return actual["kind"] != "EMPTY"
    return not match(expected, actual)


def next_swap(expected, current, *, match=matches, same_item=None, movable=None) -> tuple[int, int] | None:
    """只返回一步 (来源, 目标)，每次拖动后由调用方读取真实布局再规划。

    对重复 ID 保留已满足自身目标的成员，避免来回拖动。可选钩子兼容动作子类。
    """
    for target, item in enumerate(expected):
        if item["kind"] == "EMPTY" or match(item, current[target]):
            continue
        for source, actual in enumerate(current):
            if source == target:
                continue
            same = same_item(actual, item) if same_item else match(item, actual)
            if not same:
                continue
            allowed = (movable(source, actual) if movable
                       else can_move_from(expected[source], actual, match=match))
            if allowed:
                return source, target
    return None


def support_relocation(expected, current) -> tuple[int, int] | None:
    """方案没有指定助战时，优先保留原空位，否则选第一个未指定槽位。"""
    source = next((i for i, item in enumerate(current) if item["kind"] == "SUPPORT"), None)
    if source is None:
        return None
    if expected[source]["kind"] == "EMPTY":
        return source, source
    target = next((i for i, item in enumerate(expected) if item["kind"] == "EMPTY"), None)
    if target is None:
        raise FormationPlanError("support_relocation_failed: Chaldea 无空位，无法保留当前助战")
    return source, target


@dataclass(frozen=True)
class SupportDecision:
    message: str
    substitute_index: int | None = None


def support_target(expected, current, expected_support_count, *, substitute, servant_name) -> SupportDecision:
    """验证助战的身份与位置。若允许替代，返回要改为助战的自有槽位，保留输入不变。"""
    support_indices = [
        index for index, item in enumerate(current) if item["kind"] == "SUPPORT"
    ]
    if len(support_indices) > 1:
        positions = "、".join(str(index + 1) for index in support_indices)
        raise FormationPlanError(
            f"当前编队的{positions}号位均识别到助战标记，无法确定要核对哪位助战。"
            "请在游戏中确认队伍只使用一位助战后重试。"
        )

    if not expected_support_count and not substitute:
        return SupportDecision("[自动编队] 未开启助战替代；沿用空位安置规则")

    target_index = None
    expected_id = None
    if expected_support_count:
        target_index = next(
            index for index, item in enumerate(expected)
            if item["kind"] == "SUPPORT"
        )
        expected_id = expected[target_index]["svt_id"]
        requirement = f"方案要求{target_index + 1}号位使用助战。"
        if expected_id is not None:
            requirement = f"方案要求{target_index + 1}号位借用{servant_name(expected_id)}。"
        retry = "请返回游戏的助战选择界面，核对所选助战是否符合方案后重试。"
    else:
        requirement = "已开启「是否用助战代替编队数据」，需要借用与方案内自有从者同名的助战。"
        retry = (
            "请在游戏中核对所选助战，或关闭「是否用助战代替编队数据」后重试。"
        )

    if not support_indices:
        raise FormationPlanError(f"当前编队未识别到助战，无法完成编队核对。{requirement}{retry}")

    support_index = support_indices[0]
    actual = current[support_index]
    actual_id = actual.get("svt_id")
    position = f"当前编队的{support_index + 1}号位"
    if actual_id is None and (expected_id is not None or target_index is None):
        if actual.get("hidden_servant"):
            problem = f"{position}助战显示为「未知从者」，无法核对身份。"
            retry += "如果正在运行战斗任务，也可开启「自动处理编队限制情况」后重试。"
        else:
            problem = f"{position}有助战，但未能确认是哪位从者，无法完成编队核对。"
        raise FormationPlanError(
            f"{problem}{requirement}{retry}",
            unknown_support=None if actual.get("hidden_servant") else support_index,
        )

    if target_index is not None:
        if expected_id is not None and actual_id != expected_id:
            raise FormationPlanError(
                f"{position}助战识别为{servant_name(actual_id)}，与方案不符。"
                f"{requirement}请返回游戏的助战选择界面，改选方案指定的从者后重试。"
            )
        if expected_id is None:
            return SupportDecision(
                f"[自动编队] 助战不要求英灵，已校验助战标记；目标槽位{target_index + 1}"
            )
        return SupportDecision(
            f"[自动编队] 助战身份校验通过：svtId={actual_id}，"
            f"目标槽位{target_index + 1}"
        )

    candidate_indices = [
        index for index, item in enumerate(expected)
        if item["kind"] == "LOCAL" and item["svt_id"] == actual_id
    ]
    if not candidate_indices:
        raise FormationPlanError(
            f"{position}助战识别为{servant_name(actual_id)}，"
            f"无法替代方案内的自有从者。{requirement}{retry}"
        )
    target_index = (
        support_index if support_index in candidate_indices else candidate_indices[0]
    )
    if expected[target_index].get("empty_equip"):
        raise FormationPlanError(f"第{target_index + 1}位要求空礼装槽，不能由助战替代")
    return SupportDecision(
        f"[自动编队] 助战替代生效：svtId={actual_id}，"
        f"代替 Chaldea 槽位{target_index + 1}的同名本地从者",
        substitute_index=target_index,
    )


def validate_manual(expected, current, servant_name) -> None:
    """核对所有自有成员和数量，不能把同名助战当作缺少的自有从者。"""
    expected_counts = _local_counts(expected)
    current_counts = _local_counts(current)
    # Chaldea 未指定的槽位沿用自动编队既有语义：不要求为空，也不限制
    # 其中保留的其他本地从者。这里只验证所有目标本地从者（含重复数量）
    # 都确实存在于当前六槽，之后再由位置检查决定是否需要换位。
    missing_counts = expected_counts - current_counts
    if not missing_counts:
        return
    hidden_slots = [str(index) for index, item in enumerate(current, 1)
                    if item.get("hidden_servant") and item["kind"] == "OTHER"]
    # 方案已指定助战时，同名助战和自有从者可能需要同时上场。
    support_slot = None
    if (not hidden_slots and len(missing_counts) == 1
            and not any(item["kind"] == "SUPPORT" for item in expected)):
        support_slot = next((
            index for index, item in enumerate(current, 1)
            if item["kind"] == "SUPPORT" and item.get("svt_id") in missing_counts
        ), None)
    missing_servants = []
    for svt_id, count in missing_counts.items():
        positions = "、".join(
            str(index) for index, item in enumerate(expected, 1)
            if item["kind"] == "LOCAL" and item["svt_id"] == svt_id
        )
        name = servant_name(svt_id)
        if support_slot is not None and expected_counts[svt_id] == 1:
            raise FormationPlanError(
                f"当前{support_slot}号位识别到助战{name}，但方案要求{positions}号位使用自有从者，"
                "手动编队无法用助战替代。"
                f"如需借用，请在编队编辑器中将{positions}号位的「成员类型」改为「好友助战」，"
                "保存后重试。若使用 Chaldea，请标记该从者为助战，重新导出并导入后重试。"
            )
        description = f"{positions}号位要求{name}"
        if expected_counts[svt_id] > 1:
            description += f"（还差{count}位未确认）"
        missing_servants.append(description)

    problem = "当前编队未能确认方案要求的自有从者，无法完成编队核对。"
    retry = "请在游戏中按方案核对自有从者，调整编队后重试。"
    if hidden_slots:
        problem = f"当前编队的{'、'.join(hidden_slots)}号位显示为「未知从者」，无法完成编队核对。"
        retry += "如果正在运行战斗任务，也可开启「自动处理编队限制情况」后重试。"
    raise FormationPlanError(f"{problem}方案中{'，'.join(missing_servants)}。{retry}")
