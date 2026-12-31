package com.aliothmoon.maafw.ui.settings

import android.content.Context
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import com.aliothmoon.maafw.i18n.uiTextFromProject
import com.aliothmoon.maafw.settings.search.SettingLocation
import com.aliothmoon.maafw.settings.search.SettingSearchEntry
import com.aliothmoon.maafw.theme.MaaIcons
import com.aliothmoon.maafw.ui.components.MaaSettingNavRow
import com.aliothmoon.maafw.ui.components.MaaSettingSwitchRow
import com.aliothmoon.maafw.ui.components.MaaSettingsSection
import com.aliothmoon.maafw.ui.settings.search.SettingSearchTarget
import com.aliothmoon.maafw.ui.settings.search.sectionRevealToken
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.embedding.engine.dart.DartExecutor
import io.flutter.plugin.common.MethodChannel
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.InputStream
import java.net.URL
import java.security.MessageDigest
import java.util.zip.CRC32
import java.util.zip.ZipFile
import javax.net.ssl.HttpsURLConnection
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.TimeoutCancellationException
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import org.json.JSONObject

// Pinned values come from the same verified source as the compiled library.
private const val REVISION = "@REVISION@"
private const val SOURCE_URL = "@SOURCE_URL@"
private const val SOURCE_SHA = "@SOURCE_SHA@"
private val SOURCE_SIZE = "@SOURCE_SIZE@".toInt()
private const val JOB_LIMIT = 16 * 1024 * 1024
private const val SECTION = "Chaldea · 本地回放"
private const val ANCHOR = "maafgo.laplace"

internal val laplaceSearchEntry = SettingSearchEntry(
    title = uiTextFromProject(SECTION),
    location = SettingLocation.Section(ANCHOR, uiTextFromProject("战斗模拟")),
    anchor = ANCHOR,
    keywords = uiTextFromProject("Laplace 验证本机引擎 自检 导入 JSON 导出 下载 自动更新 Chaldea 源码 ZIP"),
)

private fun InputStream.readBounded(limit: Int): ByteArray {
    val result = ByteArrayOutputStream()
    val block = ByteArray(64 * 1024)
    while (true) {
        val count = read(block)
        if (count < 0) break
        require(count <= limit - result.size())
        result.write(block, 0, count)
    }
    return result.toByteArray()
}

private fun fetchSource(url: String, limit: Int): ByteArray {
    val connection = URL(url).openConnection() as HttpsURLConnection
    try {
        connection.connectTimeout = 15_000
        connection.readTimeout = 45_000
        connection.instanceFollowRedirects = false
        connection.useCaches = false
        connection.setRequestProperty("User-Agent", "MaaFgoEnhanced-Android")
        connection.setRequestProperty("Accept-Encoding", "identity")
        check(connection.responseCode == 200)
        val size = connection.contentLength
        require(size == -1 || size in 1..limit)
        return connection.inputStream.use { it.readBounded(limit) }.also {
            require(size == -1 || size == it.size)
        }
    } finally {
        connection.disconnect()
    }
}

private fun ByteArray.sha256() =
    MessageDigest.getInstance("SHA-256").digest(this).joinToString("") { "%02x".format(it) }

private fun downloadSource() = fetchSource(SOURCE_URL, SOURCE_SIZE).also {
    require(it.size == SOURCE_SIZE && it.sha256() == SOURCE_SHA)
}

// Only the APK supplies executable code. Release ZIPs are kept intact for export.
private const val REPO = "https://api.github.com/repos/chaldea-center/chaldea"
private const val ARCHIVE_LIMIT = 16 * 1024 * 1024
private const val CHECK_INTERVAL = 86_400_000L
private const val FIRST_TAG = "v2.6.3"
private const val FIRST_COMMIT = "d6bb511e59ece9e8140358c4f5615099138f142b"
private const val FIRST_DIGEST = "4dbb1d5a9b677bf65abff7f5932ca95667163f3420f8f74871e54301af3ae531"

private fun version(tag: String): List<Int> {
    require(Regex("""v(0|[1-9]\d{0,8})(\.(0|[1-9]\d{0,8})){2}""").matches(tag))
    return tag.drop(1).split('.').map { it.toInt() }
}

private data class SourceCopy(val tag: String, val commit: String, val digest: String) {
    init {
        version(tag)
        require(Regex("[a-f0-9]{40}").matches(commit) && Regex("[a-f0-9]{64}").matches(digest))
        if (tag == FIRST_TAG) require(commit == FIRST_COMMIT && digest == FIRST_DIGEST)
    }

    fun file(root: File) = File(root, "chaldea-$commit.zip")
    fun read(root: File) = file(root).inputStream().use { it.readBounded(ARCHIVE_LIMIT) }.also {
        require(it.sha256() == digest)
    }
}

