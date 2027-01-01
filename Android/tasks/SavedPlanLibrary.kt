package com.aliothmoon.maafw.project

import com.aliothmoon.maafw.project.BattlePlanImport.Companion.readLimited
import java.io.File
import java.io.IOException
import java.nio.file.Files
import java.nio.file.LinkOption
import java.security.MessageDigest
import kotlinx.serialization.json.*

internal data class SavedPlan(
    val fileName: String,
    val title: String,
    val current: Boolean,
    val front: String,
    val mode: String,
    val details: List<String>,
    val search: String,
    val digest: ByteArray,
)

internal data class SavedPlans(val plans: List<SavedPlan>, val skipped: Int) {
    fun matching(query: String): List<SavedPlan> {
        val words = query.trim().lowercase().split(Regex("\\s+"))
        return plans.filter { plan -> words.all { it in plan.search } }
    }
}

private fun JsonObject?.str(key: String) =
    (this?.get(key) as? JsonPrimitive)?.contentOrNull?.trim()?.takeIf { it.isNotEmpty() }?.take(120)

private fun JsonObject?.slot(key: String) = str(key)?.toIntOrNull()?.takeIf { it in 0..2 }?.plus(1)

private fun JsonObject?.card(): String {
    if (this == null || str("isAuto") == "true") return "自动补牌"
    val owner = if (str("anyServant") == "true") null else slot("svt")
    if (str("isTD") == "true") return if (owner == null) "任意宝具" else "$owner 号宝具"
    val color = when (str("cardType")?.lowercase()) {
        "1", "arts" -> "蓝卡"
        "2", "buster" -> "红卡"
        "3", "quick" -> "绿卡"
        else -> "普通卡"
    }
    return if (owner == null) "任意$color" else "$owner 号$color"
}

// Keep enemy coordinates distinct from player slots (workshop/turns.dart).
private val enemyPositions = listOf(
    "第二排右", "第二排中", "第二排左", "第一排右", "第一排中", "第一排左",
    "奥尔加玛丽角 L", "奥尔加玛丽角 R", "奥尔加玛丽本体",
)

private fun JsonArray?.swapLabel(): String? {
    val out = (this?.getOrNull(0) as? JsonPrimitive)?.intOrNull?.takeIf { it in 0..2 } ?: return null
    val incoming = (getOrNull(1) as? JsonPrimitive)?.intOrNull?.takeIf { it in 0..5 } ?: return null
    return "换人 " + (out + 1) + " 号 ↔ " + (incoming % 3 + 4) + " 号"
}

/** Actions end on attack. An empty attack still consumes a turn of ordinary cards. */
private fun JsonObject.turns(lines: MutableList<String>): String {
    val steps = mutableListOf<String>()
    var count = 0
    var pending = false
    val master = ((this["team"] as? JsonObject)?.get("mysticCode") as? JsonObject).str("mysticCodeId")
    val swaps = (this["delegate"] as? JsonObject)?.get("replaceMemberIndexes") as? JsonArray
    var swap = 0
    fun endTurn() {
        count++
        if (count <= 20) lines.add("第 $count 回合  " + steps.joinToString(" · "))
        steps.clear()
        pending = false
    }
    for (item in (this["actions"] as? JsonArray).orEmpty()) {
        val action = item as? JsonObject ?: continue
        val type = action.str("type") ?: continue
        pending = true
        val exchange = type == "skill" && action.str("svt") == null && action.str("skill") == "2" &&
            master in setOf("20", "210", "440")
        val pair = if (exchange) swaps?.getOrNull(swap++) as? JsonArray else null
        if (count < 20 && (steps.size < 12 || type == "attack")) {
            val actor = action.slot("svt")?.let { "$it 号" } ?: "御主"
            val options = action["options"] as? JsonObject
            val enemy = options.str("enemyTarget")?.toIntOrNull()?.let(enemyPositions::getOrNull)
            steps += when (type) {
                "skill" -> pair.swapLabel() ?: (actor + "技能 " + (action.slot("skill") ?: "?") +
                    options.slot("playerTarget")?.let { " → $it 号" }.orEmpty() +
                    enemy?.let { " → 敌方 $it" }.orEmpty())
                "retire" -> "$actor 退场"
                "attack" -> {
                    val cards = (action["attacks"] as? JsonArray).orEmpty()
                    val play = if (cards.isEmpty()) "普通卡补齐"
                        else (0..2).joinToString(" → ") { (cards.getOrNull(it) as? JsonObject).card() }
                    val extra = (action["maaExtraTurns"] as? JsonArray).orEmpty().size
                    enemy?.let { "集火 $it · " }.orEmpty() + play +
                        if (extra > 0) "（另有 $extra 个额外回合）" else ""
                }
                else -> "其他指令"
            }
        } else if (steps.size == 12) steps.add("…")
        if (type == "attack") endTurn()
    }
    if (pending) endTurn()
    if (count > 20) lines.add("仅显示前 20 回合")
    val fixed = if (count == 0) "自动战斗" else "$count 个固定回合"
    return if (this["maaAdvancedStrategy"] is JsonObject || this["maaTactics"] is JsonObject) {
        lines.add("另含战术配置，预览仅列固定指令")
        if (count == 0) "战术配置" else "$fixed · 战术配置"
    } else fixed
}

