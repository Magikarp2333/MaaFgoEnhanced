"""强化对象、身份确认和升级停止规则。输入来自目录和动作层的页面读数。"""
from dataclasses import dataclass
import re
import unicodedata


_CLASS_LABELS = {"saber": "剑士", "archer": "弓兵", "lancer": "枪兵", "rider": "骑兵",
                 "caster": "魔术师", "assassin": "暗杀者", "berserker": "狂战士",
                 "ruler": "裁定者", "avenger": "复仇者", "moonCancer": "月之癌",
                 "alterEgo": "他人格", "foreigner": "降临者", "pretender": "伪装者",
                 "shielder": "盾兵", "beast": "兽", "unBeast": "兽"}


@dataclass(frozen=True)
class ServantRequest:
    servant_id: str
    target_level: int
    tidy_giftbox: bool
    exp_bonus: bool
    use_current_servant: bool

    @classmethod
    def parse(cls, attach):
        return cls(str(attach.get("servant_id") or "").strip(), int(attach.get("target_level", 0)),
                   bool(attach.get("tidy_giftbox", False)), bool(attach.get("exp_bonus", False)),
                   bool(attach.get("use_current_servant", False)))

    @property
    def needs_unauthorized_reselection(self):
        # 从礼物盒返回后必须重新选人，超出了只强化当前已选从者的范围。
        return self.use_current_servant and self.tidy_giftbox

    def successful(self, result):
        return (result in ("target_reached", "dogfood_empty", "no_material")
                or not self.use_current_servant and result == "giftbox_empty")


def giftbox_options(attach):
    """强化只补领经验，不能沿用独立整理任务的贩卖设置。"""
    return dict(attach or {}, sell3=False, sell4=False, sell5=False)


@dataclass
class LevelWatch:
    """强化结果过渡时只容许连续有限次缺读，重新读到等级后复位。"""
    target: int
    max_misses: int
    misses: int = 0

    def observe(self, level):
        if level is None:
            self.misses += 1
            return "failed" if self.misses >= self.max_misses else "retry"
        self.misses = 0
        return "target_reached" if level >= self.target else "enhance"


def resolve_servant(servants, servant_id):
    if servant_id:
        for servant in servants:
            if servant["id"] == servant_id or servant_id in (servant.get("aliases") or []):
                return servant
    return None


def portrait_paths(servant, folder):
    """优先使用图鉴声明的头像，再依次补齐规范 ID 与形态别名的模板名称。"""
    for name in servant.get("images") or []:
        yield f"{folder}/{name}"
    for identity in (servant["id"], *(servant.get("aliases") or [])):
        prefix = identity[:-2] if len(identity) > 2 else identity
        for costume in range(100):
            for stage in range(5):
                base = f"{folder}/f_{prefix}{costume:02d}{stage}"
                yield f"{base}.png"
                yield f"{base}d.png"


def has_multiple_candidates(boxes):
    # 局部头像和全图的左上角不同，同一张卡中心只相差约 14 像素。
    centers = [(x + w // 2, y + h // 2) for x, y, w, h in boxes]
    return any(abs(x - centers[0][0]) > 20 or abs(y - centers[0][1]) > 20 for x, y in centers)


def selection_filters(servant):
    """返回职介名称和星级筛选方式。玛修各形态共用 ID，不能按图鉴星级筛选。"""
    label = _CLASS_LABELS.get(servant.get("class"))
    if not label:
        return None, None
    if str(servant["id"]) == "800100":
        return label, "skip"
    return label, "zero" if servant["rarity"] == 0 else "normal"


def exact_name_patterns(servant):
    """搓丸子沿用严格的中日文全名匹配。"""
    return ["^" + re.escape(name) + "$" for name in (servant.get("name"), servant.get("name_jp")) if name]


# 只允许目录中的符号缺失或变体，保留称号、前缀和组合从者双方的名字。
_NAME_DOT = r"[·・･•.． 　]?"
_NAME_SYMBOLS = {
    "·": _NAME_DOT, "・": _NAME_DOT, ".": _NAME_DOT, "　": r"[ 　]?",
    "－": r"[－—–−ー-]?", "＆": r"[＆&]?", "／": r"[／/]?", "＝": r"[＝=]?", "：": r"[：:]?",
    "〔": r"[〔【（(\[]?", "〕": r"[〕】）)\]]?", "“": r'[“"]?', "”": r'[”"]?',
}


def servant_name_pattern(name):
    def part(char):
        if "Ａ" <= char <= "Ｚ":
            return f"[{char}{unicodedata.normalize('NFKC', char)}]"
        return _NAME_SYMBOLS.get(char, re.escape(char))

    return "^" + "".join(part(char) for char in name) + "$"


def servant_name_patterns(servant, *, olga_id):
    # 仅奥尔加玛丽按各阶段共有的完整名字确认，允许 U 前缀或第三阶段姓氏残缺。
    if servant.get("id") == str(olga_id):
        return [r"^.*奥尔加玛丽.*$", r"^.*オルガマリー.*$"]
    return [servant_name_pattern(name) for name in (servant.get("name"), servant.get("name_jp")) if name]
