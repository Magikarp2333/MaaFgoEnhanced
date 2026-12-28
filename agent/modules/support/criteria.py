"""将自定义选项、Chaldea 的结构化条件转换为同一套助战要求。"""
from dataclasses import dataclass
import re
import unicodedata

if __package__ and __package__.endswith(".modules.support"):
    from ...battle.data.support_forms import OLGA_ID
else:
    from battle.data.support_forms import OLGA_ID


EMPTY_CE = ("0_空.png", "空.png")


def support_tab(attach, class_name, class_all):
    """不指定从者时保留当前页签。ALL 是单独的职阶，MIX 才是跨栏查找。"""
    if class_name == "any":
        return None
    if attach.get("search_all_support_slots") is True:
        return "MIX"
    if class_name:
        return "ALL" if "all" in class_all else class_name
    return None


def custom_ce_candidates(attach, key):
    """多选使用独立 attach 键，避免多个 case 的列表覆盖；兼容旧单选。"""
    if attach.get(f"{key}-多选") is True:
        prefix = f"{key}-扩展候选:" if attach.get(f"{key}-扩展包") is True else f"{key}-候选:"
        return [name[len(prefix):] for name, selected in attach.items()
                if name.startswith(prefix) and selected is True] or [EMPTY_CE[0]]
    value = attach[key]
    # 也接受直接传入的文件名列表，便于复用 action 的外部调用。
    values = value if isinstance(value, list) else [value]
    if not all(isinstance(name, str) for name in values):
        raise ValueError(f"礼装候选必须是文件名或文件名列表: {key}")
    return list(dict.fromkeys(name.strip() for name in values if name.strip())) or [EMPTY_CE[0]]


def normalized_support_name(text):
    # 日服的全角连字符常读成片假名长音，末尾长音也可能被读成横杠。
    value = unicodedata.normalize("NFKC", text or "").upper().replace("奧", "奥")
    # 国服全角 U 和横杠间的空白有时解码为 ?。仍须完整匹配 U 或姓氏。
    value = re.sub(r"[\s·・.\-‐‑–—−ー一]", "", value)
    return re.sub(r"^U\?{1,2}(?=奥)", "U", value)


def parse_fen_text(text):
    """从 OCR 原文解析 (当前值, 上限|None)。

    ROI 左侧可能混入技能数字残尾(如 "10+58/+16"), 用末尾锚定只取最后一组;
    斜杠偶被识别成 7 时按 "58/7+16" -> (58, 16) 兜底。
    """
    if not text:
        return None
    t = str(text).strip()
    m = None
    if "/" in t:
        # OCR 偶尔会在完整的双项分值末尾多读一个横杠（如 "+62/+16-"）。
        if re.fullmatch(r"\+?\d{1,4}/\s*\+?\d{1,4}-", t):
            t = t[:-1]
        m = re.search(r"\+?(\d{1,4})(?:/\s*\+?(\d{1,4}))?\s*$", t)
    else:
        # 斜杠整段丢失/被读成 7 时: "58716" 或 "58 7+16" -> (58, 16)
        m = re.search(r"^\+?(\d{1,3})\s*7\s*\+?(\d{1,3})\s*$", t)
        if m is None:
            m = re.search(r"\+?(\d{1,4})\s*$", t)
    if m is None:
        return None
    cur = int(m.group(1))
    cap = int(m.group(2)) if m.re.groups > 1 and m.group(2) else None
    return cur, cap


def parse_fen_level(text, name):
    """把玩家输入的一级数值(星图等级/冠位星图等级)解析为 int;
    空串返回 None(不筛选), 非数字抛 ValueError。"""
    t = str(text if text is not None else "").strip()
    if not t:
        return None
    if not t.isdecimal() or len(t) > 4:
        raise ValueError(
            f"“{name}”填写的“{t}”无法用于助战筛选。"
            f"请在“自定义助战”中将“{name}”改为最多四位数字，或留空后重试。"
        )
    return int(t)


def matches_fen(got, need_cur, need_cap):
    if got is None:
        return False
    cur, cap = got
    return ((need_cur is None or cur >= need_cur)
            and (need_cap is None or cap is not None and cap >= need_cap))


