package com.aliothmoon.maafw.ui.settings

import java.io.ByteArrayOutputStream
import java.io.FilterInputStream
import java.io.InputStream
import java.util.zip.ZipInputStream
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener

private const val MIB = 1024 * 1024
private const val JSON_LIMIT = 16 * MIB

private class BoundedBackup(input: InputStream) : FilterInputStream(input) {
    private var left = 32 * MIB
    override fun read(): Int = super.read().also { if (it >= 0) require(--left >= 0) }
    override fun read(bytes: ByteArray, off: Int, len: Int) = super.read(bytes, off, len).also {
        if (it > 0) {
            left -= it
            require(left >= 0)
        }
    }
}

// Inspect the stream in place. Never write a ZIP entry, path, or the raw JSON to disk.
// Drain even ignored entries with a limit: ZipInputStream.closeEntry() inflates its input.
private fun readBackup(input: InputStream): String {
    val stream = BoundedBackup(input).buffered()
    val buffer = ByteArray(32 * 1024)
    val result = ByteArrayOutputStream()
    var remaining = 64 * MIB
    fun readEntry(source: InputStream, save: Boolean) {
        while (true) {
            val count = source.read(buffer)
            if (count < 0) break
            remaining -= count
            require(remaining >= 0)
            if (save) {
                require(result.size() + count <= JSON_LIMIT)
                result.write(buffer, 0, count)
            }
        }
    }
    stream.mark(2)
    val zip = stream.read() == 'P'.code && stream.read() == 'K'.code
    stream.reset()
    if (!zip) {
        readEntry(stream, true)
    } else ZipInputStream(stream).use { archive ->
        var count = 0
        var found = false
        while (true) {
            val entry = archive.nextEntry ?: break
            require(++count <= 512)
            val name = entry.name
            require(!name.startsWith("/") && '\\' !in name && ".." !in name.split('/'))
            val save = !entry.isDirectory && name.substringAfterLast('/').equals("userdata.json", true)
            if (save) {
                require(!found)
                found = true
            }
            readEntry(archive, save)
        }
        require(found)
        while (stream.read(buffer) != -1) { /* count the remainder of the compressed file */ }
    }
    return result.toString("UTF-8").removePrefix("\uFEFF")
}

// Android's JSONTokener is recursive. Limit depth and document complexity before parsing.
private fun parseDocument(text: String): JSONObject {
    var depth = 0
    var tokens = 0
    var quoted = false
    var escape = false
    for (char in text) {
        if (quoted) {
            if (escape) escape = false
            else if (char == '\\') escape = true
            else if (char == '"') quoted = false
        } else when (char) {
            '"' -> quoted = true
            '[', '{' -> { require(++depth <= 64); tokens++ }
            ']', '}' -> require(--depth >= 0)
            ',' -> tokens++
            '\'', '/', '#', ';' -> error("Invalid JSON")
        }
    }
    require(!quoted && depth == 0 && tokens <= 750_000)
    val parser = JSONTokener(text)
    val document = parser.nextValue() as JSONObject
    require(parser.nextClean() == '\u0000')
    return document
}

private fun Any?.number(fallback: Int): Int = when (this) {
    null, JSONObject.NULL -> fallback
    is Int -> this
    is Long -> toString().toInt()
    else -> error("Expected an integer")
}

private fun JSONObject.caption(key: String): String =
    (opt(key) as? String).orEmpty().take(36).filter { !it.isISOControl() && it !in '\u202a'..'\u202e' }

internal class GrowthBackup private constructor(val accounts: List<BackupAccount>, val selected: Int) {
    companion object {
        fun read(input: InputStream): GrowthBackup {
            val doc = parseDocument(readBackup(input))
            val users = if (doc.has("users")) doc.getJSONArray("users") else JSONArray().put(doc)
            require(users.length() in 1..128)
            val accounts = (0 until users.length()).mapNotNull { index ->
                val data = users.getJSONObject(index)
                if (data.optString("region").equals("cn", true)) BackupAccount(index, data) else null
            }
            require(accounts.isNotEmpty())
            val selected = accounts.indexOfFirst { it.index == doc.optInt("curUserKey", 0) }
            return GrowthBackup(accounts, selected.coerceAtLeast(0))
        }
    }
}

internal data class GrowthPreview(val plan: GrowthPlan, val skipped: Int)

