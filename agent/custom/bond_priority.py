"""沿用原生战斗的身份归一规则，批次决策由羁绊模块负责。"""
from battle.data.servant_identity import canonical_servant_id
from modules.bond import BondBatch, BondRotation, policy


def inspection_slots(plan: dict, rotation: BondRotation) -> list[int]:
    return policy.inspection_slots(plan, rotation, identity=canonical_servant_id)


def decide_batch(plan: dict, rotation: BondRotation, readings: dict) -> BondBatch:
    return policy.decide_batch(plan, rotation, readings, identity=canonical_servant_id)
