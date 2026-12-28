"""Compatibility exports for modules.bond.forecast."""
if __package__ and __package__.endswith(".battle_editor"):
    from ..modules.bond.forecast import (
        OPTIONS, SLOT_OPTIONS, MAX_PERCENT, BOND_15_PERCENT, forecast_bond
    )
else:
    from modules.bond.forecast import (
        OPTIONS, SLOT_OPTIONS, MAX_PERCENT, BOND_15_PERCENT, forecast_bond
    )
