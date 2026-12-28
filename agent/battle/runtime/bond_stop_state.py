"""战斗、编队、结算共用同一个根任务状态表。"""
if __package__ and __package__.endswith(".battle.runtime"):
    from ...core.runtime_state import installation_value
    from ...modules.bond.state import BOND_GOAL_REASONS, BOND_PAGE_MISS_LIMIT, BondRotation, BondStop, BondStopStates
else:
    from core.runtime_state import installation_value
    from modules.bond.state import BOND_GOAL_REASONS, BOND_PAGE_MISS_LIMIT, BondRotation, BondStop, BondStopStates


bond_stops = installation_value("bond.stops", BondStopStates())
