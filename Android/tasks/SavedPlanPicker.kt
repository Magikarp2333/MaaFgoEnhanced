package com.aliothmoon.maafw.ui.options

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.aliothmoon.maafw.constant.AppFiles
import com.aliothmoon.maafw.constant.AppPaths
import com.aliothmoon.maafw.overlay.OverlayBarButton
import com.aliothmoon.maafw.overlay.OverlayField
import com.aliothmoon.maafw.project.SavedPlan
import com.aliothmoon.maafw.project.SavedPlanLibrary
import com.aliothmoon.maafw.project.SavedPlans
import com.aliothmoon.maafw.ui.components.MaaButton
import com.aliothmoon.maafw.ui.components.MaaOutlinedButton
import com.aliothmoon.maafw.ui.components.maaClickable
import java.io.File
import kotlinx.coroutines.*

@Composable
private fun PlanButton(
    text: String, overlay: Boolean, modifier: Modifier, enabled: Boolean = true,
    filled: Boolean = false, onClick: () -> Unit,
) {
    if (overlay) {
        OverlayBarButton(onClick, modifier, enabled, filled) {
            Text(text, maxLines = 1, style = MaterialTheme.typography.labelSmall)
        }
    } else if (filled) {
        MaaButton(onClick, modifier, enabled, contentPadding = PaddingValues(6.dp)) { Text(text) }
    } else {
        MaaOutlinedButton(onClick, modifier, enabled, contentPadding = PaddingValues(6.dp)) { Text(text) }
    }
}

/** Keep the picker in the task panel. Activity dialogs cannot be used over the game. */
@Composable
internal fun SavedPlanPicker(
    value: String, enabled: Boolean, grandOnly: Boolean, overlay: Boolean, onSelected: (String) -> Unit,
) {
    var open by remember(value, enabled, grandOnly) { mutableStateOf(false) }
    val focus = LocalFocusManager.current
    if (!open) {
        PlanButton(if (grandOnly) "选择本机冠位方案" else "选择本机方案", overlay, Modifier.fillMaxWidth(), enabled) {
            focus.clearFocus()
            open = true
        }
        return
    }

    val library = remember { SavedPlanLibrary(File(AppPaths.ROOT, AppFiles.PI_DIR)) }
    var loaded by remember { mutableStateOf<SavedPlans?>(null) }
    var query by remember { mutableStateOf("") }
    var preview by remember { mutableStateOf<SavedPlan?>(null) }
    var notice by remember { mutableStateOf("") }
    var reload by remember { mutableStateOf(0) }
    var checking by remember { mutableStateOf(false) }
    val select by rememberUpdatedState(onSelected)
    val style = if (overlay) MaterialTheme.typography.labelSmall else MaterialTheme.typography.bodySmall
    val gap = Arrangement.spacedBy(4.dp)
    val viewport = Modifier.fillMaxWidth().heightIn(max = if (overlay) 140.dp else 300.dp)

    LaunchedEffect(reload) {
        try {
            loaded = withContext(Dispatchers.IO) { library.load(value, grandOnly) }
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            notice = "无法读取方案目录，请关闭后重试。"
        }
    }
    val plan = preview
    if (checking && plan != null) {
        LaunchedEffect(plan) {
            val unchanged = withContext(Dispatchers.IO) { library.unchanged(plan) }
            if (!open || !checking) return@LaunchedEffect
            checking = false
            if (unchanged) {
                open = false
                select(plan.fileName)
            } else {
                notice = "文件已变更或移除。请重新核对，原选择保留。"
                preview = null
                loaded = null
                reload++
            }
        }
    }

    // Keep the controls outside both bounded lists, including on short landscape screens.
    Row(Modifier.fillMaxWidth(), horizontalArrangement = gap) {
        PlanButton("取消", overlay, Modifier.weight(1f)) {
            checking = false
            focus.clearFocus()
            open = false
        }
        if (plan != null) {
            PlanButton("返回", overlay, Modifier.weight(1f), enabled = !checking) { preview = null }
            PlanButton(if (checking) "核对中" else "选用", overlay, Modifier.weight(1f), !checking, true) {
                checking = true
            }
        } else if (query.isNotEmpty()) {
            PlanButton("清空搜索", overlay, Modifier.weight(1f)) { query = "" }
        }
    }
    if (notice.isNotEmpty()) Text(notice, style = style, color = MaterialTheme.colorScheme.error)
    if (plan != null) {
        LazyColumn(viewport, verticalArrangement = gap) {
            item { Text(plan.title + " · " + plan.mode, style = style, color = MaterialTheme.colorScheme.primary) }
            items(plan.details) { Text(it, style = style) }
            item { Text(plan.fileName, style = style, color = MaterialTheme.colorScheme.onSurfaceVariant) }
        }
        return
    }

    val index = loaded
    if (index == null) {
        if (notice.isEmpty()) Text("正在读取本机方案…", style = style)
        return
    }
    if (index.skipped > 0) Text("已略过 " + index.skipped + " 个无法读取的方案", style = style)
    if (index.plans.isEmpty()) {
        Text(if (grandOnly) "请先在应用内导入桌面导出的安卓冠位 JSON。"
            else "请先在应用内从图片或 JSON 导入战斗方案。", style = style)
        return
    }
    val hint = "搜方案、从者或礼装，空格组合"
    if (overlay) {
        OverlayField(query, { query = it }, Modifier.fillMaxWidth(), hint, onDone = { focus.clearFocus() })
    } else {
        OutlinedTextField(query, { query = it }, Modifier.fillMaxWidth(), label = { Text(hint) }, singleLine = true)
    }
    val matches = remember(index, query) { index.matching(query) }
    if (matches.isEmpty()) Text("没有匹配的方案，请换个关键词。", style = style)
    key(query) {
        LazyColumn(viewport, verticalArrangement = gap) {
            items(matches, key = { it.fileName }) { item ->
                Column(Modifier.fillMaxWidth().maaClickable {
                    focus.clearFocus()
                    notice = ""
                    preview = item
                }.padding(vertical = 5.dp)) {
                    val label = if (item.current) "当前 · " else ""
                    Text(label + item.title + " · " + item.mode, style = style, color = MaterialTheme.colorScheme.primary,
                        maxLines = 2, overflow = TextOverflow.Ellipsis)
                    Text(item.front, style = style, maxLines = 2, overflow = TextOverflow.Ellipsis)
                }
            }
        }
    }
}
