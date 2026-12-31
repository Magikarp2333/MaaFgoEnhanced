package com.aliothmoon.maafw.ui.settings

import android.content.Context
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.aliothmoon.maafw.i18n.uiTextFromProject
import com.aliothmoon.maafw.settings.search.SettingLocation
import com.aliothmoon.maafw.settings.search.SettingSearchEntry
import com.aliothmoon.maafw.theme.MaaIcons
import com.aliothmoon.maafw.ui.components.MaaButton
import com.aliothmoon.maafw.ui.components.MaaSettingNavRow
import com.aliothmoon.maafw.ui.components.MaaSettingsSection
import com.aliothmoon.maafw.ui.settings.search.SettingSearchTarget
import com.aliothmoon.maafw.ui.settings.search.sectionRevealToken
import java.io.File
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

private const val BOX = "BOX 与养成规划"
private const val BOX_ANCHOR = "maafgo.growth"

internal val growthSearchEntry = SettingSearchEntry(
    title = uiTextFromProject(BOX),
    location = SettingLocation.Section(BOX_ANCHOR, uiTextFromProject("日常养成")),
    anchor = BOX_ANCHOR,
    keywords = uiTextFromProject("Chaldea 导入 备份 从者 礼装 再临 技能 圣杯 追加 素材 库存 缺口 QP"),
)

@Composable
internal fun GrowthSection() {
    var open by rememberSaveable { mutableStateOf(false) }
    MaaSettingsSection(title = BOX, revealToken = sectionRevealToken(BOX_ANCHOR)) {
        SettingSearchTarget(BOX_ANCHOR) {
            MaaSettingNavRow(
                title = "导入 BOX · 管理养成目标", icon = MaaIcons.History, enabled = true,
                description = "从 Chaldea 备份或空白档开始，查看素材缺口与推荐关卡。",
                onClick = { open = true },
            )
        }
    }
    if (open) GrowthDialog { open = false }
}

private enum class Page { PROFILES, BOX, MATERIALS }

private class GrowthScreen(private val context: Context, private val scope: CoroutineScope) {
    private val store = GrowthStore(File(context.noBackupFilesDir, "growth"))
    var catalog by mutableStateOf<GrowthCatalog?>(null)
    var profiles by mutableStateOf<List<Pair<UUID, String>>>(emptyList())
    var plan by mutableStateOf<GrowthPlan?>(null)
    var page by mutableStateOf(Page.PROFILES)
    var backup by mutableStateOf<GrowthBackup?>(null)
    var editor by mutableStateOf<GrowthRow?>(null)
    var error by mutableStateOf("")
    var busy by mutableStateOf(false)

    // Parse, sum and write off the UI thread. Do not log or display exceptions containing backup text.
    fun <T> work(message: String, action: () -> T, success: (T) -> Unit) {
        if (busy) return
        busy = true
        error = ""
        scope.launch {
            try {
                success(withContext(Dispatchers.IO) { action() })
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                error = message
            } finally {
                busy = false
            }
        }
    }

    fun open() = work("无法读取本地规划，请检查安装包和存储。", {
        val db = context.assets.open("laplace/growth_cn.json").bufferedReader().use {
            GrowthCatalog(JSONObject(it.readText()))
        }
        val list = store.profiles()
        Triple(db, list, list.firstOrNull()?.let { store.load(it.first, db) })
    }) { (db, list, active) ->
        catalog = db
        profiles = list
        plan = active
        if (active != null) page = Page.BOX
    }

    fun read(uri: Uri) = work("无法读取国服档。请选择 Chaldea 的 userdata.json（≤16 MB）或含它的 ZIP（≤32 MB）。", {
        context.contentResolver.openInputStream(uri)!!.use { GrowthBackup.read(it) }
    }) { backup = it }

    fun select(id: UUID) = work("无法打开此规划。", { store.load(id, checkNotNull(catalog)) }) {
        plan = it
        page = Page.BOX
    }

