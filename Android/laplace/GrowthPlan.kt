package com.aliothmoon.maafw.ui.settings

import java.io.File
import java.util.UUID
import kotlin.math.ceil
import org.json.JSONArray
import org.json.JSONObject

internal const val MAX_GROWTH_STOCK = 999_999_999_999L

internal data class GrowthField(
    val key: String,
    val label: String,
    val min: Int,
    val steps: List<JSONObject>,
    val levels: List<Int> = emptyList(),
) {
    val max = min + steps.size
    fun display(value: Int): String = levels.getOrNull(value)?.let { "Lv.$it" } ?: value.toString()
}

internal class GrowthServant(val no: Int, data: JSONObject, fou: JSONObject?) {
    val name = data.getString("name")
    val title = "#$no · ${data.getInt("rarity")}★ $name"

    val fields = buildList {
        fun steps(key: String) = data.optJSONArray(key)?.let { array ->
            List(array.length()) { array.getJSONObject(it) }
        }.orEmpty()
        val ascension = steps("ascension")
        add(GrowthField("ascension", "灵基再临", 0, ascension.ifEmpty { List(4) { JSONObject() } }))
        val skills = steps("skill")
        for (i in 1..3) add(GrowthField("skill$i", "技能 $i", 1, skills))
        val append = steps("append")
        for (i in 1..5) add(GrowthField("append$i", "追加 $i", 0, append))
        val levels = data.optJSONArray("grailLevels")
        if (levels != null) add(GrowthField("grail", "圣杯等级上限", 0, steps("grail"),
            List(levels.length()) { levels.getInt(it) }))
        val bond = steps("bond")
        if (bond.isNotEmpty()) add(GrowthField("bondLimit", "羁绊上限", 10, bond))
        if (fou != null) {
            for (stat in listOf("Hp", "Atk")) for ((suffix, stars, count) in listOf(
                Triple("3", 3, 20), Triple("", 4, 50), Triple("5", 5, 10),
            )) {
                val key = "fou$stat$suffix"
                val cost = JSONObject().put(fou.getInt(key).toString(), 1)
                add(GrowthField(key, "$stars★ ${stat.uppercase()} 芙芙", 0, List(count) { cost }))
            }
        }
        val costumes = data.optJSONObject("costumes")
        if (costumes != null) for (id in costumes.keys().asSequence().sorted()) {
            val costume = costumes.getJSONObject(id)
            add(GrowthField("costume$id", "灵衣 · ${costume.getString("name")}", 0,
                listOf(costume.getJSONObject("cost"))))
        }
    }

    // Duplicate copies share costume, append unlock and bond limit with the original.
    fun fieldsFor(id: Int) = if (id == no) fields else fields.filterNot {
        it.key == "bondLimit" || it.key.startsWith("costume")
    }

    fun initial() = fields.associate { it.key to it.min }
}

internal class GrowthCatalog(json: JSONObject) {
    init { require(json.getInt("version") == 1) }
    private val drops = json.optJSONObject("drops")
    val equips = json.getJSONObject("equips")
    val equipNames = json.getJSONObject("equipNames")
    val mysticNames = json.getJSONObject("mysticNames")
    val items = json.getJSONObject("items").let { items ->
        items.keys().asSequence().associate { it.toInt() to items.getString(it) }
    }
    val servants = json.getJSONObject("servants").let { servants ->
        servants.keys().asSequence().map {
            val data = servants.getJSONObject(it)
            GrowthServant(data.getInt("no"), data, json.optJSONObject("fou"))
        }.associateBy { it.no }.toSortedMap()
    }

    // A deterministic offline estimate. Start with the largest AP needs, and use only
    // the residual need after crediting side drops from already suggested runs.
    fun routes(missing: Map<Int, Long>): List<GrowthRoute> {
        val rates = mutableMapOf<Pair<Int, Int>, MutableMap<Int, Double>>()
        val best = mutableMapOf<Int, JSONObject>()
        val cost = mutableMapOf<Int, Double>()
        fun key(q: JSONObject) = q.getInt("questId") to q.getInt("phase")
        for ((item, amount) in missing) {
            if (amount <= 0) continue
            val choices = drops?.optJSONArray(item.toString()) ?: continue
            for (i in 0 until choices.length()) {
                val q = choices.getJSONObject(i)
                val rate = q.getDouble("rate")
                if (!rate.isFinite() || rate <= 0) continue
                rates.getOrPut(key(q)) { mutableMapOf() }[item] = rate
                if (item !in best) {
                    best[item] = q
                    cost[item] = q.getInt("ap") * amount / rate
                }
            }
        }
        val result = mutableListOf<GrowthRoute>()
        val remaining = missing.mapValues { it.value.toDouble() }.toMutableMap()
        for ((item, q) in best.entries.sortedByDescending { cost[it.key] }) {
            val need = remaining.getValue(item)
            if (need <= 1e-9) continue
            val yields = rates.getValue(key(q))
            val runs = yields.keys.filter { key(best.getValue(it)) == key(q) }
                .maxOf { ceil((remaining.getValue(it) - 1e-9) / yields.getValue(it)).toLong() }
            for ((id, rate) in yields) remaining[id] = remaining.getValue(id) - runs * rate
            val location = listOf("chapter", "spot", "name").map { q.optString(it).replace('\n', ' ') }
                .filter { it.isNotBlank() }.distinct().joinToString(" · ")
            val materials = yields.keys.joinToString("、") { items[it] ?: "#$it" }
            result.add(GrowthRoute(location, materials, runs, runs * q.getInt("ap")))
        }
        return result
    }
}

