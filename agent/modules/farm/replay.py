"""Quest eligibility and input checks for deterministic Laplace replays."""


class Rejected(ValueError):
    """One candidate is unsupported or failed its replay."""


def _waves(q):
    return q.get("stages") or []


def _complete(q):
    return _waves(q) and all(stage.get("enemies") for stage in _waves(q))


def inspect_effects(skills):
    # The manual delegate has no decision queue for random branches. Even an
    # otherwise successful replay does not prove the other branches are safe.
    for action in skills:
        for effect in action.get("functions", []):
            if ("random" in effect.get("funcTargetType", "").lower()
                    or effect.get("funcType") in ("instantDeath", "forceInstantDeath")
                    or any(row.get("ActSetWeight", 0) > 0 or 0 < row.get("Rate", 1000) < 1000
                           for row in effect.get("svals", []))):
                raise Rejected("技能或宝具含随机效果，未纳入稳定方案")


def check_quest(q):
    if q.get("afterClear") not in ("repeatLast", "repeatFirst") or q.get("type") not in ("free", "event"):
        raise Rejected("首版仅接受可重复挑战的自由本或活动周回本")
    if not _complete(q) or not 1 <= len(_waves(q)) <= 3:
        raise Rejected("需要有完整敌人数据的 1–3 波关卡")
    if q.get("restrictions") or len(q.get("availableEnemyHashes", [])) > 1:
        raise Rejected("有出战限制或多个敌方样本，不能按单一阵容验证")
    for i, wave in enumerate(_waves(q), 1):
        if (wave.get("wave") != i or wave.get("fieldAis") or wave.get("call")
                or wave.get("originalScript") or len(wave["enemies"]) > 3):
            raise Rejected("场地 AI、增援或不连续的波次暂不支持")
        for enemy in wave["enemies"]:
            if (enemy.get("deck") != "enemy" or enemy.get("hp", 0) < 1 or enemy.get("infoScript")
                    or set(enemy.get("enemyScript") or {}) - {"appear"}):
                raise Rejected("需要普通单血条敌人")


def _version(items, num, specified, label):
    choices = [v for v in items if v.get("num") == num and v.get("priority", 1) > 0]
    if specified:
        choices = [v for v in choices if v["id"] == specified]
    if not choices:
        raise Rejected(f"国服{label}版本不存在")
    # Never silently assume the latest strengthening.
    return min(choices, key=lambda item: item.get("priority", 1))["id"]


def player_record(row, svt):
    levels = row["skillLvs"]
    ids = row.get("skillIds") or [None] * 3
    skills = [_version(svt["skills"], n, ids[n-1], "技能") if lv else 0 for n, lv in enumerate(levels, 1)]
    return dict(svt_id=row["svtId"], lv=row["lv"], np_lv=row["tdLv"],
                atk_fou=row.get("atkFou", 0), hp_fou=row.get("hpFou", 0), ascension=row["limitCount"],
                skill_lv1=levels[0], skill_lv2=levels[1], skill_lv3=levels[2],
                append_levels=row["appendLvs"], skill_ids=skills,
                np_id=_version(svt["noblePhantasms"], 1, row.get("tdId"), "宝具"),
                is_friend=row.get("supportType") == "friend")


def turn_records(rows):
    result = []
    for n, turn in enumerate(rows, 1):
        if turn["turn"] != n or not turn["actions"] or turn["actions"][-1]["kind"] != "np":
            raise Rejected("需要连续的纯宝具清面方案")
        actions = []
        for a in turn["actions"]:
            if a["kind"] == "swap":
                actions.append(dict(kind="master", skill=3, swap=[a["out"], a["in"]]))
            elif a["kind"] in ("skill", "master", "np") and "choice" not in a:
                actions.append(a)
            else:
                raise Rejected("暂不支持随机发牌、退场或特殊技能分支")
        result.append(dict(actions=actions))
    return result