private fun verifyArchive(path: File, copy: SourceCopy) {
    val prefix = "chaldea-${copy.commit}/"
    val required = mutableSetOf("pubspec.yaml", "LICENSE", "lib/main.dart", "lib/app/battle/models/battle.dart")
    ZipFile(path).use { zip ->
        require(zip.comment == copy.commit && zip.size() in 1..30_000)
        val seen = mutableSetOf<String>()
        val block = ByteArray(65536)
        var budget = 128 * 1024 * 1024
        for (entry in zip.entries()) {
            val name = entry.name
            require(name.startsWith(prefix) && '\\' !in name && ".." !in name.split('/') && seen.add(name))
            if (entry.isDirectory) continue
            if (required.remove(name.removePrefix(prefix))) require(entry.size > 0)
            val crc = CRC32()
            zip.getInputStream(entry).use { input ->
                while (true) {
                    val count = input.read(block)
                    if (count < 0) break
                    budget -= count
                    require(budget >= 0)
                    crc.update(block, 0, count)
                }
            }
            require(crc.value == entry.crc)
        }
        require(required.isEmpty())
    }
}

private fun savedCopy(root: File): SourceCopy? {
    val file = File(root, "current.json")
    if (!file.exists()) return null
    val data = JSONObject(file.inputStream().use { it.readBounded(1024) }.decodeToString())
    return SourceCopy(data.getString("tag"), data.getString("commit"), data.getString("digest"))
}

@Synchronized
private fun updateSource(root: File, fetch: (String, Int) -> ByteArray = ::fetchSource): SourceCopy {
    val old = savedCopy(root)
    val release = JSONObject(fetch("$REPO/releases/latest", 1024 * 1024).decodeToString())
    require(release.opt("draft") == false && release.opt("prerelease") == false)
    val tag = release.getString("tag_name")
    val change = version(tag).zip(version(old?.tag ?: FIRST_TAG)).firstOrNull { (a, b) -> a != b }
    require(change == null || change.first > change.second)
    val commit = JSONObject(fetch("$REPO/commits/$tag", 2 * 1024 * 1024).decodeToString()).getString("sha")
    require(Regex("[a-f0-9]{40}").matches(commit))
    require((tag == FIRST_TAG) == (commit == FIRST_COMMIT) && commit != REVISION)
    if (old?.tag == tag) {
        require(old.commit == commit)
        if (old.file(root).isFile && runCatching { old.read(root) }.isSuccess) return old
    } else {
        require(old?.commit != commit)
    }
    val bytes = fetch("https://codeload.github.com/chaldea-center/chaldea/zip/$commit", ARCHIVE_LIMIT)
    val copy = SourceCopy(tag, commit, bytes.sha256())
    if (old?.commit == commit) require(copy.digest == old.digest)
    check(root.isDirectory || root.mkdirs())
    val archive = File.createTempFile("archive", ".tmp", root)
    try {
        archive.writeBytes(bytes)
        verifyArchive(archive, copy)
        val pointer = File.createTempFile("metadata", ".tmp", root)
        try {
            pointer.writeText(JSONObject().put("tag", tag).put("commit", commit).put("digest", copy.digest).toString())
            // Both renames stay on the app's private filesystem. Publish metadata last.
            check(archive.renameTo(copy.file(root)))
            check(pointer.renameTo(File(root, "current.json")))
            if (old != null && old.commit != commit) old.file(root).delete()
            return copy
        } finally {
            pointer.delete()
        }
    } finally {
        archive.delete()
    }
}

private suspend fun Context.writeDocument(uri: Uri, bytes: ByteArray) = withContext(Dispatchers.IO) {
    requireNotNull(contentResolver.openOutputStream(uri, "wt")).use { it.write(bytes) }
}

// Start and tear down the engine on the platform thread. A fresh isolate per
// request keeps the Chaldea database and previous player's job out of the next run.
private suspend fun runReplay(context: Context, job: ByteArray): String = withTimeout(120_000L) {
    val result = CompletableDeferred<String>()
    val engine = FlutterEngine(context, null, false)
    val channel = MethodChannel(engine.dartExecutor.binaryMessenger, "maafgo/laplace")
    try {
        channel.setMethodCallHandler { call, reply ->
            when (call.method) {
                "job" -> reply.success(job)
                "temporaryRoot" -> reply.success(context.cacheDir.absolutePath)
                "result" -> {
                    reply.success(null)
                    val body = call.arguments as? String
                    if (body == null) result.completeExceptionally(IllegalArgumentException())
                    else result.complete(body)
                }
                else -> reply.notImplemented()
            }
        }
        engine.dartExecutor.executeDartEntrypoint(DartExecutor.DartEntrypoint.createDefault())
        result.await()
    } finally {
        channel.setMethodCallHandler(null)
        engine.destroy()
    }
}