internal data class GrowthRoute(val location: String, val materials: String, val runs: Long, val ap: Long)
internal data class GrowthEquip(val no: Int, val level: Int, val limit: Int)

internal data class GrowthRow(
    val id: Int,
    val no: Int,
    val current: Map<String, Int>,
    val target: Map<String, Int> = current,
    val np: Int = 1,
    val bond: Int = 0,
) {
    val planned get() = target != current
}

internal data class GrowthPlan(
    val label: String,
    val rows: Map<Int, GrowthRow> = emptyMap(),
    val stock: Map<Int, Long> = emptyMap(),
    val equips: List<GrowthEquip> = emptyList(),
    val mysticCodes: Map<Int, Int> = emptyMap(),
    val id: UUID = UUID.randomUUID(),
) {
    val planned get() = rows.values.count { it.planned }

    fun requirements(catalog: GrowthCatalog): Map<Int, Long> {
        val result = mutableMapOf<Int, Long>()
        for (row in rows.values) {
            if (!row.planned) continue
            for (field in catalog.servants.getValue(row.no).fieldsFor(row.id)) {
                val start = row.current.getValue(field.key)
                val end = row.target.getValue(field.key)
                for (level in start until end) {
                    if (row.id != row.no && level == 0 && field.key.startsWith("append")) continue
                    val cost = field.steps[level - field.min]
                    for (item in cost.keys()) {
                        val itemId = item.toInt()
                        result[itemId] = (result[itemId] ?: 0L) + cost.getLong(item)
                    }
                }
            }
        }
        return result
    }

    fun missing(item: Int, need: Long) = (need - (stock[item] ?: 0L)).coerceAtLeast(0L)
}

// A local planner profile is deliberately separate from game accounts and task configuration.
// The only persisted fields come from the normalized model, never from a backup JSON object.
internal class GrowthStore(private val directory: File) {
    private fun file(id: UUID) = File(directory, "$id.json")

    fun save(plan: GrowthPlan) {
        val rows = JSONArray()
        for (row in plan.rows.values) rows.put(JSONObject()
            .put("id", row.id).put("no", row.no).put("np", row.np).put("bond", row.bond)
            .put("current", JSONObject(row.current)).put("target", JSONObject(row.target)))
        val cards = JSONArray()
        for (card in plan.equips) cards.put(JSONObject().put("no", card.no)
            .put("level", card.level).put("limit", card.limit))
        val doc = JSONObject().put("version", 1).put("label", plan.label)
            .put("rows", rows).put("equips", cards)
            .put("codes", JSONObject(plan.mysticCodes.mapKeys { it.key.toString() }))
            .put("stock", JSONObject(plan.stock.mapKeys { it.key.toString() }))
        directory.mkdirs()
        val temp = File.createTempFile("growth-", ".tmp", directory)
        try {
            temp.outputStream().use { it.write(doc.toString().toByteArray()); it.fd.sync() }
            check(temp.renameTo(file(plan.id)))
        } finally {
            temp.delete()
        }
    }

    fun delete(id: UUID) = check(file(id).delete())

    fun profiles(): List<Pair<UUID, String>> = directory.listFiles().orEmpty()
        .filter { it.extension == "json" }.sortedByDescending { it.lastModified() }
        .map { UUID.fromString(it.nameWithoutExtension) to JSONObject(it.readText()).getString("label") }

    fun load(id: UUID, catalog: GrowthCatalog): GrowthPlan {
        val doc = JSONObject(file(id).readText())
        require(doc.getInt("version") == 1)
        val rows = mutableMapOf<Int, GrowthRow>()
        val saved = doc.getJSONArray("rows")
        for (i in 0 until saved.length()) {
            val raw = saved.getJSONObject(i)
            val key = raw.getInt("id")
            val servant = catalog.servants.getValue(raw.getInt("no"))
            val fields = servant.fieldsFor(key)
            fun levels(values: JSONObject) = fields.associate { field ->
                field.key to values.optInt(field.key, field.min).coerceIn(field.min, field.max)
            }
            val current = levels(raw.getJSONObject("current"))
            val target = levels(raw.getJSONObject("target"))
            rows[key] = GrowthRow(key, servant.no, current, target, raw.getInt("np"), raw.getInt("bond"))
        }
        val stock = doc.getJSONObject("stock")
        val ce = doc.getJSONArray("equips")
        val cards = List(ce.length()) { index ->
            val card = ce.getJSONObject(index)
            GrowthEquip(card.getInt("no"), card.getInt("level"), card.getInt("limit"))
        }
        val codes = doc.getJSONObject("codes")
        return GrowthPlan(doc.getString("label"), rows,
            stock.keys().asSequence().associate { it.toInt() to stock.getLong(it) }, cards,
            codes.keys().asSequence().associate { it.toInt() to codes.getInt(it) }, id)
    }
}
