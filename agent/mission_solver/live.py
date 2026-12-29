"""CN mission log readings and single-battle routing. No controller or account access."""
from datetime import date
import re
import unicodedata

from .weekly import plan_week


def _clean(text):
    return re.sub(r"[^0-9a-z\u3400-\u9fff]", "", unicodedata.normalize("NFKC", text).lower())


def read_rows(goals, words, *, required=None, weekly_panel=False, counter_matches=None, retry_rows=None):
    """Require both the mission text and its own counter, never rely on list order."""
    labels = {g["id"]: _clean(re.split(r"[（(]", g["description"])[0]) for g in goals}
    rows, counters = [], []
    for word in words:
        if word["score"] < .80:
            continue
        x, y, w, h = word["box"]
        # 1280×720 CN list. Keep the reward column, narrator and 0/7 header
        # out of wrapped descriptions and progress counters.
        if weekly_panel and not (588 <= x < 1000 and 237 <= y < 710):
            continue
        text = unicodedata.normalize("NFKC", word["text"]).strip()
        matches = list(re.finditer(r"(?<!\d)(\d{1,4})\s*/\s*(\d{1,4})(?!\d)", text))
        if len(matches) == 1:
            match = matches[0]
            counters.append((y + h/2, tuple(map(int, match.groups()))))
            text = text[:match.start()] + text[match.end():]
        elif _clean(text) in ("已领取", "已完成", "已达成", "complete", "completed", "clear"):
            counters.append((y + h/2, None))
            continue
        if len(_clean(text)) >= 2:
            rows.append((y + h/2, x, _clean(text)))
    rows.sort()
    found = {}
    for i, (y, _, line) in enumerate(rows):
        for end, (bottom, _, _) in enumerate(rows[i:i+5], i):
            if bottom - y > 72:
                break
            joined = "".join(w[2] for w in rows[i:end+1])
            hit = [k for k, label in labels.items() if label and label in joined and label.startswith(line[:3])]
            if len(hit) != 1:
                continue
            key, = hit
            if key in found and abs(found[key][0]-y) > 30:
                raise ValueError("同一任务出现多行，停止读取")
            found[key] = (y, bottom)
            break
    readings = {}
    for cy, pair in counters:
        # On the CN panel a short label can match on the first line,
        # with the counter 80–84 px below it. Consecutive cards are ~156 px apart.
        gap = 96 if weekly_panel else 70
        nearby = sorted((max(0, top-cy, cy-bottom), key)
                        for key, (top, bottom) in found.items() if top-25 <= cy <= bottom+gap)
        if not nearby or (len(nearby) > 1 and nearby[1][0]-nearby[0][0] < 15):
            continue
        key = nearby[0][1]
        # Keep neighbours for layout disambiguation but ignore their readings.
        if required is not None and key not in required:
            continue
        total = next(g["count"] for g in goals if g["id"] == key)
        if pair and (pair[1] != total or pair[0] > total):
            raise ValueError("周常计数与任务描述不一致")
        if counter_matches and not counter_matches(key, cy, pair[0] if pair else total, total):
            continue
        left = total - pair[0] if pair else 0
        if readings.setdefault(key, left) != left:
            raise ValueError("同一任务的读数冲突")
    if weekly_panel and retry_rows is not None:
        # The narrator overlaps the leading digit below y=510. A clipped
        # fraction such as "/15" has no counter box, so use the title anchor.
        for key, (top, _) in found.items():
            if top >= 428 and key not in readings and (required is None or key in required):
                retry_rows[key] = top
    return readings


def shared_progress(goals, confirmed, required):
    """Use only confirmed counters from the same weekly condition, never list order."""
    result = dict(confirmed)
    for source in goals:
        detail = source.get("detailId")
        key = source["id"]
        if type(detail) is not int or detail <= 0 or key not in confirmed:
            continue
        current = source["count"] - confirmed[key]
        for goal in goals:
            target = goal["id"]
            if target not in required or goal.get("detailId") != detail:
                continue
            # A completed bar is a lower bound. 15/15 cannot tell us how
            # far 30 went, but a visible 2/15 also proves 2/30 on a locked card.
            if confirmed[key] == 0 and goal["count"] > current:
                continue
            left = max(0, goal["count"] - current)
            if result.setdefault(target, left) != left:
                raise ValueError("同一周常条件的累计进度冲突")
    return {key: value for key, value in result.items() if key in required}


def validate_reading(goals, remaining, previous=None):
    expected = {g["id"]: g["count"] for g in goals}
    if not isinstance(remaining, dict) or remaining.keys() != expected.keys() or not expected:
        raise ValueError("未完整确认本周全部任务进度")
    for key, value in remaining.items():
        if type(value) is not int or not 0 <= value <= expected[key]:
            raise ValueError("周常读数越界")
        if previous is not None and value > previous[key]:
            raise ValueError("周常进度回退或已经跨周")


# CN daily quests. The two orders have different enemy lineups and different templates.
_EMBERS = ("杀枪", "骑剑", "术弓", "枪杀", "剑骑", "弓术", "问号")
_TRAINING = "弓枪狂骑术杀剑"
_CLASSES = {"剑士": "saber", "弓兵": "archer", "枪兵": "lancer", "骑兵": "rider",
            "术阶": "caster", "魔术师": "caster", "暗匿者": "assassin", "狂战士": "berserker",
            "额外职阶": "extra"}


def objective(goal):
    text = goal["description"]
    if text.startswith("获得战利品") and all(x in text for x in ("睿智的种火", "睿智的猛火", "睿智的业火")):
        return "ember"
    if text.startswith("获得战利品") and all(x in text for x in ("辉石", "魔石", "秘石", "银棋", "金像")):
        return "training"
    if text.startswith("在队伍内编入至少1骑") and "次任意关卡" in text:
        return next((c for label, c in _CLASSES.items() if f"「{label}」" in text), None)
    return None


def daily(day, kind):
    d = date.fromisoformat(day).weekday()
    if kind == "ember":
        qid, name, icon = 94061601 + 5*d, "种火", _EMBERS[d]
    else:
        qid, name, icon = 94006801 + 4*((d+1) % 7), "修炼场", _TRAINING[d]
    return dict(questId=qid, name=name+"初级", phase=1, warId=1002, ap=10, daily=kind, icon=icon)


def next_battle(day, goals, remaining, stages, *, cleared=()):
    """Pick one attempt, including random drops. Never credit a predicted kill or drop."""
    validate_reading(goals, remaining)
    pending = [g for g in goals if remaining[g["id"]]]
    if not pending:
        return None
    groups = {}
    for goal in pending:
        groups.setdefault(objective(goal), []).append(goal["id"])
    party = next((kind for kind in groups if kind not in (None, "ember", "training")), None)
    for kind in ("ember", "training"):
        stage = daily(day, kind)
        if kind in groups and stage["questId"] in stages:
            return dict(stage, targets=groups[kind], party=party)
    free = [i for i, q in stages.items() if "daily" not in q]
    if free:
        route = plan_week({"date": day, "questIds": free, "remaining": remaining}, cleared=cleared)["route"]
        if route:
            row = route[0]
            return dict(stages[row["questId"]], targets=list(row["contribution"]), party=party)
        if party:
            stage = min((stages[i] for i in free), key=lambda s: (s["questId"] not in cleared, s["ap"], s["questId"]))
            return dict(stage, targets=groups[party], party=party)
    raise ValueError("剩余周常没有可验证的已开放路线，请核对关卡范围或手动处理特殊目标")
