"""Build the offline CN growth planner from public data, without player records.

Run python tools/build_growth_data.py to fetch the public exports, or use
--input-dir DIR with nice_servant_lore.json, basic_equip.json, constData.json and dropData.json
to rebuild offline. The output records the input hashes and data versions.
The local CN quest index limits recommendations to permanent free quests and
rotating daily training quests. Domus Aurea rates are JP sample means, not
guaranteed drops or evidence of a player's unlocks.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "agent/modules/enhancement/growth_cn.json"
CATALOG = ROOT / "agent/battle_editor/data/catalog.json"
QUESTS = ROOT / "agent/modules/farm/current_quests_cn.json"

DATA_REV = "156e8e88609c7536faf4cf476ba613257e3e1206"
BASE = f"https://raw.githubusercontent.com/chaldea-center/chaldea-data/{DATA_REV}/dist/"
URLS = {
    "nice_servant_lore.json": "https://api.atlasacademy.io/export/CN/nice_servant_lore.json",
    "basic_equip.json": "https://api.atlasacademy.io/export/CN/basic_equip.json",
    "constData.json": BASE + "constData.json",
    "dropData.json": BASE + "dropData.json",
}
PINNED = {
    "constData.json": "029021cf72520f9ce2a852bf792fa1b92458a0e7152877ddd96b5fa244c36d0a",
    "dropData.json": "fa315dd6d2e8a365802c46ec1b91e5516f0d881b074115fb2a2929d6ddcd3e3d",
}
# Chaldea v2.6.3: lib/models/gamedata/{const_data,item}.dart and
# lib/app/tools/item_center.dart. These are planning caps, not unlock checks.
RULES = "https://github.com/chaldea-center/chaldea/tree/d6bb511e59ece9e8140358c4f5615099138f142b"
# CN may include the materials before the public costume profile appears.
COSTUME_SOURCE = "https://fgo.wiki/w/灵衣一览"
PRELOADED = {"4000130": "简易灵衣：地球总统（预载）"}
BOND_QP = [10_000_000, 12_000_000, 14_000_000, 16_000_000, 18_000_000, 50_000_000]
FOU = {"fouHp3": 9570300, "fouAtk3": 9670300, "fouHp": 9570400, "fouAtk": 9670400,
       "fouHp5": 9570600, "fouAtk5": 9670600}
SPECIAL = {"1": "QP", "7999": "圣杯", "1000": "迦勒底梦火", "1001": "迦勒底大梦火",
           "9570300": "HP 芙芙（★3）", "9670300": "ATK 芙芙（★3）",
           "9570400": "HP 芙芙（★4）", "9670400": "ATK 芙芙（★4）",
           "9570600": "HP 芙芙（★5）", "9670600": "ATK 芙芙（★5）"}


def read_export(name, directory, sources):
    url = URLS[name]
    if directory:
        data = (directory / name).read_bytes()
    else:
        req = Request(url, headers={"Accept-Encoding": "gzip", "User-Agent": "MaaFgoEnhanced/data"})
        with urlopen(req, timeout=120) as response:
            if response.headers.get("Content-Encoding") == "gzip":
                data = gzip.GzipFile(fileobj=response).read()
            else:
                data = response.read()
    digest = hashlib.sha256(data).hexdigest()
    if name in PINNED and digest != PINNED[name]:
        raise ValueError(f"{name} does not match chaldea-data {DATA_REV}")
    sources[name] = {"url": url, "sha256": digest}
    return json.loads(data)


def material_cost(row, items):
    result = {"1": row["qp"]} if row["qp"] else {}
    for entry in row["items"]:
        material = entry["item"]
        key = str(material["id"])
        if items.setdefault(key, material["name"]) != material["name"]:
            raise ValueError(f"Conflicting material names for {key}")
        result[key] = result.get(key, 0) + entry["amount"]
    if any(type(n) is not int or n <= 0 for n in result.values()):
        raise ValueError(f"Invalid cost {result}")
    return result


def steps(rows, levels, items):
    if set(rows) != {str(level) for level in levels}:
        raise ValueError(f"Expected costs for {levels}, found {list(rows)}")
    return [material_cost(rows[str(level)], items) for level in levels]


def grail_costs(svt, costs, coin):
    levels, result = [svt["lvMax"]], []
    for count in range(1, len(costs) + 1):
        row = costs[str(count)]
        level = svt["lvMax"] + row["addLvMax"]
        cost = {"7999": 1, "1": row["qp"]}
        if svt["collectionNo"] == 1 and count <= 2:  # Mash 80→90 is story progression.
            cost = {}
        if level > 100:
            if level - levels[-1] != 2:
                raise ValueError(f"Unexpected grail step above Lv. 100: {level}")
            cost[str(coin)] = 30
        levels.append(level)
        result.append(cost)
    if levels[-1] != 120:
        raise ValueError(f"Unexpected grail cap: {levels[-1]}")
    return result, levels


def servant_record(svt, grail, items):
    no, name = svt["collectionNo"], svt["name"]
    coin = svt["coin"]["item"]["id"]
    if str(coin) in items:
        raise ValueError(f"Duplicate coin {coin}")
    items[str(coin)] = f"{name}（No.{no}）从者币"
    unlock = svt["appendPassive"]
    if len(unlock) != 5:
        raise ValueError(f"Expected five append skills for {svt['id']}")
    for skill in unlock:
        cost = [(v["item"]["id"], v["amount"]) for v in skill["unlockMaterials"]]
        if cost != [(coin, 120)]:
            raise ValueError(f"Unexpected append skill unlock for {svt['id']}")
    grails, levels = grail_costs(svt, grail[str(svt["rarity"])], coin)
    profile = svt["profile"]["costume"]
    costumes = {}
    for key, row in svt["costumeMaterials"].items():
        title = profile.get(key, {}).get("name") or PRELOADED.get(key, f"灵衣 {key}（预载）")
        costumes[key] = {"name": title, "cost": material_cost(row, items)}
    return {
        "no": no, "name": name, "rarity": svt["rarity"], "className": svt["className"],
        "coin": coin, "lvMax": svt["lvMax"],
        "ascension": steps(svt["ascensionMaterials"], range(0 if no == 1 else 4), items),
        "skill": steps(svt["skillMaterials"], range(1, 10), items),
        "append": [{str(coin): 120}] + steps(svt["appendSkillMaterials"], range(1, 10), items),
        "grail": grails, "grailLevels": levels,
        "bond": [{"1000" if level < 15 else "1001": 1, "1": qp} for level, qp in enumerate(BOND_QP, 10)],
        "costumes": costumes,
    }


def drop_table(domus, index, items):
    quests = {q["questId"]: q for q in index["quests"]
              if q["kind"] in ("free", "daily") and q["closedAt"] >= 2145888000
              and q["openedAt"] <= index["updated"] < q["closedAt"]}
    result = {}
    for item_idx, row in domus["sparseMatrix"].items():
        item = str(domus["itemIds"][int(item_idx)])
        if item not in items:
            continue
        entries = []
        for quest_idx, percent in row.items():
            idx = int(quest_idx)
            quest = quests.get(domus["questIds"][idx])
            if quest is None or quest["ap"] != domus["apCosts"][idx]:
                continue
            runs = domus["runs"][idx]
            if percent <= 0 or runs <= 0 or quest["ap"] <= 0:
                continue
            entry = {k: quest[k] for k in ("questId", "phase", "name", "spot", "chapter", "kind", "ap")}
            # Domus sparse cells are expected counts per 100 runs and can exceed 100.
            entry.update(rate=round(percent / 100, 9), runs=runs)
            entries.append(entry)
        if entries:
            entries.sort(key=lambda e: (e["ap"] / e["rate"], -e["runs"], e["questId"]))
            result[item] = entries
    return result


def build(directory=None):
    sources = {"rules": RULES, "costumeFallback": COSTUME_SOURCE,
               "dropRegion": "JP", "dropSource": "Domus Aurea"}
    catalog = json.loads(CATALOG.read_bytes())
    quests = json.loads(QUESTS.read_bytes())
    sources.update(catalog=catalog["version"], questsUpdated=quests["updated"])
    grail = read_export("constData.json", directory, sources)["svtGrailCost"]
    domus = read_export("dropData.json", directory, sources)
    items, servants = SPECIAL.copy(), {}
    for svt in read_export("nice_servant_lore.json", directory, sources):
        if svt["collectionNo"] > 0 and svt["type"] in ("normal", "heroine"):
            servants[str(svt["id"])] = servant_record(svt, grail, items)
    # The editor also knows CEs from other regions. Prefer the current CN label
    # when an ID exists in both sources, and keep the original otherwise.
    cn_names = {e["id"]: e["name"] for e in read_export("basic_equip.json", directory, sources)}
    equips, equip_names = {}, {}
    for entry in catalog["equips"]:
        if entry["collectionNo"] > 0:
            no = str(entry["collectionNo"])
            if no in equips:
                raise ValueError(f"Duplicate craft essence collection number {no}")
            equips[no] = entry["id"]
            equip_names[no] = cn_names.get(entry["id"]) or entry.get("name") or entry["nameJp"]
    mystics = {str(e["id"]): e.get("name") or e["nameJp"] for e in catalog["mysticCodes"]}
    drops = drop_table(domus["domusAurea"], quests, items)
    if len(servants) < 400 or len(equips) < 2000 or len(cn_names) < 2000 or len(drops) < 80:
        raise ValueError("Incomplete growth data, check public exports and local indexes")
    if len({s["no"] for s in servants.values()}) != len(servants):
        raise ValueError("Ambiguous servant collection numbers")
    return {"version": 1, "sources": sources, "domusVer": domus["domusVer"],
            "items": items, "fou": FOU, "servants": servants, "equips": equips,
            "equipNames": equip_names, "mysticNames": mystics, "drops": drops}


def encode(result):
    """One row per game ID, to keep changes reviewable across export updates."""
    def compact(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

    blocks = []
    for key, value in result.items():
        if key in ("items", "servants", "equips", "equipNames", "mysticNames", "drops"):
            rows = [f'    "{k}":{compact(value[k])}' for k in sorted(value, key=int)]
            body = "{\n" + ",\n".join(rows) + "\n  }"
        else:
            body = compact(value)
        blocks.append(f'  "{key}":{body}')
    return ("{\n" + ",\n".join(blocks) + "\n}\n").encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", "--directory", type=Path, help="Read the public JSON exports locally")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    result = build(args.input_dir)
    args.output.write_bytes(encode(result))
    print(args.output, {key: len(result[key]) for key in ("servants", "items", "equips", "drops")})


if __name__ == "__main__":
    main()