    fun save(value: GrowthPlan, destination: Page = Page.BOX) =
        work("保存失败，请检查剩余空间后重试。", { store.save(value) }) {
            plan = value
            profiles = listOf(value.id to value.label) + profiles.filterNot { it.first == value.id }
            backup = null
            editor = null
            page = destination
        }

    fun delete(id: UUID) = work("删除失败。", { store.delete(id) }) {
        profiles = profiles.filterNot { it.first == id }
        if (id == plan?.id) plan = null
    }
}

@Composable
private fun GrowthDialog(close: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val screen = remember { GrowthScreen(context, scope) }
    LaunchedEffect(screen) { screen.open() }
    var pending by remember { mutableStateOf<Uri?>(null) }
    val choose = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        pending = uri
    }
    LaunchedEffect(pending, screen.busy) {
        // The activity can be recreated by the system picker while loading the catalog.
        if (!screen.busy && screen.catalog != null) pending?.let {
            pending = null
            screen.read(it)
        }
    }
    val editor = screen.editor
    val backup = screen.backup
    val plan = screen.plan
    val db = screen.catalog
    fun back() {
        if (screen.busy) return
        screen.error = ""
        when {
            editor != null -> screen.editor = null
            backup != null -> screen.backup = null
            else -> close()
        }
    }
    Dialog(onDismissRequest = ::back, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(
            modifier = Modifier.widthIn(max = 640.dp).fillMaxWidth().fillMaxHeight(.94f).imePadding(),
            shape = MaterialTheme.shapes.extraLarge,
        ) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(when {
                            editor != null -> "编辑养成目标"
                            backup != null -> "预览 Chaldea 备份"
                            else -> BOX
                        }, style = MaterialTheme.typography.titleLarge)
                        if (plan != null && backup == null) {
                            Text(plan.label, maxLines = 1, style = MaterialTheme.typography.labelLarge)
                        }
                    }
                    TextButton(onClick = ::back, enabled = !screen.busy) {
                        Text(if (editor != null || backup != null) "取消" else "关闭")
                    }
                }
                if (screen.error.isNotEmpty()) Text(screen.error, color = MaterialTheme.colorScheme.error)
                if (screen.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                when {
                    db == null -> if (!screen.busy) TextButton(onClick = screen::open) { Text("重试") }
                    backup != null -> PreviewPanel(screen, db, backup)
                    plan != null && editor != null -> EditPanel(screen, db, plan, editor)
                    else -> {
                        if (plan != null) {
                            Choices(listOf("规划档", "BOX", "素材缺口"), screen.page.ordinal) {
                                screen.page = Page.entries[it]
                                screen.error = ""
                            }
                        }
                        if (plan == null || screen.page == Page.PROFILES) {
                            ProfilesPanel(screen) { choose.launch(arrayOf("*/*")) }
                        } else if (screen.page == Page.BOX) {
                            BoxPanel(screen, db, plan)
                        } else MaterialsPanel(screen, db, plan)
                    }
                }
            }
        }
    }
}

@Composable
private fun Choices(labels: List<String>, selected: Int, onChange: (Int) -> Unit) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceEvenly) {
        labels.forEachIndexed { i, label ->
            if (selected == i) FilledTonalButton(onClick = { }) { Text(label) }
            else TextButton(onClick = { onChange(i) }) { Text(label) }
        }
    }
}

