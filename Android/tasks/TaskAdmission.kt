package com.aliothmoon.maafw.runner

import com.aliothmoon.maafw.domain.ConfiguredTask
import com.aliothmoon.maafw.domain.UserConfiguration
import com.aliothmoon.maafw.i18n.uiTextFromProject
import com.aliothmoon.maafw.project.MAX_BATTLE_PLAN_BYTES
import com.aliothmoon.maafw.project.FarmCapture
import com.aliothmoon.maafw.project.BattlePlanImport.Companion.readLimited
import java.io.File
import java.io.ByteArrayOutputStream
import java.security.MessageDigest
import java.util.Base64
import java.util.UUID
import java.util.zip.GZIPInputStream
import java.util.zip.GZIPOutputStream
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.*

private const val GRANT = "PI_MAAFGO_STORM_GRANT"
private const val BATCH_ID = "PI_MAAFGO_BATCH_ID"
internal const val AUTO_FARM = "国服全自动周回"
private const val REFILL = "全局-苹果接续-执行"
private const val TOKEN = "maafgo-task/"
private val appleNames = linkedMapOf("copper" to "铜", "blue" to "蓝", "silver" to "银", "gold" to "金")

private fun RuntimeTask.attach(node: String): Map<String, JsonElement> = buildMap {
    for (patch in pipelineOverrides) {
        val value = patch[node] as? JsonObject ?: continue
        (value["attach"] as? JsonObject)?.let { putAll(it) }
    }
}

internal fun selectedApples(settings: Map<String, JsonElement>): Map<String, Int> = buildMap {
    if (settings["android_limited"] != JsonPrimitive(true)) return@buildMap
    for ((index, default) in appleNames.keys.withIndex()) {
        val slot = settings["slot" + (index + 1)]?.jsonPrimitive?.content ?: default
        if (slot !in appleNames) continue
        val limit = settings["limit_" + slot]?.jsonPrimitive?.intOrNull ?: 0
        if (limit > 0) put(slot, limit)
    }
}

private fun RuntimeTask.refillSummary(settings: Map<String, JsonElement>, apples: Map<String, Int>): String {
    if (settings["android_limited"] == JsonPrimitive(true)) {
        return if (apples.isEmpty()) "只用自然 AP" else
            "本次补体上限 " + apples.entries.joinToString("、") { (kind, count) -> appleNames[kind] + "苹果 " + count + " 次" }
    }
    val preferred = settings["preferred"]?.jsonPrimitive?.content ?: return "只用自然 AP"
    val first = when (preferred) {
        "colorful" -> "圣晶石（彩苹果）"
        "custom" -> (1..4).mapNotNull { index ->
            val name = settings["slot" + index]?.jsonPrimitive?.content
            appleNames[name]?.plus("苹果")
        }.distinct().joinToString("、").ifEmpty { return "只用自然 AP" }
        else -> appleNames[preferred]?.plus("苹果") ?: return "请核对当前补体方式"
    }
    val route = pipelineOverrides.mapNotNull { (it["全局-战前吃体力"] as? JsonObject)?.get("next") }.lastOrNull()
    val fallback = preferred != "custom" && route == JsonArray(listOf(JsonPrimitive(REFILL)))
    return buildString {
        append("补体使用 $first，无独立次数上限。")
        if (fallback) append("用尽后继续使用其他普通苹果。")
        if (settings["maximize"] == JsonPrimitive(true)) append("铜苹果一次拉满。")
    }
}

internal data class Admission(
    val plan: RunPlan, val batch: Batch? = null, val stop: RunLaunchResult? = null,
    val clearProgress: Set<TaskKey> = emptySet(),
)

