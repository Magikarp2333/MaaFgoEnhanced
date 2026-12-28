"""Interpret CN Box OCR, ranked portraits and quest rows without accessing images or accounts."""
from __future__ import annotations

import re
import unicodedata


def compact(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or "")).replace("／", "/")


def level(text, maximum=120):
    match = re.fullmatch(r"(?:等级|Lv\.?)?([1-9]\d{0,2})/([1-9]\d{0,2})", compact(text), re.I)
    if match and 1 <= int(match[1]) <= int(match[2]) <= maximum:
        return {"lv": int(match[1]), "cap": int(match[2])}
    return {}


def skills(text, count):
    parts = re.split(r"[/／]", compact(text).replace("一", "-").replace("—", "-"))
    if len(parts) != count or any(not re.fullmatch(r"10|[1-9]|-", p) for p in parts):
        return None
    values = [0 if p == "-" else int(p) for p in parts]
    if count == 3 and (not values[0] or (not values[1] and values[2])):
        return None
    return values


def single(values):
    seen = [v for v in values if v is not None and v != {}]
    return seen[0] if seen and all(v == seen[0] for v in seen) else None


def mystic_level(texts):
    candidates = []
    for s in texts:
        m = re.fullmatch(r"(?:[\u4e00-\u9fff]?级|Lv\.?)?(10|[1-9])(?:/10)?", compact(s), re.I)
        if m:
            candidates.append(int(m[1]))
    value = single(candidates)
    return {"lv": value} if value else {}


def np_card(texts):
    values = []
    for text in texts:
        match = re.fullmatch(r"(?:宝具)?(?:等级|Lv\.?)?([1-5])/5", compact(text), re.I)
        if match:
            values.append(int(match[1]))
    return single([*values, detail(texts).get("tdLv")])


def detail(lines):
    """Read only explicitly labelled status values, never HP/ATK totals as Fou."""
    fields = {}
    candidates = {}
    for text in lines:
        s = re.sub(r"(?<=\d),(?=\d{3}\b)", "", compact(text))
        if re.match(r"^(等级|Lv)", s, re.I):
            fields.update(level(s))
        for k, pattern in (
            ("tdLv", r"(?:宝具(?:等级|Lv\.?)|宝具.*?Lv\.?)[:：]?([1-5])(?:/5)?$"),
            ("limitCount", r"^(?:灵基)?再临(?:阶段)?[:第]?([0-4])(?:阶段)?$"),
            ("atkFou", r"(?:ATK|攻击力?|攻击芙芙)(?:强化|加成|芙芙)?[:]?[\+]?(\d{1,4})/(?:1000|2000|3000)$"),
            ("hpFou", r"(?:HP|生命值?|生命芙芙)(?:强化|加成|芙芙)?[:]?[\+]?(\d{1,4})/(?:1000|2000|3000)$"),
        ):
            match = re.search(pattern, s, re.I)
            if match and (not k.endswith("Fou") or int(match[1]) % 10 == 0):
                candidates.setdefault(k, set()).add(int(match[1]))
        # The two Fou counters appear together in attack / health order.
        pairs = re.findall(r"(?<!\d)(\d{1,4})/(1000|2000|3000)(?!\d)", s)
        if len(pairs) == 2 and "ATK" in s.upper() and "HP" in s.upper():
            order = ("atkFou", "hpFou") if s.upper().index("ATK") < s.upper().index("HP") else ("hpFou", "atkFou")
            for k, (val, cap) in zip(order, pairs):
                if int(val) <= int(cap) and int(val) % 10 == 0:
                    candidates.setdefault(k, set()).add(int(val))
        m = re.search(r"(?:牵绊|羁绊)(?:等级|Lv\.?)?(\d{1,2})/(\d{1,2})$", s)
        if m and int(m[1]) <= int(m[2]) <= 20:
            fields.update(bond_level=int(m[1]), bond_limit=int(m[2]))
    fields.update({k: next(iter(v)) for k, v in candidates.items() if len(v) == 1})
    return fields


def fou(text):
    s = re.sub(r"(?<=\d)[,.:，]+(?=\d{3})", "", compact(text))
    m = re.fullmatch(r"\+?(\d{1,4})/(1000|2000|3000)", s)
    if m and int(m[1]) <= int(m[2]) and int(m[1]) % 10 == 0:
        return int(m[1])
    return None


def shows_level(labels):
    """Only an exact match: 牵绊等级顺序 and 宝具等级顺序 have the same suffix."""
    return [compact(text) for text in labels if compact(text)] == ["等级顺序"]


def agreed_code(codes):
    """Three normalized crops must have at least two valid readings and no conflict."""
    if len(codes) != 3:
        return None
    if codes.count(None) > 1 or len(set(codes) - {None}) != 1:
        return None
    return next(code for code in codes if code)


def distinct_face(peak, variants, first, ranked):
    """The runner-up must represent a different servant, regardless of portrait variant."""
    sid = variants[first]
    second = next((peak[i] for i in ranked if variants[i] != sid), 0)
    return peak[first] >= .55 and peak[first] - second >= .07


def ocr_lines(items):
    rows = []
    for item in sorted(items, key=lambda t: t["box"][1] + t["box"][3]/2):
        x, y, _, h = item["box"]
        if item["score"] < .78:
            continue
        if not rows or y+h/2 - rows[-1][0] > 11:
            rows.append((y+h/2, []))
        rows[-1][1].append((x, item["text"]))
    return [" ".join(s for _, s in sorted(row)) for _, row in rows]


def quest_rows(report, stage, complete, identify, quest_row, group=ocr_lines):
    result = {}
    for row in report.get("rows", []):
        if row.get("clipped"):
            continue
        _, y, _, height = row["row_box"]
        items = [i for i in row.get("ocr", []) if i["box"][1] < y + height * .36]
        titles = group(items)
        if not titles:
            continue
        status = "completed" if complete(y) else row.get("status")
        owner = (lambda ids: identify(ids, y, height)) if identify else None
        match = quest_row(titles[0], status, stage, owner)
        if match:
            sid, data = match
            result[sid] = data if sid not in result else {}
    return result
