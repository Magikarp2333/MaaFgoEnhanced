"""兼容仅将 agent/custom 加入搜索路径的脚本及既有原生动作。"""
if __package__ and __package__.endswith(".custom"):
    from ..modules.bond import matcher
else:
    import sys
    from pathlib import Path

    _agent = str(Path(__file__).resolve().parents[1])
    if _agent not in sys.path:
        sys.path.insert(0, _agent)
    from modules.bond import matcher


SEVEN_CLASSES = matcher.SEVEN_CLASSES
BOND_EQUIP_FAMILIES = matcher.BOND_EQUIP_FAMILIES
MASH_PORTRAIT_ID = matcher.MASH_PORTRAIT_ID
CHALDEA_TEATIME_ID = matcher.CHALDEA_TEATIME_ID
FRONT_SUPPORT_PERCENT = matcher.FRONT_SUPPORT_PERCENT
EquipPlan = matcher.EquipPlan
rarity_order = matcher.rarity_order
servant_trait_variants = matcher.servant_trait_variants
target_matches = matcher.target_matches
equip_is_permanent_bond = matcher.equip_is_permanent_bond
bond_equip_effects = matcher.bond_equip_effects
bond_equip_family = matcher.bond_equip_family
front_bond_percent = matcher.front_bond_percent
team_bond_score = matcher.team_bond_score
marginal_equip_gain = matcher.marginal_equip_gain
optimize_equips = matcher.optimize_equips
rank_servants = matcher.rank_servants
optimize_formation = matcher.optimize_formation

# 旧版编辑器使用过的内部名称。
_best_percent = matcher.best_percent
_unique_family_equips = matcher.unique_family_equips
_flat_bonus = matcher.flat_bonus
_base_points = matcher.base_points
_bond_points = matcher.bond_points
