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

@Composable
internal fun FarmBudgetButton(amount: Int, overlay: Boolean, enabled: Boolean, setInput: (String) -> Unit) {
    val label = "上限设为 $amount AP"
    val apply = { setInput(amount.toString()) }
    if (overlay) {
        OverlayBarButton(enabled = enabled, onClick = apply) {
            Text(label, style = MaterialTheme.typography.labelSmall)
        }
    } else TextButton(enabled = enabled, onClick = apply) { Text(label) }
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
