"""Build a missing-field OCR request from the bound snapshot, never a replacement roster."""
from ..box_accounts import current
from ..stat_import import read_details

STAGES = {
    "levels": ("lv", "limitCount"), "np_list": ("tdLv",), "atkFou": ("atkFou",),
    "hpFou": ("hpFou",), "skills": ("skillLvs",), "append": ("appendLvs",),
    "details": ("bond_level", "bond_limit"), "equips": ("lv", "limitBreak"),
}


def requests(root, box, options):
    home, account = current(root)
    if not account:
        return {}
    details = read_details(home)
    if not details or ("roster" not in details and (home / "config/Farm/CN/box.json").exists()):
        return {}
    return targets(box, details.get("roster", {}), options)


def targets(box, counts, options):
    """Share the exact same target selection with the read-only capture auditor."""
    excluded = set(options.get("exclude", []))
    requests = {}
    for stage, keys in STAGES.items():
        kind = "equips" if stage == "equips" else "servants"
        targets = {}
        for sid, row in box[kind].items():
            if counts.get(kind, {}).get(str(sid)) != 1:
                continue
            if kind == "servants" and (sid in excluded or row.get("remaining") == 0 or
                                       (row.get("bond_limit") and row.get("bond_level") == row["bond_limit"])):
                continue
            fields = [k for k in keys if k in row.get("uncertain", ()) or row.get(k) is None]
            if fields:
                targets[str(sid)] = fields
        if targets:
            requests[stage] = targets
    mc = options.get("mysticCodeId")
    if not box["mysticCodes"] or mc and mc not in box["mysticCodes"]:
        requests["mystic"] = {str(mc) if mc else "*": ["lv"]}
    return requests


def collect(batch, observed, stage, targets):
    """Only copy pre-authorized holes from paired readings for unambiguous cards."""
    from ..box_scan import enrich
    wanted = "mysticCodes" if stage == "mystic" else "equips" if stage == "equips" else "servants"
    for (kind, sid), row in observed.rows.items():
        if kind != wanted:
            continue
        fields = targets.get(sid, targets.get("*", ()))
        if not fields:
            continue
        values = enrich(kind, sid, row)
        if stage == "details":
            # Validate a rank and cap as a pair even for a single missing half.
            if not all(k in values for k in STAGES[stage]):
                continue
            fields = STAGES[stage]
        patch = {k: values[k] for k in fields if k in values}
        if patch:
            batch.rows[kind, sid].update(patch)