private fun probePassed(reply: JSONObject): Boolean =
    reply.opt("protocol") == 4 && reply.opt("mode") == "probe" && reply.opt("success") == true

private suspend fun verifyEngine(context: Context, name: String): String = try {
    val request = """{"request":{"protocol":4,"mode":"probe"}}""".toByteArray()
    val reply = JSONObject(runReplay(context, request))
    if (probePassed(reply)) "${name}验证通过。" else "${name}验证未通过，请核对安装包。"
} catch (_: TimeoutCancellationException) {
    "${name}验证超时，请重试。"
} catch (e: CancellationException) {
    throw e
} catch (_: LinkageError) {
    "${name}加载失败，请核对安装包架构。"
} catch (_: Exception) {
    "${name}验证失败，请重试。"
}

// downloadSource has already compared the archive with this exact SHA-256.
private fun matchesSource(metadata: JSONObject): Boolean =
    metadata.opt("revision") == REVISION && metadata.opt("sha256") == SOURCE_SHA &&
        metadata.opt("url") == SOURCE_URL && metadata.opt("protocol") == 4

private suspend fun verifySavedSource(context: Context): String {
    val matches = try {
        withContext(Dispatchers.IO) {
            context.assets.open("laplace/source.json").bufferedReader().use {
                matchesSource(JSONObject(it.readText()))
            }
        }
    } catch (e: CancellationException) {
        throw e
    } catch (_: Exception) {
        return "源码已保存，无法读取内置引擎版本，已跳过自检。"
    }
    if (!matches) return "源码已保存，内置引擎与源码版本不一致，已跳过自检。"
    return "源码已保存，" + verifyEngine(context, "随包编译的同版引擎")
}

private fun summary(text: String): String {
    val reply = JSONObject(text)
    if (reply.optBoolean("success")) {
        if (reply.optString("mode") == "probe") return "本机引擎验证通过"
        val steps = reply.optJSONObject("manual")?.optJSONArray("steps")?.length() ?: 0
        return "回放通过，共 $steps 波。可导出逐波结果。"
    }
    if (reply.has("missing_data")) return "缺少公开游戏数据，请导出结果查看缺项。"
    return "回放未通过，请核对协议、关卡与编队。可导出结果查看原因。"
}

@Composable
private fun SourceUpdates(context: Context) {
    val root = remember { File(context.noBackupFilesDir, "chaldea-source") }
    val prefs = remember { context.getSharedPreferences("laplace-source", Context.MODE_PRIVATE) }
    val scope = rememberCoroutineScope()
    var automatic by remember { mutableStateOf(prefs.getBoolean("auto", false)) }
    var busy by remember { mutableStateOf(true) }
    var copy by remember { mutableStateOf<SourceCopy?>(null) }
    var status by remember { mutableStateOf("从 GitHub 获取正式版源码，仅供导出。回放引擎随 APK 更新。") }

    fun checkRelease() {
        busy = true
        status = "正在检查 Chaldea 官方正式版…"
        prefs.edit().putLong("checked", System.currentTimeMillis()).apply()
        scope.launch {
            try {
                val latest = withContext(Dispatchers.IO) { updateSource(root) }
                copy = latest
                status = "已保存正式版 ${latest.tag} · ${latest.commit.take(8)}。回放引擎随 APK 更新。"
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                status = "源码更新失败，未更换版本。请检查网络、存储空间或稍后重试。"
            } finally {
                busy = false
            }
        }
    }

    LaunchedEffect(Unit) {
        copy = withContext(Dispatchers.IO) { runCatching { savedCopy(root) }.getOrNull() }
        val last = prefs.getLong("checked", 0L)
        if (automatic && System.currentTimeMillis() - last !in 0L until CHECK_INTERVAL) checkRelease()
        else busy = false
    }

    val export = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/zip")) { uri ->
        if (uri != null) {
            busy = true
            scope.launch {
                try {
                    val data = withContext(Dispatchers.IO) { requireNotNull(savedCopy(root)).read(root) }
                    context.writeDocument(uri, data)
                    status = "正式版源码已导出，回放引擎随 APK 更新。"
                } catch (e: CancellationException) {
                    throw e
                } catch (_: Exception) {
                    status = "导出失败，请重新检查源码更新及保存位置。"
                } finally {
                    busy = false
                }
            }
        }
    }
    MaaSettingSwitchRow(
        title = "自动更新 Chaldea 源码", icon = MaaIcons.Update, enabled = !busy, checked = automatic,
        description = "开启后立即检查并下载新版，此后进入设置时每 24 小时最多自动检查一次。回放引擎随 APK 更新。新关卡可单独更新。",
        onCheckedChange = {
            automatic = it
            prefs.edit().putBoolean("auto", it).apply()
            if (it) checkRelease()
        },
    )
    MaaSettingNavRow(
        title = "检查源码更新", icon = MaaIcons.Download, enabled = !busy, description = status,
        onClick = { checkRelease() },
    )
    copy?.let { item ->
        MaaSettingNavRow(
            title = "导出正式版源码 ${item.tag}", icon = MaaIcons.Share, enabled = !busy,
            description = "提交 ${item.commit.take(8)} · SHA-256 ${item.digest.take(12)}…",
            onClick = { export.launch("chaldea-${item.tag}.zip") },
        )
    }
}