@Composable
private fun ProfilesPanel(screen: GrowthScreen, importFile: () -> Unit) {
    val active = screen.plan
    var action by remember(active?.id) { mutableStateOf("") }
    var name by remember { mutableStateOf("") }
    var deleting by remember { mutableStateOf<UUID?>(null) }
    LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item {
            MaaButton(importFile, Modifier.fillMaxWidth(), enabled = !screen.busy) { Text("导入 Chaldea 备份") }
            Text("请选择 userdata.json 或包含它的 ZIP。只读取国服档，确认后另存为本地规划。不会变更游戏账号、已核验的 BOX 或自动化任务。")
            Row {
                TextButton(onClick = { action = "新建"; name = "" }) { Text("新建空白规划") }
                if (active != null) {
                    TextButton(onClick = { action = "复制"; name = active.label.take(32) + " 副本" }) { Text("复制当前") }
                    TextButton(onClick = { action = "改名"; name = active.label }) { Text("改名") }
                }
            }
            if (action.isNotEmpty()) {
                PlanName(name) { name = it }
                val duplicate = screen.profiles.any { it.second == name.trim() }
                if (duplicate) Text("已有同名规划，请使用其他名称。")
                Row {
                    MaaButton(onClick = {
                        val label = name.trim()
                        screen.save(when {
                            active == null || action == "新建" -> GrowthPlan(label)
                            action == "复制" -> active.copy(id = UUID.randomUUID(), label = label)
                            else -> active.copy(label = label)
                        })
                    }, enabled = !screen.busy && name.isNotBlank() && !duplicate) { Text("确认$action") }
                    TextButton(onClick = { action = "" }) { Text("取消") }
                }
            }
            if (screen.profiles.isNotEmpty()) Text("本机规划", style = MaterialTheme.typography.titleMedium)
        }
        items(screen.profiles, key = { it.first.toString() }) { (id, title) ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                TextButton(onClick = { screen.select(id) }, modifier = Modifier.weight(1f), enabled = !screen.busy) {
                    Text(if (screen.plan?.id == id) "当前 · $title" else title)
                }
                if (deleting == id) {
                    TextButton(onClick = { deleting = null }) { Text("取消") }
                    TextButton(onClick = { screen.delete(id) }, enabled = !screen.busy) {
                        Text("确认删除", color = MaterialTheme.colorScheme.error)
                    }
                } else TextButton(onClick = { deleting = id }) { Text("删除") }
            }
        }
    }
}

@Composable
private fun PlanName(name: String, change: (String) -> Unit) {
    OutlinedTextField(name, { change(it.take(36)) }, Modifier.fillMaxWidth(),
        singleLine = true, label = { Text("本机规划名称") })
}

@Composable
private fun Picker(label: String, choices: List<String>, selected: Int, onChange: (Int) -> Unit) {
    var expanded by remember { mutableStateOf(false) }
    Box {
        FilledTonalButton(onClick = { expanded = true }) { Text("$label${choices[selected]} ▾") }
        DropdownMenu(expanded, onDismissRequest = { expanded = false }, modifier = Modifier.heightIn(max = 300.dp)) {
            choices.forEachIndexed { index, title ->
                DropdownMenuItem(text = { Text(title) }, onClick = {
                    expanded = false
                    onChange(index)
                })
            }
        }
    }
}

@Composable
private fun PreviewPanel(screen: GrowthScreen, db: GrowthCatalog, backup: GrowthBackup) {
    var account by remember(backup) { mutableStateOf(backup.selected) }
    val source = backup.accounts[account]
    var selection by remember(source) { mutableStateOf(source.selected) }
    var preview by remember(source, selection) { mutableStateOf<GrowthPreview?>(null) }
    LaunchedEffect(source, selection) {
        try {
            preview = withContext(Dispatchers.Default) { source.preview(db, selection) }
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            screen.error = "该档数据无效，请选择其他国服档或重新导出备份。"
        }
    }
    var label by remember(preview?.plan?.id) {
        val name = preview?.plan?.label.orEmpty()
        val used = screen.profiles.map { it.second }.toSet()
        val title = generateSequence(1) { it + 1 }.map {
            if (it == 1) name else "$name ($it)"
        }.first { it !in used }
        mutableStateOf(title)
    }
    LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            Picker("", backup.accounts.map { it.title }, account) { screen.error = ""; account = it }
            Picker("", source.titles, selection) { screen.error = ""; selection = it }
        }
        preview?.let { result ->
            val plan = result.plan
            item {
                Text("持有 ${plan.rows.size} 名 · 规划 ${plan.planned} 名")
                Text("概念礼装 ${plan.equips.size} 种 · 御主礼装 ${plan.mysticCodes.size} 种")
                Text("库存 ${plan.stock.size} 种 · QP ${plan.stock[1] ?: 0L}")
                if (result.skipped > 0) Text("将跳过国服目录以外的 ${result.skipped} 张卡。")
                PlanName(label) { label = it }
                val duplicate = screen.profiles.any { it.second == label.trim() }
                if (duplicate) Text("已有同名规划，请使用其他名称。")
                Text("只保存选中规划的养成数据，不保留备份原文。请核对 Chaldea 默认的宝具和芙芙值。")
                MaaButton(onClick = { screen.save(plan.copy(label = label.trim())) }, modifier = Modifier.fillMaxWidth(),
                    enabled = !screen.busy && label.isNotBlank() && !duplicate) { Text("确认导入为独立规划") }
            }
            items(plan.rows.values.sortedByDescending { it.planned }) { row ->
                Text(db.servants.getValue(row.no).title + if (row.planned) " · 已设目标" else "")
            }
        }
    }
}

