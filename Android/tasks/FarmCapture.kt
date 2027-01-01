package com.aliothmoon.maafw.project

import android.util.JsonReader
import android.util.JsonToken
import com.aliothmoon.maafw.project.BattlePlanImport.Companion.readLimited
import java.io.File
import java.io.FilterInputStream
import java.io.InputStream
import java.nio.file.Files
import java.nio.file.LinkOption.NOFOLLOW_LINKS
import java.nio.file.StandardCopyOption.ATOMIC_MOVE
import java.nio.file.StandardCopyOption.REPLACE_EXISTING
import java.security.MessageDigest
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlinx.serialization.json.*

/** The privileged process receives a digest and a minimal roster, never a login or its URI. */
internal object FarmCapture {
    private val fields = mapOf(
        "userGame" to setOf("friendCode", "rkchannel", "costMax", "lv"),
        "userSvt" to setOf("id", "svtId", "lv", "limitCount", "adjustAtk", "adjustHp",
            "skillLv1", "skillLv2", "skillLv3", "treasureDeviceLv1", "status"),
        "userSvtCollection" to setOf("svtId", "friendship", "friendshipRank", "friendshipExceedCount"),
        "userEquip" to setOf("equipId", "lv"),
    )
    private val numeric = Regex("[0-9]{1,19}")
    private fun digest(bytes: ByteArray) =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

    internal class Snapshot(val bytes: ByteArray, val label: String, val cost: Int?)

    // Chaldea userLevel[1..200].maxCost, matching farm.login.master_cost.
    // Increases occur every odd level through 89, then at these breakpoints.
    private val lateLevels = intArrayOf(92, 95, 98, 101, 104, 107, 111, 115, 119,
        123, 127, 140, 150, 160, 170, 180, 190, 200)
    private fun levelCost(level: Int): Int? = if (level !in 1..200) null else
        56 + ((level - 1) / 2).coerceAtMost(44) + lateLevels.count { level >= it }

