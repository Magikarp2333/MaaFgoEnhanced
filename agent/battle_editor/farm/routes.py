"""Only route to repeatable stages that have a named CN navigator and a known AP cost."""
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import re
import unicodedata

from ..common_teams import common_team_catalog
from ..local_runner import options, resources

if __package__.endswith(".battle_editor.farm"):
    from ...mission_solver.data_loader import _load_json
    from ...mission_solver.live import daily
else:
    from mission_solver.data_loader import _load_json
    from mission_solver.live import daily


CHAPTERS = {
    100: "冬木", 101: "奥尔良", 102: "七丘之城", 103: "俄刻阿诺斯", 104: "伦敦",
    105: "合众为一", 106: "卡美洛", 107: "巴比伦尼亚", 201: "新宿", 202: "雅戈泰",
    203: "下总国", 204: "塞勒姆", 301: "阿纳斯塔西娅", 302: "诸神黄昏", 303: "SIN",
    304: "由伽·刹多罗", 305: "亚特兰蒂斯", 306: "奥林波斯", 307: "平安京",
    308: "阿瓦隆·勒·菲", 310: "Traum", 311: "纳维·米克特兰",
    402: "平面之月", 403: "伊底", 404: "原型肇始", 405: "梅塔特洛尼俄斯",
}
GATE = "迦勒底之门-副本类型"
CN_ZONE = timezone(timedelta(hours=8))
GRAND_WARS = {
    "saber": (8396, "剑士", "剑"), "archer": (8406, "弓兵", "弓"),
    "lancer": (8399, "枪兵", "枪"), "rider": (8404, "骑兵", "骑"),
    "caster": (8407, "魔术师", "术"), "assassin": (8405, "暗匿者", "杀"),
    "berserker": (8398, "狂战士", "狂"), "ex1": (8402, "额外职阶Ⅰ", "EX1"),
    "ex2": (8403, "额外职阶Ⅱ", "EX2"),
}


def cn_day():
    return datetime.now(CN_ZONE).date().isoformat()


def _grand_identity(qid, phase):
    rows = [r for r in common_team_catalog()["quests"]
            if qid in r["questIds"] and r["phase"] == phase and r["classId"] in GRAND_WARS
            and r["label"].startswith("冠位研钻战 ")]
    if type(qid) is not int or type(phase) is not int or len(rows) != 1:
        raise ValueError("仅支持已收录的七骑和 EXⅠ、EXⅡ 冠位钻研战")
    row = rows[0]
    group = row["classId"]
    war, title, _ = GRAND_WARS[group]
    name = f"冠位钻研战〔{title}〕 " + row["label"].split()[-1]
    return dict(questId=qid, phase=phase, warId=war, name=name,
                grandClass=group, difficulty=row["difficulty"])


def grand_stage(quest, day):
    """Validate exact CN quest metadata. Repeat editions can have a different entry fee."""
    stage = _grand_identity(quest.get("id"), quest.get("phase"))
    detail = quest.get("extraDetail")
    if (quest.get("warId") != stage["warId"] or quest.get("name") != stage["name"]
            or quest.get("recommendLv") != stage["difficulty"] or quest.get("type") != "event"
            or quest.get("afterClear") != "repeatLast" or quest.get("isNpcOnly")
            or not isinstance(detail, dict) or detail.get("isUseGrandBoard") != 1):
        raise ValueError("冠位钻研战的章节、名称、难度或编队条件与国服目录不一致")
    now = datetime.now(CN_ZONE)
    opened, closed = quest.get("openedAt"), quest.get("closedAt")
    if (day != now.date().isoformat() or type(opened) is not int or type(closed) is not int
            or not opened <= now.timestamp() < closed):
        raise ValueError("该编号的国服冠位关卡当前未开放，请核对开放时间及常驻版关卡编号")
    items = quest.get("consumeItem")
    if quest.get("consumeType") == "ap" and items == []:
        pods = 0
    elif (quest.get("consumeType") == "apAndItem" and isinstance(items, list) and len(items) == 1
          and isinstance(items[0], dict) and isinstance(items[0].get("item"), dict)
          and items[0]["item"].get("id") == 49 and items[0]["item"].get("type") == "stormpod"
          and type(items[0].get("amount")) is int and items[0]["amount"] == 1):
        pods = 1
    else:
        raise ValueError("冠位关卡有无法核实的消耗道具")
    if type(quest.get("consume")) is not int or quest["consume"] != 40:
        raise ValueError("冠位关卡 AP 消耗与已知的钻研战不匹配")
    return dict(stage, ap=quest["consume"], stormPods=pods)


