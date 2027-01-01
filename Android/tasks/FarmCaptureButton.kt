package com.aliothmoon.maafw.ui.options

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import com.aliothmoon.maafw.constant.AppFiles
import com.aliothmoon.maafw.constant.AppPaths
import com.aliothmoon.maafw.project.FarmCapture
import java.io.File
import kotlinx.coroutines.*

@Composable
internal fun FarmCaptureButton(value: String, enabled: Boolean, onImported: (String) -> Unit) {
    val context = LocalContext.current.applicationContext
    val scope = rememberCoroutineScope()
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf(false) }
    val choose = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) scope.launch {
            busy = true
            error = false
            try {
                val key = withContext(Dispatchers.IO) {
                    requireNotNull(context.contentResolver.openInputStream(uri)).use {
                        FarmCapture.save(it, File(AppPaths.ROOT, AppFiles.PI_DIR))
                    }
                }
                onImported(key)
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                error = true
            } finally {
                busy = false
            }
        }
    }
    Column {
        Text(if (busy) "正在读取登录快照…" else if (value == "local") "使用本机已核验的同账号 BOX"
             else "已选登录快照 · " + value.take(8) + "，出击前核对好友 ID")
        TextButton(enabled = enabled && !busy, onClick = { choose.launch(arrayOf("*/*")) }) {
            Text("导入国服登录抓包 JSON")
        }
        if (value != "local") {
            TextButton(enabled = enabled && !busy, onClick = { onImported("local"); error = false }) {
                Text("改用本机已核验的 BOX")
            }
        }
        if (error) Text("未更改选择。请导入 64 MiB 以内、含好友 ID 和御主礼装的完整国服登录 JSON。")
        Text("只在本机保留配队所需的练度、持有清单和账号核验摘要。")
    }
}