@Composable
internal fun LaplaceSection() {
    val context = LocalContext.current.applicationContext
    val scope = rememberCoroutineScope()
    var busy by remember { mutableStateOf(false) }
    var status by remember { mutableStateOf("导入协议 4 的 JSON 任务，文件上限 16 MB。计算在本机完成。") }
    var report by remember { mutableStateOf<String?>(null) }
    var source by remember { mutableStateOf<ByteArray?>(null) }
    var sourceStatus by remember { mutableStateOf("内置引擎对应版本 " + REVISION.take(8) + " · 约 5 MB") }

    fun runTask(errorMessage: String, sourceAction: Boolean = false, work: suspend () -> Unit) {
        if (busy) return
        busy = true
        scope.launch {
            try {
                work()
            } catch (_: TimeoutCancellationException) {
                status = "回放超时，已停止。"
            } catch (e: CancellationException) {
                throw e
            } catch (_: LinkageError) {
                status = "本机引擎不可用，请核对安装包架构。"
            } catch (_: Exception) {
                // Don't send the payload, URI or parser exception to analytics/logcat.
                if (sourceAction) sourceStatus = errorMessage else status = errorMessage
            } finally {
                busy = false
            }
        }
    }

    fun play(uri: Uri) {
        runTask("无法回放。请核对 JSON 文件及大小。") {
            status = "正在本地计算…"
            report = null
            val bytes = withContext(Dispatchers.IO) {
                requireNotNull(context.contentResolver.openInputStream(uri)).use { it.readBounded(JOB_LIMIT) }
            }
            val text = runReplay(context, bytes)
            status = withContext(Dispatchers.Default) { summary(text) }
            report = text
        }
    }

    val open = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) play(uri)
    }
    val export = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/json")) { uri ->
        val json = report
        if (uri != null && json != null) runTask("无法导出，请检查保存位置。") {
            context.writeDocument(uri, json.toByteArray())
            status = "回放结果已导出。"
        }
    }
    val saveSource = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/zip")) { uri ->
        val archive = source
        source = null
        if (uri != null && archive != null) {
            runTask("源码保存失败，请检查保存位置。", true) {
                context.writeDocument(uri, archive)
                sourceStatus = "源码已保存，正在核对版本并验证内置引擎…"
                sourceStatus = verifySavedSource(context)
            }
        } else sourceStatus = "已取消保存。"
    }
    MaaSettingsSection(title = SECTION, revealToken = sectionRevealToken(ANCHOR)) {
        SettingSearchTarget(ANCHOR) {
            MaaSettingNavRow(
                title = "导入 JSON 并回放", icon = MaaIcons.Play, description = status, enabled = !busy,
                onClick = { open.launch(arrayOf("application/json", "text/plain", "application/octet-stream")) },
            )
        }
        if (report != null) {
            MaaSettingNavRow(
                title = "导出回放结果", icon = MaaIcons.Share, enabled = !busy,
                onClick = { export.launch("laplace-result.json") },
            )
        }
        MaaSettingNavRow(
            title = "验证本机引擎", icon = MaaIcons.History, enabled = !busy,
            description = "一键自检已内置的引擎，无需下载源码。",
            onClick = {
                runTask("本机引擎验证失败，请重试。") {
                    status = "正在验证本机引擎…"
                    status = verifyEngine(context, "本机引擎")
                }
            },
        )
        SourceUpdates(context)
        MaaSettingNavRow(
            title = "下载 Chaldea 源码", icon = MaaIcons.Download, enabled = !busy, description = sourceStatus,
            onClick = {
                runTask("下载或校验失败，未保存文件。请检查网络后重试。", true) {
                    sourceStatus = "正在下载并校验官方源码…"
                    source = withContext(Dispatchers.IO) { downloadSource() }
                    sourceStatus = "校验通过，请选择保存位置。"
                    saveSource.launch("chaldea-" + REVISION.take(8) + ".zip")
                }
            },
        )
    }
}
