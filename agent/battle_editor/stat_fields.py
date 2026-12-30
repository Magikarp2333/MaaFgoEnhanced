"""Upstream file contract for the Box snapshot parser."""

# Projection contract, checked against upstream statistics.py by tools/check_stat_exporter.py.
# The fields describe what we read when available, not mandatory columns in every row.
CARD = "id svtId lv limitCount adjustAtk adjustHp skillLv1 skillLv2 skillLv3 treasureDeviceLv1 status"
# Optional toplogin extensions. An exporter can omit the entire group.
MISSION_TABLES = {
    "userEventMission": "missionId missionTargetId missionProgressType",
    "userEventMissionFix": "missionId num",
    "userEventMissionConditionDetail": "conditionDetailId missionTargetId progressNum",
}
GRAND_TABLES = {
    "userSvtGrand": "grandGraphId userSvtId svtId equipTarget1 equipTarget2 equipTarget3 script",
    "userClassBoardSquare": "classBoardBaseId classBoardSquareIds classBoardUnlockSquareIds",
    "userClassStatistics": "classId type typeVal",
}
TABLES = {
    "userGame": "friendCode userId rkchannel qp",
    "userSvt": CARD,
    "userSvtStorage": "id svtId lv",
    "userSvtCollection": "svtId friendship friendshipRank friendshipExceedCount",
    "userSvtAppendPassiveSkill": "svtId unlockNums",
    "userSvtAppendPassiveSkillLv": "userSvtId appendPassiveSkillNums appendPassiveSkillLvs",
    "userEquip": "equipId lv",
    "userItem": "itemId num",
    "userSvtCoin": "svtId num",
    "userQuest": "questId clearNum",
}
