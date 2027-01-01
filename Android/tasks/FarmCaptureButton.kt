package com.aliothmoon.maafw.ui.options

import android.content.Intent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import com.aliothmoon.maafw.MainActivity
import com.aliothmoon.maafw.constant.AppFiles
import com.aliothmoon.maafw.constant.AppPaths
import com.aliothmoon.maafw.overlay.OverlayBarButton
import com.aliothmoon.maafw.project.FarmCapture
import java.io.File
import kotlinx.coroutines.*

/** A floating window has no ActivityResultRegistry. Keep the system picker on the app side. */
@Composable
internal fun FarmCaptureButton(value: String, enabled: Boolean, overlay: Boolean, onImported: (String) -> Unit) {
    val pi = remember { File(AppPaths.ROOT, AppFiles.PI_DIR) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf(false) }
    var refresh by remember { mutableStateOf(0) }
    var label by remember(value, refresh) { mutableStateOf<String?>(null) }
    val style = if (overlay) MaterialTheme.typography.labelSmall else MaterialTheme.typography.bodySmall
    val update by rememberUpdatedState(onImported)
    if (value != "local") LaunchedEffect(value, refresh) {
        label = try {
            withContext(Dispatchers.IO) { FarmCapture.readVerified(pi, value).label }
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            "快照不可用，请在应用内重新导入，或改用本机 BOX。"
        }
    }
    Column {
        Text(when {
            busy -> "正在导入登录快照…"
            value == "local" -> "本机 BOX · 启动时核对账号"
            else -> label ?: "正在核对登录快照…"
        }, style = style)
        if (overlay) {
            val context = LocalContext.current
            OverlayBarButton(enabled = enabled, onClick = {
                error = runCatching {
                    context.startActivity(Intent(context, MainActivity::class.java).apply {
                        flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_REORDER_TO_FRONT
                    })
                }.isFailure
            }) { Text("返回主应用", style = style) }
            Text(if (error) "无法切换，请手动打开主应用。" else "回到同一任务，点「导入国服登录抓包 JSON」更换快照。", style = style)
        } else {
            val context = LocalContext.current.applicationContext
            val scope = rememberCoroutineScope()
            val choose = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
                if (uri != null) scope.launch {
                    busy = true
                    error = false
                    try {
                        val key = withContext(Dispatchers.IO) {
                            requireNotNull(context.contentResolver.openInputStream(uri)).use { FarmCapture.save(it, pi) }
                        }
                        refresh++
                        update(key)
                    } catch (e: CancellationException) {
                        throw e
                    } catch (_: Exception) {
                        error = true
                    } finally {
                        busy = false
                    }
                }
            }
            TextButton(enabled = enabled && !busy, onClick = { choose.launch(arrayOf("*/*")) }) {
                Text("导入国服登录抓包 JSON")
            }
            if (error) Text("原选择保留。请导入 64 MiB 以内、含好友 ID 和御主礼装的完整国服登录 JSON。", style = style)
            Text("只在本机保留配队所需的练度、持有清单、御主等级、COST 和账号核验摘要。", style = style)
        }
        if (value != "local") {
            val useLocal: () -> Unit = { update("local"); error = false }
            if (overlay) {
                OverlayBarButton(enabled = enabled, onClick = useLocal) { Text("改用本机 BOX", style = style) }
            } else {
                TextButton(enabled = enabled && !busy, onClick = useLocal) { Text("改用本机 BOX") }
            }
        }
    }
}
