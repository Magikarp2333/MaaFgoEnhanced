"""同名从者的候选、练度排序和共享羁绊规则。仅处理调用方提供的数据。"""
from __future__ import annotations

from dataclasses import dataclass, replace
import re
import unicodedata


@dataclass(frozen=True)
class CopyInfo:
    level: int
    cap: int
    ascension: int
    bond: int
    bond_limit: int
    np_level: int | None = None
    skills: tuple[int | None, ...] = ()

    def matches(self, spec):
        level, stage, _ = spec
        return ((level is None or self.level == level)
                and (stage is None or self.ascension == stage))

    def required_fields(self):
        fields = {str(i) for i, n in enumerate(self.skills, 1) if n is not None}
        if self.np_level is not None:
            fields.add("np")
        return fields


class NoAvailableCopy(ValueError):
    """The servant's shared bond is capped, regardless of which copy is selected."""


def needs_review(target, *, strict=False, suspect_ids=()):
    """已确认身份的在队成员，仅按作业要求或本任务的异常记录在编队页复核。"""
    if target["kind"] != "LOCAL":
        return False
    if target.get("grand_svt"):
        return strict and bool(target.get("farm_grand"))
    return (strict or target.get("svt_id") in suspect_ids
            or any(v is not None for v in (target.get("copy_spec") or ()))
            or target.get("copy_np") is not None
            or any(target.get("copy_skills") or ()))


def validate_spec(spec):
    level, stage, face = spec
    if level is not None and (type(level) is not int or not 1 <= level <= 120):
        raise ValueError("目标从者的实际等级 lv 必须为 1 至 120")
    if stage is not None and (type(stage) is not int or not 0 <= stage <= 4):
        raise ValueError("再临阶段 limitCount 必须为 0 至 4")
    if face is not None and (level is None or not isinstance(face, str)
                             or not re.fullmatch(r"f_[0-9]+d?\.png", face)):
        raise ValueError("指定同名头像时须提供等级和有效的 maaCopyFace")


def parse_detail(text, stage, pair):
    raw = unicodedata.normalize("NFKC", text).strip()
    match = re.fullmatch(r"([1-9][0-9]{0,2})\s*/\s*([1-9][0-9]{0,2})", raw)
    if not match:
        return None
    level, cap = map(int, match.groups())
    if not level <= cap <= 120:
        return None
    return CopyInfo(level, cap, stage, *pair)


def training_fields(hits):
    """国服能力详情。以技能编号和充能时间定位主动技能，排除职阶、追加和效果说明。"""
    words = []
    for hit in hits:
        x, y, _, height = hit.box
        text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", hit.text))
        # 国服的“技能 1”因数字前空格常只有 0.89。仅放宽固定列的编号，
        # 仍须匹配高置信度的充能时间、同行等级，并在下一帧复核。
        skill_label = 520 <= x <= 555 and re.fullmatch(r"技能[123]", text)
        if not (.85 if skill_label else .90) <= hit.score <= 1:
            continue
        words.append((x, y + height / 2, text))
    def active_row(x, y):
        return (520 <= x <= 555
                and any(515 <= cx <= 555 and 21 <= cy-y <= 45 and text == "充能时间"
                        for cx, cy, text in words))

    # 国服偶尔把“技能 1”截为“技能”。仅用同屏且带充能时间的相邻主动
    # 技能定位（行距 137~138 px），不能用礼装、追加或职阶技能推测。
    numbered = [(y, int(t[-1])) for x, y, t in words
                if re.fullmatch(r"技能[123]", t) and active_row(x, y)]
    fields = {}
    for x, y, label in words:
        if 744 <= x <= 793 and label == "宝具等级":
            key, left, pattern = "np", 900, r"([1-5])/5"
        elif re.fullmatch(r"技能[123]?", label) and active_row(x, y):
            key = label[-1]
            if label == "技能":
                inferred = {n + (1 if y > cy else -1) for cy, n in numbered
                            if 132 <= abs(y-cy) <= 143}
                if len(inferred) != 1 or not inferred <= {1, 2, 3}:
                    continue
                key = str(inferred.pop())
            # 强化后的技能名会把金色三角一并识别为行尾的 ▲。
            left, pattern = 750, r".+等级(10|[1-9])▲?"
        else:
            continue
        values = [int(m[1]) for tx, ty, text in words
                  if left <= tx <= left+50 and abs(ty-y) <= 9 and (m := re.fullmatch(pattern, text))]
        if len(values) == 1:
            if key in fields and fields[key] != values[0]:
                raise ValueError("同帧技能或宝具读数冲突")
            fields[key] = values[0]
    return fields