    /** Display a separate, opaque label. Never expose file names, owner data or the lookup key. */
    internal fun readVerified(pi: File, key: String): Snapshot {
        require(key.matches(Regex("[a-f0-9]{64}")))
        val path = File(pi.canonicalFile, "config/Farm/Android/$key.json")
        require(path.canonicalFile == path.absoluteFile && Files.isRegularFile(path.toPath(), NOFOLLOW_LINKS))
        val raw = Files.newInputStream(path.toPath(), NOFOLLOW_LINKS).use { it.readLimited(MAX_BATTLE_PLAN_BYTES) }
        require(digest(raw) == key)
        val token = digest(("MaaFgo/SnapshotLabel/v1/" + key).toByteArray()).take(8).uppercase()
        val imported = path.lastModified().takeIf { it > 0 }?.let {
            SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.ROOT).format(Date(it))
        }
        val master = Json.parseToJsonElement(raw.decodeToString()).jsonObject["userGame"]?.jsonObject
        val level = master?.get("lv")?.jsonPrimitive?.intOrNull?.takeIf { it > 0 }
        val direct = master?.get("costMax")?.jsonPrimitive?.intOrNull?.takeIf { it in 1..300 }
        val cost = direct ?: level?.let(::levelCost)
        val label = buildString {
            append("登录快照 · $token")
            if (level != null) append(" · 御主等级 $level")
            if (cost != null) append(" · COST $cost" + if (direct == null) "（按等级）" else "")
            append(imported?.let { " · 首次导入 $it" } ?: " · 导入时间未知")
        }
        return Snapshot(raw, label, cost)
    }

    private class Limited(input: InputStream) : FilterInputStream(input) {
        private var left = 64 * 1024 * 1024
        private fun track(n: Int) {
            if (n > 0) left -= n
            require(left >= 0)
        }
        override fun read(): Int = super.read().also { track(if (it < 0) 0 else 1) }
        override fun read(b: ByteArray, off: Int, len: Int): Int = super.read(b, off, len).also(::track)
    }

    private inline fun JsonReader.obj(read: (String) -> Unit) {
        beginObject()
        val seen = mutableSetOf<String>()
        while (hasNext()) {
            val name = nextName()
            require(seen.add(name) && seen.size <= 4096)
            read(name)
        }
        endObject()
    }

    private fun JsonReader.digits(): String = nextString().also { require(numeric.matches(it)) }

    internal fun project(input: InputStream): ByteArray {
        val tables = mutableMapOf<String, JsonElement>()
        val master = mutableMapOf<String, JsonElement>()
        val owners = mutableSetOf<String>()
        val instances = mutableSetOf<String>()
        var owner: String? = null
        var login = false
        var time = 0L
        JsonReader(Limited(input).reader(Charsets.UTF_8)).use { r ->
            r.obj { root ->
                when (root) {
                    "response" -> {
                        r.beginArray()
                        while (r.hasNext()) {
                            var nid: String? = null
                            var code: String? = null
                            var failed = false
                            r.obj { key ->
                                when (key) {
                                    "nid" -> nid = r.nextString()
                                    "resCode" -> code = r.nextString()
                                    "fail" -> {
                                        failed = when (r.peek()) {
                                            JsonToken.NULL -> { r.nextNull(); false }
                                            JsonToken.BOOLEAN -> r.nextBoolean()
                                            else -> { r.skipValue(); true }
                                        }
                                    }
                                    else -> r.skipValue()
                                }
                            }
                            if (nid == "login") {
                                require(!login && code?.toIntOrNull() == 0 && !failed)
                                login = true
                            }
                        }
                        r.endArray()
                    }
                    "cache" -> r.obj { key ->
                        when (key) {
                            "serverTime" -> time = r.digits().toLong()
                            "replaced" -> r.obj { name ->
                                require(name != "globalUser")
                                val allowed = fields[name]
                                if (allowed == null) {
                                    r.skipValue()
                                } else {
                                    val rows = mutableListOf<JsonObject>()
                                    r.beginArray()
                                    while (r.hasNext()) {
                                        require(rows.size < 100_000)
                                        val row = mutableMapOf<String, JsonElement>()
                                        r.obj { column ->
                                            when {
                                                column == "userId" -> owners.add(r.digits())
                                                column !in allowed -> r.skipValue()
                                                r.peek() == JsonToken.NULL -> r.nextNull()
                                                column == "friendCode" -> {
                                                    val id = r.digits()
                                                    require(id.length == 12 && id.toSet().size > 1)
                                                    owner = digest(("MaaFgo/CN/Box/v1/" + id).toByteArray())
                                                }
                                                column == "id" -> {
                                                    val id = r.digits().toLong()
                                                    require(id > 0 && instances.add(id.toString()))
                                                    row[column] = JsonPrimitive(instances.size)
                                                }
                                                else -> row[column] = JsonPrimitive(r.digits().toLong())
                                            }
                                        }
                                        rows += JsonObject(row)
                                    }
                                    r.endArray()
                                    if (name == "userGame") {
                                        val game = rows.single()
                                        require(game["rkchannel"]?.jsonPrimitive?.longOrNull != 1000L)
                                        for (key in listOf("costMax", "lv")) {
                                            val value = game[key]?.jsonPrimitive?.intOrNull ?: continue
                                            if (value > 0 && (key != "costMax" || value <= 300)) {
                                                master[key] = JsonPrimitive(value)
                                            }
                                        }
                                    } else tables[name] = JsonArray(rows)
                                }
                            }
                            else -> r.skipValue()
                        }
                    }
                    else -> r.skipValue()
                }
            }
            require(r.peek() == JsonToken.END_DOCUMENT)
        }
        require(login && owner != null && owners.size <= 1 && time > 0)
        require(listOf("userSvt", "userSvtCollection", "userEquip").all { tables[it]?.jsonArray?.isNotEmpty() == true })
        return buildJsonObject {
            put("version", 1)
            put("owner", requireNotNull(owner))
            put("serverTime", time)
            if (master.isNotEmpty()) put("userGame", JsonObject(master))
            put("tables", JsonObject(tables))
        }.toString().toByteArray().also { require(it.size <= 4 * 1024 * 1024) }
    }

    fun save(input: InputStream, pi: File): String = saveProjection(project(input), pi)

    /** Keep the original import time for an intact snapshot. Repair damaged files by atomic replacement. */
    internal fun saveProjection(bytes: ByteArray, pi: File): String {
        require(bytes.isNotEmpty() && bytes.size <= MAX_BATTLE_PLAN_BYTES)
        val key = digest(bytes)
        val folder = File(pi.canonicalFile, "config/Farm/Android")
        require(folder.canonicalFile == folder.absoluteFile && (folder.mkdirs() || folder.isDirectory))
        val path = File(folder, "$key.json")
        require(path.canonicalFile == path.absoluteFile)
        val target = path.toPath()
        if (Files.exists(target, NOFOLLOW_LINKS)) {
            require(Files.isRegularFile(target, NOFOLLOW_LINKS))
            if (path.length() == bytes.size.toLong() && Files.newInputStream(target, NOFOLLOW_LINKS).use {
                    it.readLimited(MAX_BATTLE_PLAN_BYTES).contentEquals(bytes)
                }) return key
        }
        val temp = File.createTempFile("box-", ".tmp", folder)
        try {
            temp.writeBytes(bytes)
            Files.move(temp.toPath(), target, ATOMIC_MOVE, REPLACE_EXISTING)
        } finally {
            temp.delete()
        }
        return key
    }
}
