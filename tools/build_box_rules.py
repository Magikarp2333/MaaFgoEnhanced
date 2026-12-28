"""Build the compact CN version index from public Atlas Academy exports. No user data."""
import argparse
import gzip
import json
from collections import defaultdict
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://api.atlasacademy.io/export/CN/"
OUTPUT = ROOT / "agent/modules/box/box_cn.json"


def read(name, directory):
    if directory:
        return json.loads((directory / name).read_bytes())
    with urlopen(Request(BASE + name, headers={"Accept-Encoding": "gzip"}), timeout=120) as stream:
        data = stream.read()
        return json.loads(gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data)


def version(row, sid, np):
    # The same skill can be bound to several servants or slots with different gates.
    matches = [m for m in row.get("skillSvts", []) if m.get("svtId") == sid
               and m.get("num") == row["num"] and m.get("priority") == row.get("priority")]
    binding = {**row, **matches[0]} if matches else row
    cond = [dict(kind=c.get("condType"), target=c.get("condTargetId"), value=c.get("condNum"),
                 group=c.get("condGroup", 0)) for c in binding.get("releaseConditions", [])]
    result = {"id": row["id"], "slot": 0 if np else row["num"], "priority": row.get("priority", 1)}
    for key in ("condQuestId", "condQuestPhase", "condLimitCount", "condLv"):
        if binding.get(key):
            result[key] = binding[key]
    if cond:
        result["conditions"] = cond
    if (len(matches) > 1 or any((r.get("script") or {}).get("strengthStatusReleaseId") for r in (binding, row))
            or (binding.get("strengthStatus") == 99 and not cond and not result.get("condQuestId"))):
        result["unsupported"] = True
    return result


def build(directory):
    servants = {}
    owners = defaultdict(set)
    required = set()
    for svt in read("nice_servant.json", directory):
        sid = svt["id"]
        for qid in svt.get("relateQuestIds", []):
            owners[qid].add(sid)
        rows = [version(r, sid, key == "noblePhantasms") for key in ("skills", "noblePhantasms")
                for r in svt.get(key, []) if r["num"] in ((1,) if key == "noblePhantasms" else (1, 2, 3))
                and r.get("priority", 1) > 0]
        for r in rows:
            if r.get("condQuestId"):
                required.add(r["condQuestId"])
            required.update(c["target"] for c in r.get("conditions", []) if c["kind"] == "questClear")
        servants[sid] = {"name": svt["name"], "caps": {r["limitCount"]: r["lvMax"]
                           for r in svt["limits"] if r["limitCount"] in range(5)}, "versions": rows}
    quests = {}
    for war in read("nice_war.json", directory):
        for spot in war.get("spots", []):
            for q in spot.get("quests", []):
                if q["id"] in required or q["type"] == "friendship" or q["name"].startswith("强化关卡"):
                    quests[q["id"]] = {"name": q["name"], "type": q["type"], "owners": sorted(owners[q["id"]]),
                                       "final": max(q["phases"], default=0), "open": q["openedAt"]}
    if required - quests.keys():
        raise ValueError(f"Missing quest data: {required - quests.keys()}")
    equips = {row["id"]: row["lvMax"] for row in read("nice_equip.json", directory) if row.get("lvMax")}
    if len(servants) < 400 or len(quests) < 500 or len(equips) < 1000:
        raise ValueError("Incomplete CN export")
    return {"servants": servants, "quests": quests, "equips": equips}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", type=Path, help="Existing CN export directory for an offline build")
    result = build(parser.parse_args().directory)
    encode = lambda data: json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    parts = []
    for kind, items in result.items():
        print(kind, len(items))
        lines = [f'    "{key}":{encode(items[key])}' for key in sorted(items)]
        parts.append('  "' + kind + '":{\n' + ',\n'.join(lines) + '\n  }')
    OUTPUT.write_text('{\n' + ',\n'.join(parts) + '\n}\n', encoding="utf-8", newline="\n")
