package com.aliothmoon.maafw.ui.settings

import java.io.ByteArrayOutputStream
import java.io.File
import java.nio.file.Files
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import org.json.JSONObject

// Standalone JVM checks against the APK catalog. Run at the repo root with ORG_JSON_JAR set:
// kotlinc -cp "$ORG_JSON_JAR" Android/laplace/Growth{Import,Plan}.kt Android/laplace/test/*.kt -d /tmp/growth-tests.jar
// kotlin -cp "$ORG_JSON_JAR:/tmp/growth-tests.jar" com.aliothmoon.maafw.ui.settings.GrowthPlanTestKt
private val userData = """
{
  "version": 4, "curUserKey": 2,
  "users": [
    {"region":"jp","servants":{}},
    {"region":"cn","servants":{},"items":{"1":8}},
    {
      "region":"CN","name":"temporary-name","id":"private-account-id",
      "battleSim":{"token":"private-token"},"curSvtPlanNo":1,
      "servants":{
        "309":{"cur":{"favorite":true,"ascension":1,"skills":[1,2,3],"appendSkills":[0,1,0],"npLv":4},"bond":8},
        "2":{"cur":{"favorite":false}},
        "99999":{"cur":{"favorite":true}},
        "10030901":{"cur":{"favorite":true}}
      },
      "dupServantMapping":{"10030901":309},
      "items":{"1":4000000000,"6511":6,"70400001":30,"99999999":4},
      "itemsLeft":{"6511":0},
      "craftEssences":{"191":{"status":2,"lv":80,"limitCount":4},"192":{"status":1}},
      "mysticCodes":{"1":10,"20":0},
      "plans":[{},{"title":"temporary-plan","servants":{
        "309":{"ascension":2,"skills":[2,1,1],"appendSkills":[1,1,0,0,1]},
        "10030901":{"skills":[2,1,1],"appendSkills":[1],"bondLimit":11,"costumes":{"704030":1}}
      }}]
    }
  ]
}
""".trimIndent()

private fun zip(vararg entries: Pair<String, ByteArray>): ByteArray {
    val bytes = ByteArrayOutputStream()
    ZipOutputStream(bytes).use {
        for ((name, data) in entries) {
            it.putNextEntry(ZipEntry(name))
            it.write(data)
            it.closeEntry()
        }
    }
    return bytes.toByteArray()
}

private fun rejected(bytes: ByteArray) {
    check(runCatching { GrowthBackup.read(bytes.inputStream()) }.isFailure)
}

fun main() {
    val db = GrowthCatalog(JSONObject(File("agent/modules/enhancement/growth_cn.json").readText()))
    val complete = GrowthPlan("Max", db.servants.mapValues { (no, servant) ->
        GrowthRow(no, no, servant.initial(), servant.fields.associate { it.key to it.max })
    })
    val total = complete.requirements(db)
    check(total.getValue(1) > Int.MAX_VALUE && total.keys.all { it in db.items })
    check(db.routes(total).all { it.runs > 0 && it.ap > 0 })
    val json = userData.toByteArray()
    val archive = zip("ignore.json" to byteArrayOf(), "backup/userdata.json" to json)
    for (input in listOf(json, archive)) {
        val backup = GrowthBackup.read(input.inputStream())
        check(backup.accounts.size == 2 && backup.selected == 1)
        val account = backup.accounts[backup.selected]
        check(account.selected == 1 && account.titles[1].contains("temporary-plan"))
        check(backup.accounts.first().preview(db, 0).plan.stock[1] == 8L)
        check(account.preview(db, 0).plan.requirements(db).isEmpty())
        val preview = account.preview(db, 1)
        val plan = preview.plan
        check(preview.skipped == 1 && plan.planned == 2 && plan.rows.size == 2)
        check(plan.equips == listOf(GrowthEquip(191, 80, 4)) && plan.mysticCodes == mapOf(1 to 10))
        check(plan.stock.size == 3 && plan.stock[1] == 4_000_000_000L)
        val row = plan.rows.getValue(309)
        check(row.bond == 8 && row.np == 4 && row.target["skill2"] == 2)
        val costs = plan.requirements(db)
        check(costs == mapOf(1 to 700000L, 7007 to 12L, 6511 to 8L, 6007 to 10L, 70400001 to 240L)) { costs }
        check(plan.missing(1, costs.getValue(1)) == 0L)
        check(plan.missing(70400001, costs.getValue(70400001)) == 210L)
        check(plan.missing(6511, costs.getValue(6511)) == 2L)
        check(db.routes(mapOf(6511 to 2L)).single().ap > 0)
        check(db.routes(mapOf(6511 to 0L, 70400001 to 210L)).isEmpty())
        val merged = db.routes(mapOf(6001 to 5L, 7001 to 5L)).single()
        check(merged.runs == 10L && merged.ap == 100L)
        val extra = row.copy(target = row.current + mapOf(
            "grail" to 6, "bondLimit" to 11, "costume704030" to 1, "fouHp" to 3,
        ))
        val more = plan.copy(rows = mapOf(309 to extra)).requirements(db)
        check(more[1] == 83_000_000L && more[70400001] == 30L && more[7999] == 6L)
        check(more[1000] == 1L && more[9570400] == 3L && more[6526] == 5L)
        val directory = Files.createTempDirectory("growth-test").toFile()
        try {
            val store = GrowthStore(directory)
            store.save(plan)
            val second = account.preview(db, 0).plan
            store.save(second)
            check(store.profiles().size == 2 && store.load(plan.id, db) == plan)
            val update = plan.copy(stock = plan.stock + (6511 to 9L))
            store.save(update)
            check(store.load(plan.id, db) == update && store.load(second.id, db) == second)
            check(directory.listFiles()!!.none {
                val text = it.readText()
                "private-" in text || "temporary-" in text || "battleSim" in text
            })
            store.delete(plan.id)
            check(store.profiles().single().first == second.id)
        } finally {
            directory.deleteRecursively()
        }
    }

    val legacy = """{"region":"cn","servants":{"309":{"cur":{"favorite":true}}},
        "svtPlanGroups":[{"309":{"ascension":1}}]}"""
    val account = GrowthBackup.read(legacy.byteInputStream()).accounts.single()
    check(account.preview(db, 0).plan.requirements(db)[1] == 100000L)
    rejected("""{"region":"jp","servants":{}}""".toByteArray())
    rejected(zip("../userdata.json" to json))
    rejected(zip("userdata.json" to json, "also/userdata.json" to json))
    rejected(zip("settings.json" to json))
    rejected(zip("userdata.json" to ByteArray(16 * 1024 * 1024 + 1)))
    rejected(zip("ignore" to ByteArray(64 * 1024 * 1024), "userdata.json" to json))
    rejected(("[".repeat(70) + "]".repeat(70)).toByteArray())
    rejected(json + "[]".toByteArray())
    println("Growth planner checks passed (${db.servants.size} servants, ${db.items.size} items)")
}
