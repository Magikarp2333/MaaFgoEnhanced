"""Bind public Grand Duel opening effects to a single-wave Laplace replay."""
from __future__ import annotations

if __package__ and __package__.endswith(".battle_editor.farm"):
    from ...modules.farm.replay import Rejected, inspect_effects
else:
    from modules.farm.replay import Rejected, inspect_effects


# Chaldea's FieldAiManager and SvtAiManager only run a subset of NiceAi.
# In a one-turn clear, enemy turns and later player turns are unreachable.
_ENEMY_TURN = {
    "anytime", "nomal", "maxnp", "reactionEnemyturnStart", "reactionEnemyturnEnd",
    "reactionEnemyTurnStartPriority", "reactionEnemyTurnEndPriority",
}
_STAGE_SCRIPT = {
    "aiFieldIds", "enemyFieldPosCount", "NoEntryIds", "enemyEntryOrder", "enemyAutoTargetOrder",
    "EnemyUiId", "startBattleAssetId", "startBattleSkip", "startEffectReleaseId", "priorityBG", "priorityBgm",
}


def _check_skill(skill, source):
    functions = skill.get("functions") if isinstance(skill, dict) else None
    if not functions or any(
        not fn.get("svals") or fn.get("funcType") in (None, "unknown")
        or fn.get("funcTargetType") not in ("self", "ptAll", "ptOther", "ptFull", "enemyAll")
        or any(b.get("type") in (None, "unknown") for b in fn.get("buffs", []))
        for fn in functions
    ):
        raise Rejected(f"{source} 技能效果数据不完整")
    inspect_effects([skill])


def _opening(row, *, field):
    source = f"{'场地' if field else '敌方'} AI {row['id']}"
    act = row["aiAct"]
    skill = act.get("skill")
    # 'random' here is the AI's default target flag. The skill functions
    # carry their own targets and predicates, including ptFull + class traits.
    if (row.get("probability") != 100 or row.get("condNegative")
            or not (row.get("cond") == "none" or field and row.get("cond") == "turn" and row.get("vals") == [1])
            or act.get("type") != "skillId" or act.get("target") != "random"
            or act.get("targetIndividuality") or act.get("script")
            or not skill or skill.get("id") != act.get("skillId")):
        raise Rejected(f"{source} 含未支持的开场条件、目标或技能")
    _check_skill(skill, source)
    return skill


def _field_skill(collection, enemy_count):
    rows = collection["mainAis"]
    first = rows[0]
    # The original Saber duel has a post-death sequence. The only enemy
    # must already be dead for it to run, so it cannot alter lethal damage.
    if (first["id"] == 94145400 and enemy_count == 1
            and all(r["timing"] == -6 and r["aiAct"]["type"] in ("changeThinking", "none") for r in rows)):
        return None
    if all(r["timing"] in (4, 5, 6) or (
        r.get("cond") == "turn" and not r.get("condNegative") and r["vals"][0] > 1
    ) for r in rows):
        return None
    if len(rows) != 1 or first["timing"] not in (1, 2, 9):
        raise Rejected(f"场地 AI {first['id']} 的触发时机或分支暂不支持")
    return _opening(first, field=True)


def _caster_marker(active):
    # Atlas labels -402 'unknown'. In this encounter the only skill sets a
    # marker consumed by Solomon's enemy-turn AI (94151220), after our clear.
    if (len(active) != 2 or any(r.get("actNumInt") != -402 for r in active)
            or active[1]["aiAct"]["type"] != "none"):
        return False
    act = active[0]["aiAct"]
    if act.get("skillId") != 94151624:
        return False
    functions = act["skill"]["functions"]
    if len(functions) != 1 or len(functions[0]["buffs"]) != 1:
        return False
    fn = functions[0]
    buff = fn["buffs"][0]
    return (fn["funcType"] == "addStateShort" and fn["funcTargetType"] == "self"
            and buff["type"] == "addIndividuality" and [v["id"] for v in buff["vals"]] == [6031]
            and fn["svals"][0].get("Value") == 9999)


