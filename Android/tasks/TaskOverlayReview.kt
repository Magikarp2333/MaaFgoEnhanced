package com.aliothmoon.maafw.overlay

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import com.aliothmoon.maafw.i18n.asString
import com.aliothmoon.maafw.session.SessionEffect
import com.aliothmoon.maafw.session.SessionIntent
import com.aliothmoon.maafw.session.TaskSurface
import com.aliothmoon.maafw.theme.MaaDesignTokens
import kotlinx.coroutines.flow.Flow

/** Compose in the overlay window itself. An Activity dialog is not visible over the game. */
@Composable
internal fun TaskOverlayReview(
    effects: Flow<SessionEffect>,
    enabled: Boolean,
    onIntent: (SessionIntent) -> Unit,
    content: @Composable () -> Unit,
) {
    var pending by remember { mutableStateOf<SessionEffect.ConfirmStart?>(null) }
    LaunchedEffect(effects) {
        effects.collect { event ->
            if (event is SessionEffect.ConfirmStart) pending = event.takeIf { it.surface == TaskSurface.Overlay }
            if (event is SessionEffect.ShowRunLog) pending = null
        }
    }
    val item = pending
    if (item == null) {
        content()
        return
    }
    Surface(modifier = Modifier.fillMaxSize(), shape = MaterialTheme.shapes.medium) {
        Column(
            modifier = Modifier.fillMaxSize().padding(MaaDesignTokens.Overlay.pad),
            verticalArrangement = Arrangement.spacedBy(MaaDesignTokens.Overlay.gap),
        ) {
            Text("核对本次任务", style = MaterialTheme.typography.titleSmall)
            Text(
                item.prompt.asString(),
                modifier = Modifier.weight(1f).verticalScroll(rememberScrollState()),
                style = MaterialTheme.typography.bodyMedium,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(MaaDesignTokens.Overlay.gap)) {
                OverlayBarButton(onClick = { pending = null }, modifier = Modifier.weight(1f)) {
                    Text("取消")
                }
                OverlayBarButton(
                    onClick = {
                        pending = null
                        onIntent(SessionIntent.Start(TaskSurface.Overlay, item.acknowledged, item.startFromInstanceId))
                    },
                    enabled = enabled,
                    filled = true,
                    modifier = Modifier.weight(2f),
                ) { Text("确认本次授权并启动") }
            }
        }
    }
}
