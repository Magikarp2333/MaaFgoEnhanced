package com.aliothmoon.maafw.ui.tasks

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import com.aliothmoon.maafw.domain.ResolvedConfiguredTask
import com.aliothmoon.maafw.domain.RunConfigurationId
import com.aliothmoon.maafw.overlay.OverlayBarButton
import com.aliothmoon.maafw.runner.validForSave
import com.aliothmoon.maafw.runner.FarmBudget
import com.aliothmoon.maafw.runner.farmBudget
import com.aliothmoon.maafw.session.SessionIntent
import com.aliothmoon.maafw.session.SessionUiState

internal val LocalTaskDraft = staticCompositionLocalOf { false }
internal val LocalFarmBudget = staticCompositionLocalOf<FarmBudget?> { null }
internal fun ResolvedConfiguredTask.farmBudgetForEditor() = options.farmBudget()

/** Project flat, persisted chapter keys into section → chapter → quest for both editors.
 * Tapping a section selects its first real chapter, retaining the active one on a repeated tap.
 * Neither the resolver nor the saved configuration ever sees an artificial section key.
 */
internal fun ResolvedConfiguredTask.withFarmChapters(): ResolvedConfiguredTask {
    if (taskName != com.aliothmoon.maafw.runner.AUTO_FARM) return this
    val separator = " › "
    return copy(options = options.map { option ->
        if (option.name != "全自动周回章节" || option.cases.any { separator !in it.label }) return@map option
        val groups = option.cases.groupBy { it.label.substringBefore(separator) }
        option.copy(label = "篇章", cases = groups.map { (section, chapters) ->
            val active = chapters.singleOrNull { it.active }
            val visible = if (active == null) emptyList() else listOf(
                option.copy(depth = option.depth + 1, cases = chapters.map { chapter ->
                    chapter.copy(label = chapter.label.substringAfter(separator))
                })
            )
            (active ?: chapters.first()).copy(label = section, children = visible)
        })
    })
}

@Composable
private fun LimitAction(label: String, overlay: Boolean, enabled: Boolean, apply: () -> Unit) {
    if (overlay) {
        OverlayBarButton(enabled = enabled, onClick = apply) {
            Text(label, style = MaterialTheme.typography.labelSmall)
        }
    } else TextButton(enabled = enabled, onClick = apply) { Text(label) }
}

@Composable
internal fun PodLimitButton(budget: FarmBudget, overlay: Boolean, enabled: Boolean, setInput: (String) -> Unit) {
    val count = budget.count ?: return
    if (count <= 9 && !budget.podsReady) {
        LimitAction("上限设为 $count 个", overlay, enabled) { setInput(count.toString()) }
    }
}

/** Both editors hide the wire sentinel. A positive override survives changes of stage and count. */
@Composable
internal fun FarmBudgetButton(
    budget: FarmBudget, ap: Boolean, automatic: Boolean, overlay: Boolean,
    enabled: Boolean, setInput: (String) -> Unit,
) {
    val style = if (overlay) MaterialTheme.typography.labelSmall else MaterialTheme.typography.bodySmall
    val name = if (ap) "自然 AP" else "队伍 COST"
    if (automatic) {
        Text("$name 上限 · 自动", style = style)
        Text(if (ap) budget.apMessage else "按当前账号的 COST 上限配队。", style = style)
        LimitAction("手动设置 $name", overlay, enabled) {
            setInput(if (ap) budget.batchAP?.toString().orEmpty() else "")
        }
    } else {
        if (ap) budget.suggestedLimit?.let { amount ->
            LimitAction("上限设为 $amount AP", overlay, enabled) { setInput(amount.toString()) }
        }
        LimitAction("恢复自动 · $name", overlay, enabled) { setInput("0") }
    }
}

@Composable
internal fun TaskDraftBar(
    state: SessionUiState,
    id: RunConfigurationId,
    task: ResolvedConfiguredTask,
    onIntent: (SessionIntent) -> Unit,
) {
    val dirty = task.instanceId in state.pendingTaskEdits
    val count = state.batchRemainders[task.instanceId]
    val notice = state.batchNotices[task.instanceId]
    val budget = task.farmBudgetForEditor()
    val enabled = !state.configurationLocked
    if (!dirty && notice == null && budget?.ready != false) return
    val valid = task.options.validForSave()
    Column {
        if (budget?.ready == false) Text(
            budget.message, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error,
        )
        if (dirty) {
            Text(
                if (valid) "本次会话已暂存。手动启动使用当前设置，定时任务只读已保存设置。"
                else "请先修正输入。暂存的设置尚未保存。",
                style = MaterialTheme.typography.bodySmall,
            )
            Row {
                TextButton(
                    enabled = enabled && valid,
                    onClick = { onIntent(SessionIntent.SaveTaskEdits(id, task.instanceId)) },
                ) { Text("保存设置") }
                TextButton(
                    enabled = enabled,
                    onClick = { onIntent(SessionIntent.DiscardTaskEdits(id, task.instanceId)) },
                ) { Text("放弃暂存") }
            }
        }
        if (notice != null) {
            var reset by remember(id, task.instanceId, notice) { mutableStateOf(false) }
            Text(if (reset) "清除后将按当前次数重新开始，无法恢复这次进度。" else notice,
                style = MaterialTheme.typography.bodySmall)
            Row {
                if (reset) {
                    TextButton(onClick = { reset = false }) { Text("取消") }
                    TextButton(enabled = enabled, onClick = {
                        onIntent(SessionIntent.ResetBatchProgress(id, task.instanceId))
                    }) { Text("确认清除进度") }
                } else {
                    if (count != null) TextButton(
                        enabled = enabled,
                        onClick = { onIntent(SessionIntent.FillNextBatch(id, task.instanceId)) },
                    ) { Text("填入剩余 $count 场") }
                    TextButton(enabled = enabled, onClick = { reset = true }) { Text("清除进度") }
                }
            }
        }
    }
}
