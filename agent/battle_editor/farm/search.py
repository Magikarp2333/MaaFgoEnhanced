"""Provide editor catalogs to the standalone route generator."""
from pathlib import Path

from ..ai_team.planner_data import battle_formula, planner_data, servant_data
from ..common_teams import grand_quest_class
from ..equip_filters import read_equip_filters
from ..validation import ORDER_CHANGE_IDS
if __package__ and __package__.endswith(".battle_editor.farm"):
    from ...modules.farm import search
else:
    from modules.farm import search


def candidates(box, quest, catalog, options):
    group = grand_quest_class(quest.get("id"), quest.get("phase"))
    if group:
        if options.get("grandClass", group) != group:
            return
        options = {**options, "grandClass": group}
    data = search.SearchData(servant_data, planner_data, battle_formula,
                             lambda: read_equip_filters(Path(__file__).resolve().parents[3]),
                             frozenset(ORDER_CHANGE_IDS))
    yield from search.candidates(box, quest, catalog, options, data=data,
                                 lineup_fallback=bool(group and not options.get("_grandId")))