@dataclass(frozen=True)
class EquipSlot:
    """一个可见礼装格内任一候选满足即可。slot 从 1 开始，冠位追加礼装为第 2 格。"""
    slot: int
    choices: list[tuple[str, str]]


@dataclass(frozen=True)
class SupportCriteria:
    support_type: str
    class_name: str
    class_all: str
    servant_id: str
    support_form: str
    ce_bond: str
    equips: list[EquipSlot]
    ce_ids: dict[str, int]
    swap_ce: bool
    active: list[int]
    passive: list[int]
    np_level: int
    level: int
    star_map_level: int | None
    grand_star_map_level: int | None

    @property
    def skip_servant(self):
        return self.class_name == "any"

    @property
    def fen_expect(self):
        if self.star_map_level is None and self.grand_star_map_level is None:
            return None
        return self.star_map_level, self.grand_star_map_level

    @classmethod
    def custom(cls, attach, support_type="normal"):
        grand = support_type == "grand"
        star = parse_fen_level(attach.get("star_map_level"), "星图等级")
        # 旧配置从冠位切回普通助战时，忽略未生效的旧输入。
        grand_star = parse_fen_level(attach.get("grand_star_map_level"), "冠位星图等级") if grand else None
        class_name = str(attach["class_name"]).strip()
        class_all = str(attach["class_all"]).strip()
        skip = class_name == "any"
        sid = "" if skip else str(attach["servant"]).strip()
        form = attach.get("olga_form", "") if sid == str(OLGA_ID) else ""
        common_status = str(attach["礼装状态"]).strip()
        bond = str(attach["ce_bond"]).strip() if grand else "any"
        slots = ("冠位助战-1号礼装", "冠位助战-2号礼装") if grand else ("普通助战-礼装",)
        equips = []
        for i, slot in enumerate(slots, 1):
            status = str(attach.get(f"{slot}-状态", common_status)).strip()
            names = custom_ce_candidates(attach, f"{slot}-{status}")
            equips.append(EquipSlot(i, [(name, status) for name in names]))
        return cls(
            support_type=support_type, class_name=class_name, class_all=class_all,
            servant_id=sid, support_form=form, ce_bond=bond, equips=equips, ce_ids={}, swap_ce=False,
            active=[0] * 3 if skip else [int(attach[f"skill_active_{i}"]) for i in range(1, 4)],
            passive=[0] * 5 if skip else [int(attach[f"skill_passive_{i}"]) for i in range(1, 6)],
            np_level=0 if skip else int(attach["np_level"]), level=0 if skip else int(attach["level"]),
            star_map_level=star, grand_star_map_level=grand_star,
        )

    @classmethod
    def from_chaldea(cls, criteria):
        """接收已校验的 build_support_criteria 结果，兼容旧版单候选 ce_specs。"""
        groups = criteria.get("ce_groups")
        if groups is None:
            groups = [{"slot": spec["slot"], "candidates": [spec]} for spec in criteria["ce_specs"]]
        identities = {}
        for group in groups:
            for spec in group["candidates"]:
                identities.setdefault(spec["name"], set()).add(spec.get("id"))

        equips, ids = [], {}
        for group in groups:
            choices = []
            for spec in group["candidates"]:
                name = spec["name"]
                # 不同 ID 同名时按 ID 查找模板，避免两个目标指向同一张卡。
                if spec.get("id"):
                    if len(identities[name]) > 1:
                        name = f"support-ce:{spec['id']}"
                    ids[name] = spec["id"]
                choices.append((name, spec["status"]))
            equips.append(EquipSlot(group["slot"], choices))
        return cls(
            support_type=criteria["support_type"], class_name=criteria["class_name"],
            class_all=criteria.get("class_all", "def"), servant_id=criteria["servant_id"],
            support_form=criteria.get("support_form", ""), ce_bond=criteria["ce_bond"],
            equips=equips, ce_ids=ids, swap_ce=criteria.get("swap_ce", False),
            active=criteria["active"], passive=criteria["passive"], np_level=criteria["np_level"],
            level=criteria["level"], star_map_level=criteria.get("star_map_level"),
            grand_star_map_level=criteria.get("grand_star_map_level"),
        )
