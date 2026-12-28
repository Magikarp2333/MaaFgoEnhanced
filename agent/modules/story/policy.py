"""Retry and repeated-popup guards. No action is issued by these decisions."""
FORMATION_NOTICE = "主线限制-关闭提示"


class StoryStopped(RuntimeError):
    pass


class StoryQuestRetry(StoryStopped):
    """重新定位当前未完成关卡，不增加推进计数。"""


class StoryMapTargetNotFound(StoryStopped):
    """已经遍历当前地图，但未找到可操作的目标。"""


def reserve_restriction(counts, name):
    # 多位指定从者可能依次弹出同名的编制限制提示。
    limit = 8 if name == FORMATION_NOTICE else 3
    if counts.get(name, 0) >= limit or sum(counts.values()) >= 20:
        raise StoryStopped(f"限制编队处理重复无效：{name}，已停止，请手动检查")
    counts[name] = counts.get(name, 0) + 1


def retry_target(mode, retry_enabled, use_stone, retries, limit, recognize):
    """Require evidence of a safe retreat before handing a target back to the executor."""
    if mode != "native" or not retry_enabled:
        raise StoryStopped("当前未启用战败重进。请手动处理，或在原生自动战斗中开启“战败后自动退出重进”后重试。")
    if use_stone:
        if not recognize("主线-灵脉石不足"):
            raise StoryStopped("未能确认灵脉石按钮或正数库存，也无法确认灵脉石不足，已保留续关画面。请检查库存并手动处理本次战败。")
    elif recognize("主线-灵脉石确认"):
        # 消费确认框可能透出下层的撤退按钮。
        raise StoryStopped("当前显示灵脉石使用确认框，无法自动撤退。请取消弹窗并手动处理本次战败。")
    if retries >= limit:
        raise StoryStopped(f"本关已战败重进{retries}次，仍未通关，已保留现场停止。请调整队伍或战斗方案后重试；可在“战败重进次数上限”修改限制。")
    retreat = recognize("战斗失败_不回主界面")
    if not retreat:
        raise StoryStopped("未找到续关页的“撤退”按钮，无法自动重进。请检查当前弹窗，手动处理战败后重试。")
    return retreat
