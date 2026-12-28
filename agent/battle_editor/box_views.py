"""Read-only views of confirmed CN OCR fields. Never rewrite imports or declarations."""
from .box_scan import load, apply_versions


def project_inventory(root, document, kind):
    if not isinstance(document, dict) or document.get("region") not in (None, "CN"):
        return document
    observed = load(root)
    if not isinstance(document.get(kind), list):
        return document
    rows = []
    for row in document[kind]:
        if not isinstance(row, dict) or row.get("copies", 1) != 1:
            rows.append(row)
            continue
        sid = str(row.get("id"))
        view = dict(row)
        if kind == "servants":
            from .box_scan import discard_stale_points
            discard_stale_points(view, observed[kind].get(sid, {}))
        for field, value in observed[kind].get(sid, {}).items():
            if field == "_observed":
                continue
            if field == "limitBreak":
                view.update(limit_break=value, limit_break_known=True)
            else:
                view["level" if field == "lv" else field] = value
        if kind == "servants":
            versions = {**view, "lv": view.get("level") or 0}
            apply_versions(sid, versions, observed["quests"])
            view.update({k: versions[k] for k in ("skillIds", "tdId", "cnAssumed") if k in versions})
        rows.append(view)
    return {**document, kind: rows}


def training_view(root, declared):
    data = load(root)
    if not data["servants"]:
        return declared
    result = {r["svtId"]: dict(r) for r in declared}
    for sid, row in data["servants"].items():
        fields = {}
        if row.get("tdLv"):
            fields["np"] = row["tdLv"]
        if row.get("skillLvs") and all(row["skillLvs"]):
            fields["skills"] = row["skillLvs"]
        if not fields:
            continue
        entry = result.setdefault(int(sid), {"svtId": int(sid), "np": None, "skills": None,
                                             "updatedAt": data["lastScan"]["at"]})
        for field, value in fields.items():
            if entry.get(field) is None:
                entry[field] = value
                entry.setdefault("scanned", []).append(field)
    return list(result.values())
