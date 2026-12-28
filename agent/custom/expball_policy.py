"""兼容已有原生入口和只将 agent/custom 加入路径的离线工具。"""
if __package__ and __package__.endswith(".custom"):
    from ..modules.enhancement import expball
else:
    import sys
    from pathlib import Path

    _agent = str(Path(__file__).resolve().parents[1])
    if _agent not in sys.path:
        sys.path.insert(0, _agent)
    from modules.enhancement import expball


ExpballConfigError = expball.ExpballConfigError
ExpballConfig = expball.ExpballConfig
TargetQuota = expball.TargetQuota
CardObservation = expball.CardObservation
integer = expball.integer
boolean = expball.boolean
normalize_name = expball.normalize_name
read_number = expball.read_number
read_level = expball.read_level
parse_targets = expball.parse_targets
material_allowed = expball.material_allowed