def merge_training(confirmed, samples, required):
    """同一字段必须连续两次一致，跨页复读也不能覆盖已确认的值。"""
    first, second = samples
    for key in required.intersection(first, second):
        if first[key] != second[key] or confirmed.get(key, first[key]) != first[key]:
            raise ValueError("技能或宝具读数冲突，未选择")
        confirmed[key] = first[key]


def candidates(rows, threshold):
    return sorted((pos, name) for score, pos, name in rows if score >= threshold)


def choose(spec, page, read, *, allow_single=False, require_unmaxed=True, np_level=None, skills=()):
    """Prefer level, ascension, NP and active skills, never a portrait score."""
    spec = spec if spec is not None else (None, None, None)
    validate_spec(spec)
    face = spec[2]
    if np_level is not None and (type(np_level) is not int or not 1 <= np_level <= 5):
        raise ValueError("宝具等级必须为 1 至 5")
    if skills and (len(skills) != 3 or any(type(n) is not int or not 0 <= n <= 10 for n in skills)):
        raise ValueError("主动技能须给出三项 0 至 10 的等级")

    original = page()
    if len(original) < (1 if allow_single else 2) or original != page():
        raise ValueError("同名候选位置不稳定")

    # 同一从者 ID 共享羁绊。只在需要羁绊余量的任务中排除整名从者，
    # 不能靠换另一张卡绕过满绊，也不能把不同读数当作个体差异。
    shared_bond = None

    def inspect(pos, required=None):
        nonlocal shared_bond
        info = read(pos, required)
        if page() != original:
            raise ValueError("核对详情后列表位置或灵基发生变化")
        observed = (info.bond, info.bond_limit)
        if shared_bond is None:
            shared_bond = observed
            if require_unmaxed and info.bond >= info.bond_limit:
                raise NoAvailableCopy("该从者共享羁绊已满，跳过全部同名个体")
        elif observed != shared_bond:
            raise ValueError("同一从者的共享羁绊读数不一致，未选择")
        return info

    required = {str(i) for i, n in enumerate(skills, 1) if n}
    if np_level:
        required.add("np")
    # 单候选不需要按等级分档，在同一次详情中读完作业要求的练度。
    first_fields = required if len(original) == 1 and required and not require_unmaxed else None
    matches = [(pos, inspect(pos, first_fields)) for pos, name in original if face is None or face == name]
    matches = [(pos, info) for pos, info in matches if info.matches(spec)]
    if not matches:
        raise ValueError("没有符合指定等级、再临和头像的同名个体")

    def refine(rows, required):
        result = []
        for pos, old in rows:
            info = old if required <= old.required_fields() else inspect(pos, required)
            if not required <= info.required_fields():
                raise ValueError("未能确认同名个体练度")
            if replace(info, np_level=None, skills=()) != replace(old, np_level=None, skills=()):
                raise ValueError("同名个体详情发生变化，未选择")
            if ((old.np_level is not None and info.np_level != old.np_level)
                    or any(n is not None and info.skills[i] != n for i, n in enumerate(old.skills))):
                raise ValueError("同名个体练度复核不一致")
            if np_level and info.np_level < np_level:
                continue
            if any(n and info.skills[i] < n for i, n in enumerate(skills)):
                continue
            result.append((pos, info))
        return result

    # 先核验最高档，只有这一档都已确认不满足作业条件时才检查下一档。
    # 这样低等级个体的未解锁技能不会阻挡已满足条件的主力。
    for tier in sorted({(v.level, v.ascension) for _, v in matches}, reverse=True):
        group = [(p, v) for p, v in matches if (v.level, v.ascension) == tier]
        # 同级先比较宝具。只在宝具仍并列时要求全部主动技能，防止未开放
        # 的技能挡住明确的高宝低等级个体。
        group = refine(group, required | {"np"} if len(group) > 1 else required)
        if group:
            break
    else:
        raise ValueError("没有满足技能和宝具要求的同名个体")
    if len(group) > 1:
        highest = max(v.np_level for _, v in group)
        group = [(p, v) for p, v in group if v.np_level == highest]
    if len(group) > 1:
        group = refine(group, {"np", "1", "2", "3"})
        highest = max(sum(v.skills) for _, v in group)
        group = [(p, v) for p, v in group if sum(v.skills) == highest]
    if len(group) != 1 or page() != original:
        raise ValueError("最高练度并列或列表变化，无法唯一确定个体，未选择")
    point, info = group[0]
    return point, info, len(original)
