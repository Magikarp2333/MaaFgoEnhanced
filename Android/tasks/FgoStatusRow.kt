package com.aliothmoon.maafw.ui.tasks

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import com.aliothmoon.maafw.domain.BackgroundGame
import com.aliothmoon.maafw.domain.FgoStatus
import com.aliothmoon.maafw.domain.fgoPackage
import com.aliothmoon.maafw.privileged.PrivilegedServicePort
import com.aliothmoon.maafw.privileged.callWithTimeout
import com.aliothmoon.maafw.session.SessionUiState
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import org.koin.compose.koinInject
import kotlin.time.Duration.Companion.seconds

internal suspend fun PrivilegedServicePort.readFgoStatus(game: BackgroundGame): FgoStatus {
    val pkg = game.fgoPackage ?: return FgoStatus.Unknown
    return FgoStatus.decode(callWithTimeout(3.seconds) { it.probeFgoStatus(pkg) })
}

/** Probe only while the user is looking at this panel. Switching channels drops the old reading. */
@Composable
internal fun FgoStatusRow(
    state: SessionUiState,
    game: BackgroundGame?,
    service: PrivilegedServicePort = koinInject(),
) {
    val pkg = game?.fgoPackage
    val hint = when {
        pkg == null -> "请在登录任务中选择 FGO 渠道"
        !state.remoteAccessGranted -> "请在首页授予 ${state.remoteAccess.configuredBackend.display} 权限"
        !state.privilegedServiceConnected -> "请在首页连接特权服务"
        state.openingGame -> "正在启动游戏…"
        else -> null
    }
    val owner = LocalLifecycleOwner.current
    var refresh by remember { mutableIntStateOf(0) }
    key(game, hint, owner, refresh) {
        val status by produceState<FgoStatus?>(null) {
            if (hint != null || game == null) return@produceState
            owner.lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
                value = null
                while (isActive) {
                    value = service.readFgoStatus(game)
                    delay(5_000)
                }
            }
        }
        val message = hint ?: when (status) {
            null -> "正在检测…"
            FgoStatus.Unknown -> "无法确认运行状态"
            FgoStatus.Missing -> "未找到游戏，请核对渠道"
            FgoStatus.Stopped -> "未运行"
            FgoStatus.Running -> "运行中，屏幕位置未知"
            FgoStatus.MainScreen -> "运行中 · 主屏可见"
            FgoStatus.VirtualScreen -> "运行中 · MaaFGO 虚拟屏"
            FgoStatus.OtherScreen -> "运行中 · 其他屏幕"
            FgoStatus.Background -> "运行中 · 后台进程"
        }
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("FGO · ${game?.label.orEmpty()}  $message", style = MaterialTheme.typography.bodyMedium)
                if (pkg != null) Text(pkg, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            if (hint == null) {
                TextButton(onClick = { refresh++ }, enabled = status != null) { Text("刷新") }
            }
        }
    }
}