def grand_target(stage):
    """Rebuild the UI selection from a local catalogue entry, never from arbitrary OCR patterns."""
    target = _grand_identity(stage.get("questId"), stage.get("phase"))
    pods = stage.get("stormPods")
    if (type(pods) is not int or pods not in (0, 1) or type(stage.get("ap")) is not int
            or stage["ap"] != 40 or any(stage.get(k) != v for k, v in target.items())):
        raise ValueError("冠位副本参数不符合已核对的关卡")
    return dict(target, ap=40, stormPods=pods)


def _grand_text(text):
    # OCR alternates between ASCII, full-width and Unicode Roman numerals.
    # Greek iota is also a common transcription of the single vertical stroke.
    # Reject mixed readings like "ⅥI" before NFKC could turn them into "VII".
    if re.search(r"[Ⅰ-Ⅶ]\s*[IVΙ]|[IVΙ]\s*[Ⅰ-Ⅶ]", text):
        return "?"
    clean = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
    return re.sub(r"[][()【】〔〕]", "", clean).upper().replace("Ι", "I")


def _grand_lines(words, read_title):
    """Merge adjacent OCR fragments on one baseline. Never join two card rows."""
    regions = []
    for item in sorted(words, key=lambda w: w["box"][0]):
        x, y, w, h = item["box"]
        cy = y + h // 2
        for row in regions:
            if abs(cy - row[1]) <= 9 and -3 <= x - row[2] <= 34:
                row[2] = x + w
                part = _grand_text(item["text"])
                # A detached stroke may be labelled "1". Never accept a
                # numeric rank unless the independent whole-line read yields Ⅰ.
                if (read_title and part == "1" and row[3].startswith("冠位钻研战")
                        and not row[3].endswith(("I", "V")) and w <= h):
                    part = "I"
                row[3] += part
                row[4] = min(row[4], item["score"])
                break
        else:
            regions.append([x, cy, x + w, _grand_text(item["text"]), item["score"], h, item["score"]])
    for x, cy, right, text, score, height, first_score in regions:
        if read_title and text.startswith("冠位钻研战"):
            # A detached Ⅰ often has a much lower score than the rest of
            # the title. Read the complete line a second time without text
            # detection, requiring identical class, element and rank.
            roi = (x - 3, cy - height // 2 - 2, right - x + 6, height + 4)
            checked = read_title(roi)
            if (len(checked) != 1 or _grand_text(checked[0]["text"]) != text
                    or checked[0]["score"] < .90 or score < .40):
                continue
            score = min(first_score, checked[0]["score"])
        yield x, cy, right, text, score


def grand_card(words, stage, read_title=None):
    """None is an unrecognized page. A negative pair is a known page to scroll."""
    wanted = _grand_text(stage["name"])
    prefix = wanted.removesuffix(_grand_text(stage["name"].split()[-1]))
    element = {"ex1": "[火地]", "ex2": "[风水]"}.get(stage["grandClass"], "")
    rows = list(_grand_lines(words, read_title))
    seen = False
    match = hit = None
    for x, y, right, title, score in rows:
        if score < .80 or not (675 <= x <= 1000 and 95 <= y <= 655):
            continue
        if not re.fullmatch(re.escape(prefix) + element + r"(?:I{1,3}|IV|VI{0,2})", title):
            continue
        seen = True
        if title != wanted:
            continue
        if match is not None:
            raise ValueError("出现多个同名同难度冠位关卡，无法唯一确认目标")
        match = ((x + right) // 2, y)
        costs = [value for left, cy, _, label, certainty in rows
                 if x - 70 <= left <= x + 110 and 34 <= cy - y <= 107 and certainty >= .78
                 for value in re.findall(r"(?<![A-Z])AP([0-9]+)", label)]
        if costs == [str(stage["ap"])]:
            hit = match
    return hit or ((-1, -1) if seen else None)


def grand_dialog(words, stage, read_title=None):
    """An exact second title check catches mis-taps and different EX elements."""
    lines = list(_grand_lines(words, read_title))
    titles = [text for x, y, right, text, score in lines
              if text.startswith("冠位钻研战") and score >= .80 and 330 <= (x + right) // 2 <= 950]
    costs = [value for _, _, _, text, score in lines if score >= .78
             for value in re.findall(r"(?<![A-Z])AP([0-9]+)", text)]
    for _, _, _, text, score in lines:
        if score >= .78 and "风暴罐" in text:
            counts = re.findall(r"风暴罐[×X*]([0-9]+)", text)
            if not stage["stormPods"] or any(n != str(stage["stormPods"]) for n in counts):
                return False
    return titles == [_grand_text(stage["name"])] and all(value == str(stage["ap"]) for value in costs)


def available(root, day, allow=None, max_war=0):
    stamp = datetime.fromisoformat(day + "T00:00:00+08:00").timestamp()
    base = resources(Path(root)) / "options"
    index = _load_json("free_index_CN.json")
    result = {}
    for war, chapter in CHAPTERS.items():
        if max_war and war > max_war:
            continue
        rows = [q for q in index if q["warId"] == war and q["openedAt"] <= stamp <= q["closedAt"]]
        path = base / "quests" / (chapter + ".json")
        if not path.is_file():
            continue
        cases = json.loads(path.read_text("utf-8-sig"))["option"][chapter]["cases"]
        for row in rows:
            if type(row["ap"]) is not int or row["ap"] <= 0 or (allow is not None and row["id"] not in allow):
                continue
            if sum(q["name"] == row["name"] for q in rows) != 1:
                continue
            # Bordeaux has a comma in the CN index but not in the shipped MXU option.
            # Never normalize arbitrary quest titles or accept an ambiguous match.
            titles = {row["name"]}
            if war == 101 and row["id"] == 93000110 and row["name"] == "美酒，干杯":
                titles.add("美酒干杯")
                if any(q["id"] != row["id"] and q["name"] in titles for q in rows):
                    continue
            matches = [c for c in cases if c["name"] in titles]
            if len(matches) != 1:
                continue
            option = matches[0]
            nodes = option["pipeline_override"]
            target = nodes.get("地图坐标导航", {}).get("attach", {}).get("quests")
            title = nodes.get("关卡选择", {}).get("template")
            if not target or not title:
                continue
            if option["name"] != row["name"] and (
                    target != "波尔多" or title != "map/Orleans/美酒干杯.png"):
                continue
            result[row["id"]] = dict(questId=row["id"], name=row["name"], phase=row["phase"],
                                     warId=war, chapter=chapter, ap=row["ap"])
            if option["name"] != row["name"]:
                result[row["id"]]["optionName"] = option["name"]
    for kind in ("ember", "training"):
        q = daily(day, kind)
        if (base / (GATE + ".json")).is_file() and (allow is None or q["questId"] in allow):
            result[q["questId"]] = q
    return result


def daily_stages(root, day):
    """Pair today's class icon with the exact shipped difficulty selector."""
    if not (resources(Path(root)) / "options" / (GATE + ".json")).is_file():
        return {}
    result = {}
    for kind, levels in (("ember", (5, 10, 25, 40, 60)), ("training", (10, 25, 40, 60, 80))):
        first = daily(day, kind)
        for offset, (level, name, ap) in enumerate(zip(levels, ("初级", "中级", "上级", "超级", "极级"),
                                                       (10, 20, 30, 40, 40), strict=True)):
            # The seven extreme training quests use a different, Monday-first ID range.
            qid = (94066101 + datetime.fromisoformat(day).weekday()
                   if kind == "training" and offset == 4 else first["questId"] + offset)
            result[qid] = dict(first, questId=qid, name=first["name"][:-2] + name,
                               ap=ap, level=str(level))
    result[94061640] = dict(questId=94061640, name="打开宝物库之门 极级", phase=1,
                            warId=1002, ap=40, daily="qp", icon="QP", level="60")
    return result


def auto_catalog(root):
    """Local navigation choices only. Rebuild and verify the selected route on preview."""
    if __package__.endswith(".battle_editor.farm"):
        from ...modules.farm import quest_match
    else:
        from modules.farm import quest_match
    day = cn_day()
    rows = []
    for stage in daily_stages(root, day).values():
        rows.append(dict(stage, detail="迦勒底之门 · " + stage["icon"], kind="daily"))
    index = quest_match.available_quests(quest_match.read_index(quest_match.BUNDLED))
    spots = {r["questId"]: r["spot"] for r in index}
    for stage in available(root, day).values():
        if "daily" not in stage:
            detail = " · ".join(filter(None, (stage["chapter"], spots.get(stage["questId"]))))
            rows.append(dict(stage, detail=detail, kind="free"))
    for row in index:
        if row["kind"] != "grand":
            continue
        try:
            stage = _grand_identity(row["questId"], row["phase"])
        except ValueError:
            continue
        if row["ap"] == 40 and row["warId"] == stage["warId"] and row["name"] == stage["name"]:
            rows.append(dict(stage, ap=40, detail="冠位戴冠战 · 推荐 Lv." + str(stage["difficulty"]), kind="grand"))
    return {"day": day, "stages": rows}


def navigation(root, stage):
    """Keep the chapter and quest overrides ordered, just like MXU. Never loop a click."""
    if "grandClass" in stage:
        target = grand_target(stage)
        _, _, case = GRAND_WARS[target["grandClass"]]
        choice = options(root, "选择冠位职介", "选择冠位职介", case)
        marker = choice["冠位戴冠战-职介"]
        if marker.get("template") != [f"grand/grand_{target['grandClass']}.png"]:
            raise ValueError("冠位导航职阶模板与目标不一致")
        # Reuse the existing terminal and class selector only. Replace its
        # fixed-position swipe/click loop with the screen-checked custom action.
        return "冠位戴冠战-开始", [{
            "冠位戴冠战-开始": {"next": ["冠位戴冠战列表", "[JumpBack]右侧下滑-冠位戴冠战列表"], "on_error": []},
            "冠位戴冠战列表": {"max_hit": 1, "on_error": []},
            "冠位戴冠战-职介开始": {"on_error": []},
            "冠位戴冠战-没有下滑按钮上划": {"on_error": []},
            "冠位戴冠战-查找职介": {"max_hit": 10},
            "冠位戴冠战-查找职介上滑": {"max_hit": 10},
            "冠位戴冠战-职介": {**marker, "max_hit": 1, "on_error": []},
            "冠位戴冠战-进入副本": {"max_hit": 1, "next": ["戴冠战-先下滑到最下面"], "on_error": []},
            "戴冠战-先下滑到最下面": {"action": {"type": "DoNothing"}, "repeat": 1,
                                "pre_delay": 0, "post_delay": 0, "next": [], "on_error": []},
        }], target
    if stage.get("daily") == "qp":
        select = "迦门-QP本识别等级"
        return "迦勒底之门-开始", [
            options(root, GATE, "chaldea_gate_quest_subtype_qp", "LV60"),
            {select: {"max_hit": 1, "next": ["迦门-副本选择完毕"], "on_error": []}},
        ], select
    if "daily" in stage:
        ember = stage["daily"] == "ember"
        name = "种火" if ember else "修炼场"
        subtype = stage["daily"]
        select = "迦门-选择" + name + "副本"
        overrides = [] if ember else [options(root, GATE, "chaldea_gate_quest_type", name)]
        overrides.extend([
            options(root, GATE, "chaldea_gate_quest_subtype_" + subtype, stage["icon"] + ("60" if ember else "80")),
            options(root, GATE, "chaldea_gate_quest_" + subtype + "_level", stage.get("level", "5" if ember else "10")),
            {select: {"next": ["迦门-副本选择完毕"], "on_error": []}},
        ])
        return "迦勒底之门-开始", overrides, select
    chapter = stage["chapter"]
    return "章节导航", [
        options(root, "chapter", "chapter", chapter),
        options(root, "quests/" + chapter, chapter, stage.get("optionName", stage["name"])),
        {"关卡选择": {"next": ["关卡选择-确认进入助战界面"], "on_error": []}},
    ], "关卡选择"