/** Checked inside RunLauncher's gate. A dialog response can consume only its own immutable snapshot. */
internal class TaskAdmission(private val drafts: TaskDrafts = TaskDrafts(), private val piRoot: () -> File) {
    private data class Review(
        val plan: RunPlan, val task: ConfiguredTask, val digest: String?, val trigger: RunTrigger,
        val previousReceipt: String?,
    )
    private data class Pending(val review: Review, val token: ConfirmToken, val created: Long)
    private var pending: Pending? = null

    suspend fun prepare(
        plan: RunPlan,
        config: UserConfiguration,
        startFrom: String?,
        trigger: RunTrigger,
        acknowledged: Set<ConfirmToken>,
    ): Admission {
        val old = pending
        val returning = acknowledged.any { it.value.startsWith(TOKEN) }
        if (trigger !is RunTrigger.Schedule) pending = null
        fun reject(message: String) = Admission(plan, stop = RunLaunchResult.Rejected(uiTextFromProject(message)))
        val saved = config.configuration(plan.runConfigurationId)?.tasks.orEmpty()
        val selected = (if (startFrom == null) saved else saved.dropWhile { it.instanceId != startFrom }).filter { it.enabled }
        val fixed = plan.tasks.any { it.taskName == GRAND }
        val autoFarm = plan.tasks.any { it.taskName == AUTO_FARM }
        val big = selected.any { it.largeGoal() != null }
        val history = drafts.changes.value
        val previous = if (trigger is RunTrigger.Schedule) emptyMap() else selected.mapNotNull { candidate ->
            val key = config.taskKey(plan.runConfigurationId, candidate.instanceId)
            history.batches[key]?.let { candidate to it }
        }.toMap()
        val pendingFill = previous.entries.firstOrNull { (candidate, batch) -> batch.matches(candidate) }
        if (pendingFill != null) {
            return reject(pendingFill.value.progress + "请在任务设置中填入剩余场数，或清除进度后重新开始。")
        }
        val resumed = previous.entries.firstOrNull { (candidate, batch) ->
            batch.key in history.filled && batch.continued(candidate)
        }?.value
        val clear = previous.values.map { it.key }.filterNot { it == resumed?.key }.toSet()
        if (!fixed && !big && !autoFarm && resumed == null) {
            return if (returning) reject("任务已变更，请重新核对。") else Admission(plan, clearProgress = clear)
        }
        val task = plan.tasks.singleOrNull()
        val entry = selected.singleOrNull()
        if (task == null || entry == null || entry.taskName != task.taskName) {
            return reject("全自动周回、冠位固定队和分批周回需要单独运行，请只启用一个任务。")
        }
        val options = task.attach(if (autoFarm) AUTO_FARM else GRAND)
        if (autoFarm && (task.entry != AUTO_FARM || plan.resource.name != "B服(小米/应用宝服)" || big)) {
            return reject("请在国服单独启动全自动周回，每批 1 至 999 场。")
        }
        val count = task.attach("原生自动战斗_多次入口")[COUNT]?.jsonPrimitive?.content
        val pods = if (autoFarm && ("storm_pods" in options || "max_pods" in options)) {
            if (options["storm_pods"] != JsonPrimitive(1)) return reject("风暴罐消耗不明，请重新选关。")
            (options["max_pods"] as? JsonPrimitive)?.content.orEmpty()
        } else null
        val budget = if (autoFarm) FarmBudget(
            options["stage_label"]?.jsonPrimitive?.content, count, options["max_ap"]?.jsonPrimitive?.content, pods,
        ) else null
        if (budget != null && !budget.ready) return reject(budget.message)
        val costLimit = if (autoFarm) {
            (options["cost_limit"] as? JsonPrimitive)?.intOrNull?.takeIf { it in 0..300 }
                ?: return reject("请恢复自动匹配 COST，或手动限制在 1～300。")
        } else null
        if (resumed != null && !big && count != resumed.remaining) return reject("未核实剩余场数，请重新检查任务。")
        val exchange = fixed && options["grand_mode"] == JsonPrimitive("exchange")
        if ((big || exchange || autoFarm) && trigger is RunTrigger.Schedule) {
            return reject("请通过应用或悬浮窗手动启动，逐批确认场次与物品上限。")
        }
        var payload: String? = null
        var digest: String? = null
        var source = "同账号本机 BOX"
        var captureCost: Int? = null
        if (autoFarm && options["capture_ref"] != JsonPrimitive("local")) {
            val key = (options["capture_ref"] as? JsonPrimitive)?.content.orEmpty()
            if (!key.matches(Regex("[a-f0-9]{64}"))) return reject("请导入国服登录抓包 JSON。")
            try {
                val capture = withContext(Dispatchers.IO) {
                    val snapshot = FarmCapture.readVerified(piRoot(), key)
                    val output = ByteArrayOutputStream()
                    GZIPOutputStream(output).use { it.write(snapshot.bytes) }
                    val encoded = "data=G" + Base64.getUrlEncoder().withoutPadding().encodeToString(output.toByteArray())
                    require(encoded.length <= 256 * 1024)
                    Triple(encoded, snapshot.label, snapshot.cost)
                }
                payload = capture.first
                source = capture.second
                captureCost = capture.third
                digest = key
            } catch (cancel: CancellationException) {
                throw cancel
            } catch (_: Exception) {
                return reject("所选快照不存在、已变化或压缩后超过 256 KiB。请在应用内重新导入登录 JSON。")
            }
        }
        val name = (options["grand_plan"] as? JsonPrimitive)?.content.orEmpty()
        if (fixed) {
            if (plan.resource.name != "B服(小米/应用宝服)" || task.entry != GRAND ||
                name.isBlank() || name != name.trim() || name.length > 160 || name.startsWith('.') ||
                name.any { it == '/' || it == '\\' || it.isISOControl() } || !name.endsWith(".json", true)
            ) return reject("请在国服导入已验证的冠位固定队 JSON 文件。")
            try {
                val (encodedPlan, hash) = withContext(Dispatchers.IO) {
                    val encoded = requireNotNull(readBattlePlan(piRoot(), name))
                    require(encoded.startsWith("data=G") && encoded.length <= 256 * 1024)
                    val compressed = Base64.getUrlDecoder().decode(encoded.removePrefix("data=G"))
                    val bytes = GZIPInputStream(compressed.inputStream()).use { it.readLimited(MAX_BATTLE_PLAN_BYTES) }
                    val document = Json.parseToJsonElement(bytes.decodeToString()).jsonObject
                    require(document["_maaFarm"] is JsonObject)
                    val hash = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
                    encoded to hash
                }
                payload = encodedPlan
                digest = hash
            } catch (cancel: CancellationException) {
                throw cancel
            } catch (_: Exception) {
                return reject("无法读取已验证的冠位固定队，请检查本机的方案文件并重新导入。")
            }
        }
        val limit = (options["storm_limit"] as? JsonPrimitive)?.intOrNull ?: 0
        val refill = task.attach(REFILL)
        val apples = selectedApples(refill)
        val grant = if (exchange) {
            if (limit !in 1..40 || big) return reject("请重新核对清罐上限，范围为 1～40 个。")
            buildJsonObject {
                put("version", 1)
                put("nonce", UUID.randomUUID().toString())
                put("plan", name)
                put("sha256", requireNotNull(digest))
                put("limit", limit)
                put("apples", buildJsonObject { apples.forEach { (kind, count) -> put(kind, count) } })
            }
        } else null
        val batch = if (big || resumed != null) {
            if (big && task.attach("原生自动战斗_多次入口")[COUNT] != JsonPrimitive(999)) {
                return reject("没有核实本批场次，请检查周回设置。")
            }
            Batch(config.taskKey(plan.runConfigurationId, entry.instanceId), entry, UUID.randomUUID().toString(),
                resumed?.total ?: requireNotNull(entry.largeGoal()), previousReceipt = resumed?.receipt)
        } else null
        if (batch != null || grant != null || returning || autoFarm) {
            val review = Review(plan, entry, digest, trigger, previous[entry]?.receipt)
            if (returning) {
                if (old == null || old.token !in acknowledged || old.review != review ||
                    System.nanoTime() - old.created !in 0L..120_000_000_000L
                ) return reject("确认已过期或任务已更改，请重新核对后启动。")
            } else {
                val token = ConfirmToken(TOKEN + UUID.randomUUID())
                pending = Pending(review, token, System.nanoTime())
                val prompt = buildString {
                    appendLine(task.label)
                    if (batch != null) {
                        if (resumed?.unverified == true) appendLine(resumed.retryNotice)
                        appendLine("本批最多 $count 场，总目标 ${batch.total} 场。")
                        appendLine("已完成 " + (resumed?.completed ?: "0") + " 场，本批全部完成后剩余 " +
                            batch.remaining + " 场。")
                        if (batch.remaining != "0") appendLine("下一批需要重新确认。")
                    }
                    if (exchange) {
                        appendLine("本次最多兑换 $limit 个风暴罐，将消耗最多 ${limit * 10} 个绿方块。")
                        appendLine("最多 ${9 + limit} 场。先使用已有库存（最多 9 个），清零后每批最多兑换 9 个。")
                    }
                    if (autoFarm) {
                        appendLine("${options["stage_label"]?.jsonPrimitive?.content}，共 $count 场。")
                        appendLine("只用自然 AP。" + requireNotNull(budget).message)
                        appendLine("配队来源 · $source")
                        appendLine("满足通关条件后，在 COST 上限内优先为自有从者配备羁绊加成礼装。")
                        appendLine(when {
                            costLimit == 0 && captureCost != null -> "队伍 COST 上限 · 自动 $captureCost"
                            costLimit == 0 -> "队伍 COST 上限 · 自动匹配账号或终端御主等级，均未知时使用 117。"
                            captureCost != null -> "队伍 COST 上限 · 手动 $costLimit，本批使用 ${minOf(captureCost, requireNotNull(costLimit))}。"
                            else -> "队伍 COST 上限 · 手动 $costLimit，以账号实际可用额度为限。"
                        })
                        appendLine("将替换游戏当前队伍。满绊或无法核验时停止。")
                    } else appendLine(task.refillSummary(refill, apples))
                    if (fixed) appendLine("方案 $name")
                    append("只授权这一次，是否立即启动？")
                }
                return Admission(plan, stop = RunLaunchResult.NeedsConfirmation(token, uiTextFromProject(prompt)))
            }
        }
        val tasks = if (payload == null) plan.tasks else {
            val addition = buildJsonObject {
                putJsonObject(if (autoFarm) AUTO_FARM else GRAND) {
                    putJsonObject("attach") { put(if (autoFarm) "capture_payload" else "grand_payload", payload) }
                }
            }
            listOf(task.copy(pipelineOverrides = task.pipelineOverrides + addition))
        }
        val env = (plan.piEnv - GRANT - BATCH_ID).toMutableMap()
        if (grant != null) env[GRANT] = grant.toString()
        if (batch != null) env[BATCH_ID] = batch.receipt
        return Admission(plan.copy(tasks = tasks, piEnv = env), batch, clearProgress = clear)
    }

    suspend fun completed(batch: Batch, result: ExecutionResult): Boolean = withContext(Dispatchers.IO) {
        try {
            val file = File(piRoot(), "log/maafgo-batch-${batch.receipt}.ok")
            val full = file.isFile && file.length() == batch.runCount.length.toLong() && file.readText() == batch.runCount
            file.delete()
            full && result is ExecutionResult.Completed && result.taskResults.singleOrNull()?.success == true
        } catch (cancel: CancellationException) {
            throw cancel
        } catch (_: Exception) {
            false
        }
    }
}
