"""Selection metadata and skill applicability from the native skill registry."""
from __future__ import annotations

if __package__ and __package__.endswith(".modules.workshop"):
    from ...battle.core.special_skills import SPECIAL_SKILL_GROUPS
else:
    from battle.core.special_skills import SPECIAL_SKILL_GROUPS

from .skill_catalog import build_catalog


def special_skill_catalog() -> dict:
    return build_catalog(SPECIAL_SKILL_GROUPS)


_MATCH_GROUPS = tuple(special_skill_catalog()["groups"])


def match_special_skill(member, skill_index, servant_meta=None):
    """Return ``(group, applicable)``; None applicability needs better metadata.

    A known older skill variant does not consume a menu choice. The native
    executor currently cannot safely mix such a variant with an active queue of
    the same field, so callers can explicitly report that execution boundary.
    """
    if not isinstance(member, dict) or type(skill_index) is not int or not 0 <= skill_index <= 2:
        return None, False
    identities = {str(member.get("svtId"))}
    if isinstance(servant_meta, dict):
        identities.add(str(servant_meta.get("id")))
        aliases = servant_meta.get("aliases")
        if isinstance(aliases, list):
            identities.update(str(alias) for alias in aliases)
    group = next((row for row in _MATCH_GROUPS
                  if identities.intersection(row["servantIds"])
                  and skill_index + 1 in row["skillNumbers"]), None)
    if group is None or not group.get("skillIds"):
        return group, bool(group)
    explicit = member.get("skillIds")
    chosen = explicit[skill_index] if isinstance(explicit, list) and len(explicit) > skill_index else None
    if chosen is None or type(chosen) is int and chosen == 0:
        skills = (servant_meta or {}).get("skills", [])
        chosen = next((row.get("id") for row in skills
                       if isinstance(row, dict) and row.get("num") == skill_index + 1), None)
    if type(chosen) is not int or chosen <= 0:
        return group, None
    return group, chosen in group["skillIds"]