@Composable
private fun BoxPanel(screen: GrowthScreen, db: GrowthCatalog, plan: GrowthPlan) {
    var tab by remember(plan.id) { mutableStateOf(0) }
    var query by remember(plan.id) { mutableStateOf("") }
    val filter = query.trim()
    LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item {
            Choices(listOf("持有", "目标", "添加", "礼装"), tab) { tab = it; query = "" }
            OutlinedTextField(query, { query = it }, Modifier.fillMaxWidth(), singleLine = true,
                label = { Text(if (tab == 3) "礼装名或编号" else "从者名或图鉴编号") })
        }
        item {
            Text("持有 ${plan.rows.size} 名 · 规划 ${plan.planned} 名 · 礼装 ${plan.equips.size} 种",
                style = MaterialTheme.typography.labelLarge)
        }
        if (tab == 3) {
            val codes = plan.mysticCodes.map { (id, level) ->
                "#$id ${db.mysticNames.optString(id.toString())} · Lv.$level"
            }.filter { it.contains(filter, true) }
            val cards = plan.equips.map { card ->
                "#${card.no} ${db.equipNames.optString(card.no.toString())} · Lv.${card.level} · " +
                    if (card.limit == 4) "满破" else "突破 ${card.limit}"
            }.filter { it.contains(filter, true) }
            if (codes.isNotEmpty()) {
                item { Text("御主礼装", style = MaterialTheme.typography.titleMedium) }
                items(codes) { Text(it) }
            }
            if (cards.isNotEmpty()) {
                item { Text("概念礼装", style = MaterialTheme.typography.titleMedium) }
                items(cards) { Text(it) }
            }
            if (codes.isEmpty() && cards.isEmpty()) item { Text("没有匹配的已持有礼装。") }
        } else if (tab == 2) {
            val choices = db.servants.values.filter {
                it.no !in plan.rows && it.title.contains(filter, ignoreCase = true)
            }
            if (choices.isEmpty()) item { Text("没有可添加的从者。") }
            items(choices, key = { it.no }) { servant ->
                TextButton(onClick = {
                    screen.editor = GrowthRow(servant.no, servant.no, servant.initial())
                }, enabled = !screen.busy) { Text("＋ ${servant.title}") }
            }
        } else {
            val rows = plan.rows.values.filter {
                (tab == 0 || it.planned) && db.servants.getValue(it.no).title.contains(filter, ignoreCase = true)
            }.sortedBy { it.no }
            if (rows.isEmpty()) item {
                Text(when {
                    plan.rows.isEmpty() -> "从「添加」选一名从者，填写当前进度与目标。"
                    tab == 1 && filter.isEmpty() -> "暂无待完成的目标。点「持有」即可编辑。"
                    else -> "没有匹配的从者。"
                })
            }
            items(rows, key = { it.id }) { row ->
                val servant = db.servants.getValue(row.no)
                Card(onClick = { screen.editor = row }, enabled = !screen.busy, modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(12.dp)) {
                        Text(servant.title + if (row.id == row.no) "" else " · 副本 ${row.id % 100}",
                            style = MaterialTheme.typography.titleMedium)
                        Text("宝具 ${row.np} · 羁绊 ${row.bond}")
                        Text("当前  ${summary(row.current)}")
                        if (row.planned) {
                            Text("目标  ${summary(row.target)}", color = MaterialTheme.colorScheme.primary)
                            val extras = servant.fieldsFor(row.id).drop(9).filter { row.target[it.key] != row.current[it.key] }
                            if (extras.isNotEmpty()) Text(extras.joinToString("、") { it.label })
                        }
                    }
                }
            }
        }
    }
}

