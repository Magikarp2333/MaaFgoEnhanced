"""Only route to repeatable stages that have a named CN navigator and a known AP cost."""
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path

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


def cn_day():
    return datetime.now(timezone(timedelta(hours=8))).date().isoformat()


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
            if allow is not None and row["id"] not in allow:
                continue
            if sum(q["name"] == row["name"] for q in rows) != 1:
                continue
            choices = [c["pipeline_override"] for c in cases if c["name"] == row["name"]]
            if len(choices) != 1 or not choices[0].get("关卡选择", {}).get("template"):
                continue
            if not choices[0].get("地图坐标导航", {}).get("attach", {}).get("quests"):
                continue
            result[row["id"]] = dict(questId=row["id"], name=row["name"], phase=row["phase"],
                                     warId=war, chapter=chapter, ap=row["ap"])
    for kind in ("ember", "training"):
        q = daily(day, kind)
        if (base / (GATE + ".json")).is_file() and (allow is None or q["questId"] in allow):
            result[q["questId"]] = q
    return result


def navigation(root, stage):
    """Keep the chapter and quest overrides ordered, just like MXU. Never loop a click."""
    if "daily" in stage:
        ember = stage["daily"] == "ember"
        name = "种火" if ember else "修炼场"
        subtype = stage["daily"]
        select = "迦门-选择" + name + "副本"
        overrides = [] if ember else [options(root, GATE, "chaldea_gate_quest_type", name)]
        overrides.extend([
            options(root, GATE, "chaldea_gate_quest_subtype_" + subtype, stage["icon"] + ("60" if ember else "80")),
            options(root, GATE, "chaldea_gate_quest_" + subtype + "_level", "5" if ember else "10"),
            {select: {"next": ["迦门-副本选择完毕"], "on_error": []}},
        ])
        return "迦勒底之门-开始", overrides, select
    chapter = stage["chapter"]
    return "章节导航", [
        options(root, "chapter", "chapter", chapter),
        options(root, "quests/" + chapter, chapter, stage["name"]),
        {"关卡选择": {"next": ["关卡选择-确认进入助战界面"], "on_error": []}},
    ], "关卡选择"
