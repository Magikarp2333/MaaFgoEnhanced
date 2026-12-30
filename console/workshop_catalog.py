"""Small offline projection of the editor catalog for one local instance."""
import json
from pathlib import Path
import sys


def select(item, fields):
    return {k: item[k] for k in fields.split() if item.get(k) is not None}


def projections(bond):
    from battle_editor.ai_team.bond_lookup import _forms, _tags

    base = _tags(bond.get("tags"))
    for key in ("alignment", "attribute", "gender"):
        if value := bond.get(key):
            base.add("balanced" if key == "attribute" and value == "neutral" else value)
    costumes = bond.get("tags_by_costume") or {}
    if isinstance(costumes, list):
        costumes = {"特定灵衣": costumes}
    stages = _forms(base, bond.get("tags_by_ascension") or {})
    variants = _forms(base, costumes)
    return {"基础": sorted(base), **{"灵基 " + str(k): sorted(v) for k, v in stages.items()},
            **{("灵衣 " + str(k) if k != "特定灵衣" else k): sorted(v) for k, v in variants.items()}}


def snapshot(root):
    from battle_editor.ai_team.bond_lookup import SCOPES, lookup_forms
    from battle_editor.catalog import build_initial_catalog, resolve_media
    from battle_editor.equip_filters import catalog_filter_metadata, read_equip_filters
    from battle_editor.validation import DEFAULTS
    from battle_editor.bond_optimizer import read_inventory
    from battle_editor.box_accounts import data_root

    source = build_initial_catalog(root)
    stock = read_inventory(data_root(root))
    # The chooser needs categories before the expensive support template scan.
    # Resolve only icons supplied by this instance's own media manifest.
    class_icons = {}
    for key, url in source.get("uiAssets", {}).get("classes", {}).items():
        path = resolve_media(root, "ui", url.split("/")[-1])
        if path:
            class_icons[key] = str(path)
    equip_index = read_equip_filters(root)
    equip_labels = {e["id"]: e["label"] for e in catalog_filter_metadata(equip_index)["effects"]}
    equip_facts = equip_index.get("equips", {})
    result = {"defaults": DEFAULTS, "special": source["specialSkillChoices"]["groups"],
              "scopes": {key: value[0] for key, value in SCOPES.items()}}
    for group in ("servants", "equips", "mysticCodes"):
        owned = stock[group][1] if group in stock else {}
        inventory = set(source["inventory"].get(group, []))
        items = result[group] = []
        for item in source[group]:
            row = select(item, "id name nameJp collectionNo cost rarity className classKey "
                               "cards aliases searchAliases common orderChange forms defaultFormKey npVariants npFilter bond bondOwner")
            row["owned"] = item["id"] in inventory
            if group == "equips":
                facts = equip_facts.get(str(item["id"]))
                if isinstance(facts, dict):
                    info = select(facts, "kind kindLabel source sourceLabel statType atkMax hpMax")
                    info["summaryOnly"] = True
                    for key in ("base", "mlb"):
                        info[key] = select(facts.get(key) or {}, "tags initialNp")
                    row["filters"] = info
                    row["effectLabels"] = {
                        k: equip_labels.get(k, k)
                        for k in dict.fromkeys(info["base"].get("tags", []) + info["mlb"].get("tags", []))
                    }
            if group == "servants":
                if icon := class_icons.get(item.get("classKey")):
                    row["classIconPath"] = icon
                row["projections"] = projections(item.get("bond") or {})
                row["hits"] = {key: sorted(value) for key, value in
                               lookup_forms(item.get("bond") or {}, SCOPES, None).items()}
                train = owned.get(item["id"], {})
                row["training"] = select(train, "level tdLv skillLvs appendLvs atkFou hpFou limitCount")
            if group != "equips":
                for key in ("skills", "skillVariants"):
                    row[key] = [select(s, "id num name target detail coolDown") for s in item.get(key, [])]
                row["tdId"] = (item.get("np") or {}).get("id")
                row["np"] = (item.get("np") or {}).get("name")
            if group == "mysticCodes" and item.get("image"):
                path = resolve_media(root, "mystic", item["image"].split("/")[-1])
                if path:
                    row["icon"] = str(path)
            row["image"] = bool(item.get("image"))
            items.append(row)
    return result


if __name__ == "__main__":
    base = Path(__file__).resolve().parents[1] / "agent"
    sys.path[:0] = [str(base), str(base / "custom")]
    from core.paths import enter_workshop
    project = Path(sys.argv[1]).resolve(strict=True)
    enter_workshop(project)
    print(json.dumps(snapshot(project), ensure_ascii=False, separators=(",", ":")))