/** Read-only, local index. Uses the same parser and size limit as the import and run paths. */
internal class SavedPlanLibrary(private val pi: File) {
    private val folder get() = File(pi.canonicalFile, "config/Battle")
    private val servants by lazy { names("servant_list", "servants") }
    private val equips by lazy { names("equip_list", "equips") }
    private val codes by lazy { names("mystic_code_data", "mysticCodes") }

    private fun names(file: String, key: String): Map<String, String> = try {
        val catalog = Json.parseToJsonElement(File(pi, "agent/custom/$file.json").readText()) as? JsonObject
        (catalog?.get(key) as? JsonArray).orEmpty().mapNotNull {
            val row = it as? JsonObject
            val id = row.str("id") ?: return@mapNotNull null
            id to (row.str("name") ?: return@mapNotNull null)
        }.toMap()
    } catch (_: Exception) {
        emptyMap()
    }

    private fun read(name: String): ByteArray {
        val dir = folder
        val file = File(dir, name)
        require(name == file.name && name == name.trim() && name.endsWith(".json", true) &&
            !name.startsWith(".") && !name.startsWith("?") && !name.startsWith("id=") &&
            !name.startsWith("data=") && name.none { it.isISOControl() || it in "\\:" } &&
            file.canonicalFile == file && Files.isRegularFile(file.toPath(), LinkOption.NOFOLLOW_LINKS))
        return Files.newInputStream(file.toPath(), LinkOption.NOFOLLOW_LINKS).use {
            it.readLimited(MAX_BATTLE_PLAN_BYTES)
        }
    }

    private fun digest(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes)

    fun unchanged(plan: SavedPlan): Boolean = try {
        digest(read(plan.fileName)).contentEquals(plan.digest)
    } catch (_: Exception) {
        false
    }

    fun load(value: String, grandOnly: Boolean): SavedPlans {
        val dir = folder
        if (!dir.exists()) return SavedPlans(emptyList(), 0)
        if (dir.canonicalFile != dir) throw IOException()
        val files = dir.listFiles() ?: throw IOException()
        val current = value.trim().removePrefix(File(pi, "config/Battle").absolutePath + "/")
            .removePrefix("./").removePrefix("config/Battle/")
        var skipped = 0
        val plans = files.filter { it.name.endsWith(".json", true) }
            .sortedWith(compareByDescending<File> { it.lastModified() }.thenBy { it.name })
            .mapNotNull { file ->
                try {
                    val raw = read(file.name)
                    val offset = BattlePlanImport.bomLength(raw)
                    val doc = BattlePlanImport.parsePlan(if (offset == 0) raw else raw.copyOfRange(offset, raw.size))
                    val meta = doc["_maaFarm"] as? JsonObject
                    // Only the execution path can attest party, stage and spending permissions.
                    if ("_maaWeekly" in doc || ("_maaFarm" in doc) != grandOnly) return@mapNotNull null
                    if (grandOnly && (meta?.get("grandStage") !is JsonObject ||
                            meta["bondAliases"] !is JsonArray || meta.str("partyDigest") == null)) {
                        skipped++
                        return@mapNotNull null
                    }
                    describe(doc, file, digest(raw), current == file.name || current == file.nameWithoutExtension)
                } catch (_: Exception) {
                    skipped++
                    null
                }
            }
        return SavedPlans(plans.sortedByDescending { it.current }, skipped)
    }

    private fun describe(doc: JsonObject, file: File, digest: ByteArray, current: Boolean): SavedPlan {
        val team = doc["team"] as? JsonObject
        val title = team.str("name") ?: file.nameWithoutExtension
        val ids = mutableListOf<String>()
        val lines = mutableListOf<String>()
        val front = mutableListOf<String>()
        for ((group, key) in listOf("onFieldSvts", "backupSvts").withIndex()) {
            val row = (team?.get(key) as? JsonArray).orEmpty()
            for (i in 0..2) {
                val slot = group * 3 + i + 1
                val member = row.getOrNull(i) as? JsonObject
                val id = member.str("svtId")?.takeUnless { it == "0" }
                val support = when (member.str("supportType")) {
                    "friend" -> "助战 "
                    "npc" -> "NPC 助战 "
                    "fixed" -> "固定助战 "
                    else -> ""
                }
                val label = support + if (id != null) {
                    ids.add(id)
                    servants[id] ?: "从者 #$id"
                } else if (support.isEmpty()) "—" else "不限"
                if (group == 0) front.add(label)
                val ce = (1..3).mapNotNull { n ->
                    val equip = member?.get("equip$n") as? JsonObject
                    val eid = (equip.str("id") ?: member.str("ceId")?.takeIf { n == 1 })
                        ?.takeUnless { it == "0" } ?: return@mapNotNull null
                    ids.add(eid)
                    (equips[eid] ?: "礼装 #$eid") + if (equip.str("limitBreak") == "true") "（满破）" else ""
                }
                val rank = if (group == 0) "前排" else "后排"
                lines.add("$rank $slot  $label" + ce.joinToString(" / ", prefix = if (ce.isEmpty()) "" else " · "))
            }
        }
        (team?.get("mysticCode") as? JsonObject).str("mysticCodeId")?.let {
            ids.add(it)
            lines.add("御主  " + (codes[it] ?: "魔术礼装 #$it"))
        }
        val mode = doc.turns(lines)
        val search = (listOf(title, file.name, mode) + lines + ids).joinToString(" ").lowercase()
        return SavedPlan(file.name, title, current, front.joinToString(" / "), mode, lines, search, digest)
    }
}