private fun summary(levels: Map<String, Int>): String {
    val skills = (1..3).joinToString("/") { levels.getValue("skill$it").toString() }
    val append = (1..5).joinToString("/") { levels.getValue("append$it").toString() }
    return "再临 ${levels["ascension"]}  技能 $skills\n追加 $append"
}

@Composable
private fun EditPanel(screen: GrowthScreen, db: GrowthCatalog, plan: GrowthPlan, row: GrowthRow) {
    val servant = db.servants.getValue(row.no)
    val fields = servant.fieldsFor(row.id)
    var current by remember(row) { mutableStateOf(row.current) }
    var target by remember(row) { mutableStateOf(row.target) }
    var removing by remember(row) { mutableStateOf(false) }
    var np by remember(row) { mutableStateOf(row.np) }
    var bond by remember(row) { mutableStateOf(row.bond) }
    val draft = row.copy(current = current, target = target, np = np, bond = bond)
    val costs = remember(draft) { plan.copy(rows = mapOf(row.id to draft)).requirements(db) }
    Text(servant.title, style = MaterialTheme.typography.titleMedium)
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Text("需 ${costs.size} 种资源\nQP ${costs[1] ?: 0L}", Modifier.weight(1f))
        MaaButton(onClick = {
            screen.save(plan.copy(rows = plan.rows + (row.id to draft)))
        }, enabled = !screen.busy) { Text("保存目标") }
    }
    LazyColumn(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        item {
            Row {
                Picker("宝具 ", (1..5).map { it.toString() }, np - 1) { np = it + 1 }
                Picker("羁绊 ", (0..16).map { it.toString() }, bond) { bond = it }
            }
            Row {
                TextButton(onClick = {
                    target = target + fields.take(4).associate { it.key to it.max }
                }) { Text("满再临和主动技能") }
                TextButton(onClick = { target = current }) { Text("清空目标") }
            }
            Text("追加 0 为未解锁，灵衣 1 为已开放。芙芙按使用张数填写。", style = MaterialTheme.typography.bodySmall)
            if (row.id != row.no) Text("重复从者不重复计算追加解锁、羁绊上限和灵衣。")
            Row(Modifier.fillMaxWidth()) {
                Text("养成项目", Modifier.weight(1f))
                Text("当前", Modifier.weight(1f))
                Text("目标", Modifier.weight(1f))
            }
        }
        items(fields, key = { it.key }) { field ->
            val value = current.getValue(field.key)
            val aim = target.getValue(field.key)
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(field.label, Modifier.weight(1f))
                Box(Modifier.weight(1f)) {
                    Picker("", (field.min..field.max).map(field::display), value - field.min) {
                        val next = field.min + it
                        current = current + (field.key to next)
                        if (next > aim || value == aim) target = target + (field.key to next)
                    }
                }
                Box(Modifier.weight(1f)) {
                    Picker("", (value..field.max).map(field::display), aim - value) {
                        target = target + (field.key to value + it)
                    }
                }
            }
        }
        if (costs.isNotEmpty()) {
            item { Text("该从者合计", style = MaterialTheme.typography.titleMedium) }
            items(costs.keys.sorted()) { id -> Text("${db.items[id] ?: id} × ${costs[id]}") }
        }
        if (row.id in plan.rows) item {
            TextButton(onClick = {
                if (removing) screen.save(plan.copy(rows = plan.rows - row.id)) else removing = true
            }, enabled = !screen.busy) {
                Text(if (removing) "再次点击确认移除" else "从本机规划移除", color = MaterialTheme.colorScheme.error)
            }
        }
    }
}

