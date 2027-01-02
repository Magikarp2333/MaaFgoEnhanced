"""Build the offline bond table from public Chaldea dist/questPhaseDetails.*.json."""
import argparse
import json
from pathlib import Path

FARM = Path(__file__).resolve().parents[1] / "agent/modules/farm"


def build(directory):
    quests = json.loads((FARM / "current_quests_cn.json").read_bytes())["quests"]
    wanted = {(q["questId"], q["phase"]) for q in quests if q["kind"] in ("free", "daily")}
    values = {}
    for path in sorted(directory.glob("questPhaseDetails.*.json")):
        for row in json.loads(path.read_bytes()):
            key = row["questId"], row["phase"]
            if key not in wanted:
                continue
            bond = row["bond"]
            if type(bond) is not int or not 0 < bond <= 1_000_000 or values.get(key, bond) != bond:
                raise ValueError(f"Invalid or conflicting base bond for {key}")
            values[key] = bond
    missing = wanted - values.keys()
    if missing or not wanted:
        raise ValueError(f"Incomplete quest phase data, missing {sorted(missing)[:10]}")
    return {f"{qid}:{phase}": values[qid, phase] for qid, phase in sorted(wanted)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Chaldea public game data directory")
    data = build(parser.parse_args().directory)
    (FARM / "quest_bond_cn.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf8")
