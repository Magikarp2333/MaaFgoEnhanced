"""Small offline projection of the editor catalog for one local instance."""
import json
from functools import cache
from pathlib import Path
import sys
from urllib.parse import unquote


def select(item, fields):
    return {k: item[k] for k in fields.split() if item.get(k) is not None}


def snapshot(root):
    from battle_editor.ai_team.bond_lookup import SCOPES, form_tags, lookup_form_hits
    from battle_editor.catalog import build_initial_catalog, resolve_media
    from battle_editor.equip_filters import read_equip_filters
    from battle_editor.bond_optimizer import read_inventory
    from modules.workshop.validation import DEFAULTS

    source = build_initial_catalog(root)
    @cache
    def skill_icon(url):
        if isinstance(url, str) and url.startswith(("/media/skill/", "/media/ui/")):
            _, _, kind, name = url.split("/", 3)
            path = resolve_media(root, kind, unquote(name))
            if path:
                return str(path)

    def skill(item):
        value = select(item, "id num name target targets detail coolDown")
        if path := skill_icon(item.get("icon")):
            value["icon"] = path
        return value

    owned_servants = read_inventory(root)["servants"][1]
    # The chooser needs categories before the expensive support template scan.
    # Resolve only icons supplied by this instance's own media manifest.
    class_icons = {}
    for key, url in source.get("uiAssets", {}).get("classes", {}).items():
        path = resolve_media(root, "ui", url.split("/")[-1])
        if path:
            class_icons[key] = str(path)
    equip_labels = {e["id"]: e["label"] for e in source["equipFilters"]["effects"]}
    equip_facts = read_equip_filters(root).get("equips", {})
    result = {"defaults": DEFAULTS, "special": source["specialSkillChoices"]["groups"],
              "scopes": {key: value[0] for key, value in SCOPES.items()}}
    for group in ("servants", "equips", "mysticCodes"):
        inventory = set(source["inventory"].get(group, []))
        items = result[group] = []
        for item in source[group]:
            row = select(item, "id name nameJp collectionNo cost rarity className classKey "
                               "cards aliases searchAliases common orderChange forms defaultFormKey npVariants npFilter bond")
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
                forms = form_tags(item.get("bond") or {})
                base, stages, costumes = forms
                row["projections"] = {
                    "基础": sorted(base),
                    **{f"灵基 {k}": sorted(v) for k, v in stages.items()},
                    **{k: sorted(v) for k, v in costumes.items()},
                }
                row["hits"] = {key: sorted(value) for key, value in
                               lookup_form_hits(forms, SCOPES, None).items()}
                train = owned_servants.get(item["id"], {})
                row["training"] = select(train, "level tdLv skillLvs appendLvs atkFou hpFou limitCount")
            if group != "equips":
                for key in ("skills", "skillVariants", "appendSkills"):
                    row[key] = [skill(s) for s in item.get(key, [])]
                row["tdId"] = (item.get("np") or {}).get("id")
                row["np"] = (item.get("np") or {}).get("name")
                row["npColor"] = (item.get("np") or {}).get("cardType")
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