internal class BackupAccount(val index: Int, private val data: JSONObject) {
    val title = "国服档 ${index + 1} · ${data.caption("name")}"
    private val legacy = !data.has("plans")
    private val plans = data.optJSONArray(if (legacy) "svtPlanGroups" else "plans") ?: JSONArray()
    init { require(plans.length() <= 128) }
    val titles = List(plans.length().coerceAtLeast(1)) { i ->
        val title = plans.optJSONObject(i)?.caption("title").orEmpty()
        if (plans.length() == 0) "仅持有情况" else "规划 ${i + 1}  $title"
    }
    val selected = data.optInt("curSvtPlanNo", 0).coerceIn(titles.indices)

    fun preview(catalog: GrowthCatalog, choice: Int): GrowthPreview {
        require(choice in titles.indices)
        val selectedPlan = plans.optJSONObject(choice)
        val goals = if (legacy) selectedPlan else selectedPlan?.optJSONObject("servants")
        val duplicates = data.optJSONObject("dupServantMapping")
        val servants = data.optJSONObject("servants") ?: JSONObject()
        require(servants.length() <= 4096)
        val rows = mutableMapOf<Int, GrowthRow>()
        var skipped = 0
        for (key in servants.keys()) {
            val status = servants.getJSONObject(key)
            val cur = status.optJSONObject("cur") ?: continue
            if (cur.opt("favorite") != true) continue
            val id = key.toInt()
            val no = duplicates?.opt(key).number(id)
            val servant = catalog.servants[no]
            if (servant == null) {
                skipped++
                continue
            }
            require(id > 0 && id.toString() == key && (id == no || id >= 10_000_000))
            val target = goals?.optJSONObject(key)
            val fields = servant.fieldsFor(id)
            val current = fields.associate { it.key to cur.level(it, it.min, current = true) }
            val goal = fields.associate { field ->
                val value = current.getValue(field.key)
                field.key to (target?.level(field, value) ?: value)
            }
            rows[id] = GrowthRow(id, no, current, goal, cur.opt("npLv").number(1).coerceIn(1, 5),
                status.opt("bond").number(0).coerceIn(0, 16))
        }
        val stock = mutableMapOf<Int, Long>()
        data.optJSONObject("items")?.let { items ->
            for (key in items.keys()) {
                val id = key.toIntOrNull() ?: continue
                if (id !in catalog.items) continue
                val value = items.get(key)
                require(value is Long || value is Int)
                val quantity = (value as Number).toLong()
                require(quantity in 0..MAX_GROWTH_STOCK)
                if (quantity > 0) stock[id] = quantity
            }
        }
        val equips = mutableListOf<GrowthEquip>()
        data.optJSONObject("craftEssences")?.let { cards ->
            for (key in cards.keys()) {
                val card = cards.getJSONObject(key)
                if (card.opt("status") != 2) continue
                if (catalog.equips.has(key)) {
                    equips.add(GrowthEquip(key.toInt(), card.opt("lv").number(1).coerceIn(1, 100),
                        card.opt("limitCount").number(0).coerceIn(0, 4)))
                } else skipped++
            }
        }
        val codes = mutableMapOf<Int, Int>()
        data.optJSONObject("mysticCodes")?.let { entries ->
            for (key in entries.keys()) {
                val level = entries.opt(key).number(0)
                if (level <= 0) continue
                if (catalog.mysticNames.has(key)) codes[key.toInt()] = level.coerceAtMost(10) else skipped++
            }
        }
        require(rows.isNotEmpty() || stock.isNotEmpty() || equips.isNotEmpty() || codes.isNotEmpty())
        val label = "国服 ${index + 1} · 规划 ${choice + 1}"
        return GrowthPreview(GrowthPlan(label, rows, stock, equips.sortedBy { it.no }, codes), skipped)
    }
}

private fun JSONObject.level(field: GrowthField, lower: Int, current: Boolean = false): Int {
    val key = field.key
    val value = when {
        key.startsWith("skill") -> optJSONArray("skills")?.opt(key.last().digitToInt() - 1)
        key.startsWith("append") -> optJSONArray("appendSkills")?.opt(key.last().digitToInt() - 1)
        key.startsWith("costume") -> optJSONObject("costumes")?.opt(key.removePrefix("costume"))
        key == "fouHp3" || key == "fouAtk3" -> opt(key) ?: if (current) 20 else lower
        else -> opt(key)
    }
    return value.number(lower).coerceIn(lower, field.max)
}
