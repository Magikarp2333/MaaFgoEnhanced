"""Upstream file contract for the Box snapshot parser."""

# Projection contract, checked against upstream statistics.py by tools/check_stat_exporter.py.
# The fields describe what we read when available, not mandatory columns in every row.
CARD = "id svtId lv limitCount adjustAtk adjustHp skillLv1 skillLv2 skillLv3 treasureDeviceLv1 status"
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
