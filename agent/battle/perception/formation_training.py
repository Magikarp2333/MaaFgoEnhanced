"""国服 720p 编队总览。只接受当前画面能完整证明的练度。"""
import re
import unicodedata


def level_proves_ascension(limits, level, stage, cap=None):
    """等级恰好在两次再临的交界处时，仅凭编队等级不能判断是否已再临。"""
    if (type(level) is not int or not 1 <= level <= 120 or type(stage) is not int or not 0 <= stage <= 4
            or (cap is not None and (type(cap) is not int or not level <= cap <= 120))):
        return False
    if isinstance(limits, dict) and limits.keys() == {"lvMax"}:
        # 只有自然满级值时，不能推测中间各阶的上限。
        maximum = limits["lvMax"]
        return (type(maximum) is int and maximum in (60, 65, 70, 80, 90)
                and ((stage == 4 and level >= maximum) or (stage == 0 and level == 1)))
    if not isinstance(limits, list):
        return False
    caps = {}
    for row in limits:
        if not isinstance(row, dict):
            return False
        idx, maximum = row.get("limitCount"), row.get("lvMax")
        if type(idx) is not int or type(maximum) is not int or maximum <= 0 or idx in caps:
            return False
        caps[idx] = maximum
    if caps.keys() != {0, 1, 2, 3, 4} or not all(caps[i] < caps[i+1] for i in range(4)):
        return False
    lower = caps[stage-1] if stage else 0
    if cap is not None:
        # 换人时列表有等级上限，圣杯提高上限仅发生在满再临之后。
        return level >= lower and (cap == caps[stage] if stage < 4 else cap >= caps[4])
    return lower < level and (stage == 4 or level < caps[stage])


def active_skills_visible(image, x):
    # 轮播到追加技能时左边的图标是蓝色；主动技能图标的上尖和左边缘为金色。
    for y, dx in ((415, 9), (420, 7)):
        b, g, r = map(int, image[y, x + dx, :3])
        if r - b < 55 or g - b < 45:
            return False
    return True


def needs_skill_row(target):
    return target.get("copy_np") is not None or any(target.get("copy_skills") or ())


def list_level(image, point, read):
    x, y = point
    if not 57 <= x <= 1201 or not 244 <= y <= 614:
        return None
    def line(left):
        return unicodedata.normalize("NFKC", read(image, (x+left, y-81, 79-left, 32)) or "")

    pattern = r"([1-9][0-9]{0,2})/([1-9][0-9]{0,2})"
    pair = line(4)
    match = re.fullmatch(pattern, pair)
    if not match or len(match[1]) < len(match[2]) == 3:
        # On six-column cards the short crop can turn 120/120 into a
        # plausible 20/120. Require a complete labelled value and a matching
        # independent digit crop. Never infer the missing digit from the plan.
        labelled = re.fullmatch("等级" + pattern, line(-45))
        if not labelled:
            return None
        full = labelled[1] + "/" + labelled[2]
        if match and not full.endswith(pair):
            return None
        if full != pair and line(-13) != full:
            return None
        match = labelled
    if not match or not int(match[1]) <= int(match[2]) <= 120:
        return None
    return int(match[1]), int(match[2])


def visible_candidate(image, hit, level, read):
    """国服六列仓库，限定完整卡位的等级/上限。分差和重复候选由调用方检查。"""
    score, (x, y), _, _ = hit
    if score < .94 or read(image, (1060, 0, 220, 76)) != "从者选择":
        return False
    pair = list_level(image, (x, y), read)
    if not pair or pair[0] != level:
        return False
    return read(image, (x-57, y+49, 114, 42)) not in ("卸除", "卸下")


def _active_skills(image, x, read, preferred):
    # 先尝试作业给出的宽度。实际技能可能更高，每多一个 10，宝具图标右移约 11px。
    lines = {}

    def line(extra):
        if extra not in lines:
            raw = read(image, (x+21, 406, 72+10*extra, 30)) or ""
            lines[extra] = unicodedata.normalize("NFKC", raw)
        return lines[extra]

    for extra in dict.fromkeys((preferred, 3, 2, 1, 0)):
        text = line(extra)
        if not re.fullmatch(r"(?:10|[1-9])(?:/(?:10|[1-9])){2}", text):
            continue
        values = tuple(map(int, text.split("/")))
        if values.count(10) != extra:
            continue
        # 窄框会把末尾的 10 截成 1，连带宝具读数左移。扩一位确认末尾再定位宝具。
        if values[-1] == 1:
            wider = line(extra+1)
            if wider == text + "0":
                return values[:2] + (10,)
            if wider != text:
                continue
        return values
    return None


def read_training(image, x, target, read, limits=None, *, observed_face=None, cap=None, require_level=False):
    """只读取有要求的字段，返回实际数值供相邻两帧比对。"""
    level, stage, face = target["copy_spec"]
    skills, np = target.get("copy_skills") or (), target.get("copy_np")
    if ((face is not None and (level is None or face != observed_face))
            or (level is not None and (type(level) is not int or not 1 <= level <= 120))
            or (skills and (len(skills) != 3 or any(type(n) is not int or not 0 <= n <= 10 for n in skills)))
            or (np is not None and (type(np) is not int or not 1 <= np <= 5))):
        return None
    actual_lv = actual_skills = actual_np = None
    if require_level or level is not None or stage is not None:
        raw = read(image, (x, 520, 52, 34)) or ""
        if not re.fullmatch(r"[1-9][0-9]{0,2}", raw):
            return None
        actual_lv = int(raw)
        if actual_lv > 120 or (level is not None and actual_lv != level):
            return None
        if stage is not None and not level_proves_ascension(limits, actual_lv, stage, cap):
            return None
    if needs_skill_row(target):
        if not active_skills_visible(image, x):
            return None
        actual_skills = _active_skills(image, x, read, skills.count(10))
        if not actual_skills or any(a < b for a, b in zip(actual_skills, skills)):
            return None
        if np is not None:
            left = x + 119 + 11 * actual_skills.count(10)
            raw = read(image, (left, 406, 22, 30)) or ""
            if not re.fullmatch(r"[1-5]", raw) or int(raw) < np:
                return None
            actual_np = int(raw)
    if actual_lv is None and actual_skills is None:
        return None
    return actual_lv, actual_skills, actual_np
