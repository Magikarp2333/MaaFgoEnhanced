"""Compatibility exports for editor and farm consumers of CN observations."""

if __package__ and __package__.endswith(".battle_editor"):
    from ..modules.box.observations import (
        FIELDS, FILE, KINDS, Observations, apply_versions, discard_stale_points, enrich,
        inventory_lock, key, load, overlay, preserve_bond, quest_index, quest_row, resolve,
        rules, save_report, utc_now, valid,
    )
else:
    from modules.box.observations import (
        FIELDS, FILE, KINDS, Observations, apply_versions, discard_stale_points, enrich,
        inventory_lock, key, load, overlay, preserve_bond, quest_index, quest_row, resolve,
        rules, save_report, utc_now, valid,
    )