@Composable
private fun MaterialsPanel(screen: GrowthScreen, db: GrowthCatalog, plan: GrowthPlan) {
    var tab by remember(plan.id) { mutableStateOf(0) }
    var query by remember(plan.id) { mutableStateOf("") }
    var editing by remember(plan.id) { mutableStateOf<Int?>(null) }
    var stock by remember(plan.id) { mutableStateOf("") }
    var costs by remember(plan) { mutableStateOf<Pair<Map<Int, Long>, List<GrowthRoute>>?>(null) }
    LaunchedEffect(plan) {
        costs = withContext(Dispatchers.Default) {
            val totals = plan.requirements(db)
            totals to db.routes(totals.mapValues { (id, n) -> plan.missing(id, n) })
        }
    }
    val (need, routes) = costs ?: return
    val missing = need.filter { (id, n) -> plan.missing(id, n) > 0 }
    val items = when (tab) { 0 -> missing; 1 -> need; else -> db.items }.keys
        .filter { "${db.items[it]} $it".contains(query.trim(), ignoreCase = true) }.sorted()
    LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item {
            Text("${plan.planned} 名从者 · 缺 ${missing.size} 种资源 · 需 ${need[1] ?: 0L} QP")
            Choices(listOf("缺口", "需求", "库存", "刷本"), tab) { tab = it; editing = null }
        }
        if (tab == 3) {
            item {
                if (routes.isEmpty()) Text("当前缺口没有可推荐的副本。")
                else {
                    Text("预计 ${routes.sumOf { it.runs }} 场 · ${routes.sumOf { it.ap }} AP")
                    Text("按 Chaldea 日服掉率样本估算，计入同关掉落的多种素材。只列有样本的缺口，实际掉落和开放时间以国服为准。",
                        style = MaterialTheme.typography.bodySmall)
                }
            }
            items(routes) { route ->
                Card(Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(12.dp)) {
                        Text(route.location, style = MaterialTheme.typography.titleMedium)
                        Text(route.materials)
                        Text("约 ${route.runs} 场 · ${route.ap} AP", color = MaterialTheme.colorScheme.primary)
                    }
                }
            }
            return@LazyColumn
        }
        item {
            OutlinedTextField(query, { query = it }, Modifier.fillMaxWidth(), singleLine = true,
                label = { Text("素材名或编号") })
            if (items.isEmpty()) Text(when {
                query.isNotBlank() -> "没有匹配的素材。"
                need.isEmpty() -> "尚未设定养成目标。"
                else -> "库存可覆盖全部目标。"
            })
        }
        items(items, key = { it }) { id ->
            val owned = plan.stock[id] ?: 0L
            val count = need[id] ?: 0L
            val short = plan.missing(id, count)
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(12.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(db.items[id] ?: "#$id", Modifier.weight(1f), style = MaterialTheme.typography.titleMedium)
                        TextButton(onClick = { editing = if (editing == id) null else id; stock = owned.toString() }) {
                            Text(if (editing == id) "取消" else "调整库存")
                        }
                    }
                    Text("需求 $count　库存 $owned")
                    if (short > 0) {
                        Text("缺少 $short", color = MaterialTheme.colorScheme.error)
                    }
                    if (editing == id) {
                        val value = stock.toLongOrNull()?.takeIf { it in 0..MAX_GROWTH_STOCK }
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            OutlinedTextField(stock, { text ->
                                if (text.length <= 12 && text.all { it in '0'..'9' }) stock = text
                            }, Modifier.weight(1f), singleLine = true, label = { Text("现有数量") },
                                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
                            MaaButton(onClick = {
                                if (value != null) {
                                    screen.save(plan.copy(stock = plan.stock + (id to value)), Page.MATERIALS)
                                    editing = null
                                }
                            }, enabled = !screen.busy && value != null) { Text("保存") }
                        }
                    }
                }
            }
        }
    }
}
