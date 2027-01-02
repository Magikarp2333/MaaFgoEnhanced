"""Read-only CN quest-card resolver shared by the Android agent and desktop console.

Build the shipped current_quests_cn.json via python -m agent.battle_editor.current_quest --write-bundled.
Refresh the corresponding phase rewards with python tools/build_farm_bond.py <Chaldea dist>.
"""
import json
from pathlib import Path
import re
import time
import unicodedata


BUNDLED = Path(__file__).with_name("current_quests_cn.json")
CACHE_LIMIT = 1024 * 1024


def _positive(value):
    return type(value) is int and 0 < value <= 2**53 - 1


def bond_base(stage):
    """Use the replayable phase's reward, independent of AP discounts."""
    value = stage.get("bond")
    if _positive(value) and value <= 1_000_000:
        return value
    try:
        table = json.loads(BUNDLED.with_name("quest_bond_cn.json").read_bytes())
        value = table[f"{stage['questId']}:{stage['phase']}"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return value if _positive(value) and value <= 1_000_000 else None


def validate_index(doc):
    if doc["version"] != 1 or type(doc["updated"]) is not int or not isinstance(doc["quests"], list):
        raise ValueError("关卡目录格式不符")
    seen = set()
    for row in doc["quests"]:
        if (row["kind"] not in {"daily", "event", "free", "grand"}
                or not all(_positive(row[k]) for k in ("questId", "warId", "phase", "closedAt"))
                or ("eventId" in row and not _positive(row["eventId"]))
                or type(row["ap"]) is not int or not 0 <= row["ap"] < 999
                or (row["warId"] == 401 and (
                    row["kind"] != "free" or row["ap"] != 40 or row["phase"] != 1
                    or type(row.get("stormPods")) is not int or row["stormPods"] != 1))
                or type(row["openedAt"]) is not int or row["openedAt"] >= row["closedAt"]
                or not all(isinstance(row[k], str) and len(row[k]) <= 512 for k in ("name", "spot", "chapter"))
                or not row["name"].strip() or row["questId"] in seen):
            raise ValueError("关卡目录记录无效")
        seen.add(row["questId"])
    if not seen:
        raise ValueError("关卡目录为空")
    return doc


def read_index(path):
    try:
        with path.open("rb") as stream:
            raw = stream.read(CACHE_LIMIT + 1)
        if len(raw) <= CACHE_LIMIT:
            return validate_index(json.loads(raw))
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        pass
    return None


def available_quests(doc):
    now = time.time()
    return [row for row in doc["quests"] if row["openedAt"] <= now < row["closedAt"]] if doc else []


def ordeal_area(spot):
    return "阿拉伯半岛" if spot == "阿拉伯区域" else spot


def describe(row):
    fields = {k: row[k] for k in ("questId", "phase", "kind", "name", "warId", "ap", "eventId") if k in row}
    detail = " · ".join(dict.fromkeys(" ".join(s.split()) for s in (row["chapter"], row["spot"]) if s))
    if row["warId"] == 401 and row.get("stormPods") == 1:
        fields["stormPods"] = 1
        detail = "白纸化地球 · " + ordeal_area(row["spot"])
    return dict(status="matched", message="已识别当前关卡", detail=detail, **fields)


def _norm(text):
    plain = "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum() or c in "+★")
    return plain.replace("冠位研钻战", "冠位钻研战").replace("冠位研鑽戦", "冠位钻研战")


def _contexts(row):
    chapter = row["chapter"]
    names = (chapter, row["spot"], *chapter.splitlines(), *chapter.split())
    if row["warId"] == 401:
        names += (ordeal_area(row["spot"]),)
    return {_norm(s) for s in names if len(_norm(s)) >= 2}


def match_quest(lines, rows):
    if not isinstance(lines, (list, tuple)) or not lines or not isinstance(lines[0], str) or not _norm(lines[0]):
        return dict(status="unknown", message="未读到关卡标题，请打开目标关卡详情。")
    # Caller isolates one card. Its first line is always the quest title. Accept
    # wrapping across adjacent fragments but never an arbitrary substring/spot.
    words = [_norm(s) for s in lines if isinstance(s, str) and s.strip()]
    costs = {int(m[1]) for s in words if (m := re.fullmatch(r"(?:消耗)?ap(?:消耗)?([0-9]{1,3})", s))}
    if len(costs) > 1:
        return dict(status="ambiguous", message="检测到不同的 AP 消耗，请只显示一个目标关卡。")
    titles = {"".join(words[:i]) for i in range(1, min(len(words), 3) + 1)}
    hits, titles_seen = [], set()
    for row in rows:
        name = _norm(row["name"])
        names = {name}
        if row["kind"] == "daily":
            names.add(name.removeprefix("每日替换"))
        titles_seen.update(names)
        if names & titles and len(name) >= 2:
            hits.append(row)
    if not hits:
        return dict(status="unknown", message="未找到正在开放的同名周回关卡，请核对完整标题或更新关卡目录。")
    # Distinct exact title spans are not ranked by length or catalogue order.
    if len({_norm(r["name"]) for r in hits}) > 1:
        return dict(status="ambiguous", message="标题有多种读法，请打开单个关卡详情后重试。")
    contexts = set().union(*(_contexts(r) for r in hits))
    if (set(words[1:]) & titles_seen) - contexts:
        return dict(status="ambiguous", message="检测到多个副本，请打开单个关卡详情后重试。")
    evidence = set(words[1:]) & set().union(*(_contexts(r) for r in rows))
    by_title = [r for r in hits if evidence <= _contexts(r)]
    hits = [r for r in by_title if not costs or r["ap"] in costs]
    # A campaign price must never break a tie between similarly named quests.
    if not hits and len(by_title) == 1 and costs:
        row = by_title[0]
        observed = next(iter(costs))
        if (row["kind"] in ("free", "daily") and row["warId"] != 401 and 0 < observed < row["ap"]
                and abs(2 * observed - row["ap"]) <= 1):
            return {**describe(row), "catalogAP": row["ap"], "ap": observed}
    if not hits:
        return dict(status="unknown", message="关卡标题与 AP 或所在地图不符，请重新识别。")
    if len(hits) != 1 or (not evidence and not costs and len(_norm(hits[0]["name"])) < 3):
        return dict(status="ambiguous", message="关卡信息不足以唯一定位，请在显示完整名称与 AP 的详情页重试。")
    return describe(hits[0])


def match_bundled_quest(lines):
    """Only inspect the bundled public index. No network calls or account data."""
    return match_quest(lines, available_quests(read_index(BUNDLED)))
