"""Match a single selected CN quest card against public quest metadata locally.

Regenerate the shipped snapshot from the project root with
python -m agent.battle_editor.current_quest --write-bundled
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor

if __package__.endswith(".battle_editor"):
    from ..modules.farm import quest_catalog as catalog
else:
    from modules.farm import quest_catalog as catalog


refresh_quest_index = catalog.refresh_quest_index
resolve_current_quest = catalog.resolve_current_quest
quest_by_id = catalog.quest_by_id


def _grand_records():
    # Grand wars do not appear in Atlas's CN phase search. Their known IDs have
    # fixed opening windows. Fetch the nine maps only when preparing a release.
    from . import common_teams as common
    from .farm.routes import GRAND_WARS
    ids = [info[0] for info in GRAND_WARS.values()]
    with ThreadPoolExecutor(max_workers=3) as pool:
        for wid, war in zip(ids, pool.map(catalog._fetch, [f"/nice/CN/war/{wid}" for wid in ids])):
            if war["id"] != wid or war["parentWarId"] != common.GRAND_BOARD_WAR:
                raise ValueError("冠位地图编号错误")
            for spot in war["spots"]:
                for row in spot["quests"]:
                    if (row["warId"] == wid and row["name"].startswith("冠位钻研战")
                            and common.grand_quest_class(row["id"], 1) and common._free_quest(row)):
                        yield dict(row, phase=1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-bundled", required=True, action="store_true")
    parser.parse_args()
    snapshot = catalog._update(catalog.qm.BUNDLED, grand_records=_grand_records())
    print(catalog.qm.BUNDLED, len(snapshot["quests"]))
