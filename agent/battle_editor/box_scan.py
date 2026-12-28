"""Compatibility exports for editor and farm consumers of CN observations."""

if __package__ and __package__.endswith(".battle_editor"):
    from ..modules.box import observations
else:
    from modules.box import observations

FIELDS = observations.FIELDS
FILE = observations.FILE
KINDS = observations.KINDS
Observations = observations.Observations
apply_versions = observations.apply_versions
discard_stale_points = observations.discard_stale_points
enrich = observations.enrich
inventory_lock = observations.inventory_lock
key = observations.key
load = observations.load
overlay = observations.overlay
preserve_bond = observations.preserve_bond
quest_index = observations.quest_index
quest_row = observations.quest_row
resolve = observations.resolve
rules = observations.rules
utc_now = observations.utc_now
valid = observations.valid
_atomic = observations.save_report
