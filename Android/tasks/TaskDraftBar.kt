package com.aliothmoon.maafw.ui.tasks

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.staticCompositionLocalOf
import com.aliothmoon.maafw.domain.ResolvedConfiguredTask
import com.aliothmoon.maafw.domain.RunConfigurationId
import com.aliothmoon.maafw.runner.validForSave
import com.aliothmoon.maafw.session.SessionIntent
import com.aliothmoon.maafw.session.SessionUiState

internal val LocalTaskDraft = staticCompositionLocalOf { false }

@Composable
internal fun TaskDraftBar(
    state: SessionUiState,
    id: RunConfigurationId,
    task: ResolvedConfiguredTask,
    onIntent: (SessionIntent) -> Unit,
) {
    val dirty = task.instanceId in state.pendingTaskEdits
    val count = state.batchRemainders[task.instanceId]
    val enabled = !state.configurationLocked
    if (!dirty && count == null) return
    val valid = task.options.validForSave()
    Column {
        if (dirty) {
            Text(
                if (valid) "本次会话已暂存。手动启动使用当前设置，定时任务只读已保存设置。"
                else "已暂存未完成的输入。请先修正标红的选项。",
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
        if (count != null) {
            TextButton(
                enabled = enabled,
                onClick = { onIntent(SessionIntent.FillNextBatch(id, task.instanceId)) },
            ) { Text("填入剩余 " + count + " 场，重新核对补体额度") }
        }
    }
}