def _enemy_opening(collection, war_id):
    rows = collection["mainAis"]
    active = [r for r in rows if r["actNum"] not in _ENEMY_TURN]
    if not active:
        return False
    code = rows[0]["id"]
    if war_id == 8407 and code == 94151297 and _caster_marker(active):
        return False
    # The native engine implements this exact encounter's target rotation
    # and condition evaluation in SvtAiManager.reactionPlayerActionStart.
    if war_id == 8405 and code == 94150530:
        for row in active:
            act = row["aiAct"]
            if (row["actNum"] != "reactionPlayeractionstart" or row.get("probability") != 100
                    or row.get("cond") not in ("existIndividualityOpponentFront", "checkSelfIndividuality",
                                               "checkSelfBuffIndividuality")
                    or act["type"] not in ("skillId", "changeThinking", "none")):
                raise Rejected("冠位暗匿者的行动分支不匹配")
            if act["type"] == "skillId":
                if ((act.get("skillId"), act.get("target")) not in ((94150500, "front"), (94150531, "random"))
                        or act["skill"]["id"] != act["skillId"]):
                    raise Rejected("冠位暗匿者的技能目标不匹配")
                _check_skill(act.get("skill"), f"敌方 AI {code}")
        return True
    if (len(active) != 1 or active[0]["actNum"] not in ("reactionWavestart", "reactionTurnstart")
            or sum(r["aiAct"]["type"] == "skillId" for r in rows) != 1):
        raise Rejected(f"敌方 AI {code} 含未支持的首回合反应")
    _opening(active[0], field=False)
    return True


def prepare_field(public, quest):
    """Return job.data additions. Keep enemy passives on quest, loaded once by Laplace."""
    try:
        if len(quest["stages"]) != 1:
            raise Rejected("冠位特殊效果仅支持单波首回合清场")
        wave = quest["stages"][0]
        script = wave.get("originalScript") or {}
        entries = wave.get("fieldAis") or []
        if (not wave.get("enemies") or wave.get("call") or set(script) - _STAGE_SCRIPT
                or script.get("aiFieldIds", entries) != entries):
            raise Rejected("冠位关卡场地脚本不匹配或含未支持的机制")
        field_ais, svt_ais = {}, {}
        has_trial = False
        seen = set()
        for entry in entries:
            code = entry["id"]
            if set(entry) != {"id"} or code in seen:
                raise Rejected("冠位关卡场地 AI 重复或含附加条件")
            seen.add(code)
            ai = public.get("field_ai", code)
            skill = _field_skill(ai, len(wave["enemies"]))
            if skill:
                field_ais[str(code)] = ai
                has_trial |= any(b["type"] == "upDamageSpecial" for fn in skill["functions"]
                                 for b in fn.get("buffs", []))
        if not has_trial:
            raise Rejected("缺少可验证的冠位试炼特殊威力效果")

        seen.clear()
        for enemy in wave["enemies"]:
            passive = enemy["classPassive"]
            if passive.get("appendPassiveSkillIds"):
                raise Rejected("未支持冠位敌方追加被动技能")
            for skill in passive["classPassive"] + passive["addPassive"]:
                _check_skill(skill, "敌方被动")
            if (enemy.get("originalEnemyScript") or {}).get("isGrandSvt") and not enemy["svt"].get("classId"):
                raise Rejected("冠位敌方从者缺少职阶编号")
            code = enemy["ai"]["aiId"]
            if code and code not in seen:
                seen.add(code)
                ai = public.get("svt_ai", code)
                if _enemy_opening(ai, quest.get("warId")):
                    svt_ais[str(code)] = ai
        return dict(field_ais=field_ais, svt_ais=svt_ais)
    except (KeyError, TypeError, AttributeError, IndexError) as exc:
        raise Rejected("冠位场地、敌方 AI 或被动数据不完整") from exc


def verify_field(data, manual_grand):
    """Check actual opening casts, accounting for duplicate enemies and timing order."""
    expected = {"field_skills": [], "svt_ai_skills": []}
    for collection in data["field_ais"].values():
        expected["field_skills"].append(collection["mainAis"][0]["aiAct"]["skillId"])
    for enemy in data["quest"]["stages"][0]["enemies"]:
        collection = data["svt_ais"].get(str(enemy["ai"]["aiId"]))
        if collection:
            # Assassin's conditional player-action reaction occurs after this snapshot.
            expected["svt_ai_skills"].extend(
                row["aiAct"]["skillId"] for row in collection["mainAis"]
                if row["actNum"] in ("reactionWavestart", "reactionTurnstart")
            )
    for key, ids in expected.items():
        actual = manual_grand.get(key)
        if (not isinstance(actual, list) or any(type(i) is not int for i in actual)
                or sorted(actual) != sorted(ids)):
            raise Rejected("冠位场地或敌方开场技能记录不匹配")
