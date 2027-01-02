package com.aliothmoon.maafw.runner

import com.aliothmoon.maafw.config.InMemoryUserConfigurationStore
import com.aliothmoon.maafw.config.ConfigurationResolver
import com.aliothmoon.maafw.domain.*
import com.aliothmoon.maafw.i18n.UiText
import com.aliothmoon.maafw.i18n.uiTextFromProject
import com.aliothmoon.maafw.project.DirectoryProjectSource
import com.aliothmoon.maafw.project.FakeProjectRepository
import com.aliothmoon.maafw.project.ProjectLoader
import com.aliothmoon.maafw.project.ProjectLoadResult
import com.aliothmoon.maafw.project.ProjectState
import com.aliothmoon.maafw.ui.tasks.withFarmChapters
import java.io.File
import java.security.MessageDigest
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class MaaFgoTaskAdmissionTest {
    @get:Rule val temp = TemporaryFolder()
    private val id = RunConfigurationId("test")
    private val cn = ResourceDefinition("B服(小米/应用宝服)", emptyList())
    private val config = ConfiguredTask(GRAND, optionValues = mapOf("冠位固定队模式" to OptionValue.SingleCase("exchange")))
    private val repeat = "原生自动战斗_多次入口"
    private fun source(vararg tasks: ConfiguredTask) = UserConfiguration(
        activeConfigurationId = id, activeResourceName = cn.name,
        configurations = listOf(RunConfiguration(id, "配置", tasks.toList())),
    )

    private fun grand(limit: Int = 30, file: String = "甲.json") = RunPlan(
        "test", "v1", ControllerDefinition(), cn, id, listOf(
            RuntimeTask(GRAND, GRAND, listOf(buildJsonObject {
                putJsonObject(GRAND) {
                    putJsonObject("attach") {
                        put("grand_mode", "exchange")
                        put("grand_plan", file)
                        put("storm_limit", limit)
                    }
                }
                putJsonObject("全局-苹果接续-执行") {
                    putJsonObject("attach") {
                        put("android_limited", true)
                        put("slot1", "gold")
                        put("slot2", "gold")
                        put("slot3", "blue")
                        put("slot4", "none")
                        put("limit_gold", 3)
                        put("limit_blue", 2)
                        put("limit_silver", 4)
                        put("limit_copper", 4)
                    }
                }
            })),
        ),
    )

    @Test fun autoFarmUsesOnlyTheSelectedCaptureAndRequiresANewConfirmation() = runBlocking {
        val assets = File(requireNotNull(System.getenv("MAAFGO_COMPAT_ASSETS")))
        val definition = (ProjectLoader(DirectoryProjectSource(assets)).load() as ProjectLoadResult.Ready).definition
        val bytes = """{"version":1,"owner":"test","userGame":{"costMax":111,"lv":130}}""".toByteArray()
        val key = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
        val file = File(temp.root, "config/Farm/Android/$key.json")
        file.parentFile!!.mkdirs()
        file.writeBytes(bytes)
        val config = source(ConfiguredTask(AUTO_FARM, optionValues = mapOf(
            "全自动周回抓包" to OptionValue.Inputs(mapOf("capture_ref" to key)),
            "全自动周回章节" to OptionValue.SingleCase("冬木"),
            "全自动周回选关-冬木" to OptionValue.SingleCase("93000002"),
            GOAL to OptionValue.Inputs(mapOf(COUNT to "2")),
        )))
        val plan = (RunPlanBuilder.build(definition, config) as RunPlanResult.Success).plan
        val guard = TaskAdmission { temp.root }
        val first = guard.prepare(plan, config, null, RunTrigger.Overlay, emptySet())
        val confirmation = first.stop as RunLaunchResult.NeedsConfirmation
        val text = (confirmation.prompt as UiText.Verbatim).value
        assertTrue("4 AP × 2 场 = 8 AP" in text && "自动按本批所需" in text)
        assertTrue("队伍 COST 上限 · 自动 111" in text && "御主等级 130" in text)
        assertTrue("登录快照" in text && "首次导入" in text)
        assertTrue("自有从者" in text && "羁绊加成礼装" in text)
        assertFalse(key.take(8) in text || "owner" in text || ".json" in text)
        val accepted = guard.prepare(plan, config, null, RunTrigger.Overlay, setOf(confirmation.token))
        assertNull(accepted.stop)
        val attached = accepted.plan.tasks.single().pipelineOverrides.mapNotNull {
            it[AUTO_FARM]?.jsonObject?.get("attach")?.jsonObject
        }.flatMap { it.entries }.associate { it.key to it.value }
        assertEquals(JsonPrimitive("93000002"), attached["target"])
        assertEquals(JsonPrimitive(0), attached["max_ap"])
        assertEquals(JsonPrimitive(0), attached["cost_limit"])
        assertTrue(attached.getValue("capture_payload").jsonPrimitive.content.startsWith("data=G"))
        assertFalse(accepted.plan.piEnv.containsKey("PI_MAAFGO_STORM_GRANT"))
        for ((requested, actual) in listOf(117 to 111, 99 to 99)) {
            val task = config.configuration(id)!!.tasks.single()
            val limited = source(task.copy(optionValues = task.optionValues + (
                "全自动周回上限" to OptionValue.Inputs(mapOf("cost_limit" to "$requested"))
            )))
            val limitedPlan = (RunPlanBuilder.build(definition, limited) as RunPlanResult.Success).plan
            val check = guard.prepare(limitedPlan, limited, null, RunTrigger.Manual, emptySet())
                .stop as RunLaunchResult.NeedsConfirmation
            assertTrue("手动 $requested，本批使用 $actual" in (check.prompt as UiText.Verbatim).value)
        }
        file.writeText("{}")
        assertTrue(guard.prepare(plan, config, null, RunTrigger.Overlay, emptySet()).stop is RunLaunchResult.Rejected)
    }

    @Test fun autoFarmBudgetMatchesEditorCompilerAndPreflight() = runBlocking {
        val assets = File(requireNotNull(System.getenv("MAAFGO_COMPAT_ASSETS")))
        val definition = (ProjectLoader(DirectoryProjectSource(assets)).load() as ProjectLoadResult.Ready).definition
        fun configured(count: String, limit: String, cost: String = "0") = source(ConfiguredTask(AUTO_FARM, optionValues = mapOf(
            "全自动周回章节" to OptionValue.SingleCase("冬木"),
            "全自动周回选关-冬木" to OptionValue.SingleCase("93000002"),
            "全自动周回上限" to OptionValue.Inputs(mapOf("max_ap" to limit, "cost_limit" to cost)),
            GOAL to OptionValue.Inputs(mapOf(COUNT to count)),
        ))).copy(initialized = true)
        fun options(value: UserConfiguration) =
            ConfigurationResolver.resolve(definition, value).activeConfiguration!!.tasks.single().options
        val guard = TaskAdmission { temp.root }
        for (count in listOf("0", "1000", "001", "99999999999999")) {
            val value = configured(count, "99999")
            assertFalse(options(value).validForSave())
            assertTrue(RunPlanBuilder.build(definition, value) is RunPlanResult.Invalid)
        }
        for (count in listOf(1, 11, 999)) {
            val value = configured("$count", "0")
            assertTrue(options(value).validForSave())
            val computed = requireNotNull(options(value).farmBudget())
            assertTrue(computed.automatic && computed.ready)
            assertEquals(4 * count, computed.batchAP)
            assertNull(computed.suggestedLimit)
            val plan = (RunPlanBuilder.build(definition, value) as RunPlanResult.Success).plan
            val dialog = guard.prepare(plan, value, null, RunTrigger.Manual, emptySet())
                .stop as RunLaunchResult.NeedsConfirmation
            assertTrue(computed.message in (dialog.prompt as UiText.Verbatim).value)
        }
        for ((ap, cost) in listOf("-1" to "0", "100000" to "0", "00" to "0", "0" to "",
                "0" to "-1", "0" to "301", "0" to "00")) {
            val value = configured("2", ap, cost)
            assertFalse("AP=$ap COST=$cost", options(value).validForSave())
            assertTrue(RunPlanBuilder.build(definition, value) is RunPlanResult.Invalid)
        }
        assertFalse(FarmBudget("测试 · 150 AP", "999", "0").ready)
        val short = configured("2", "7", "117")
        assertFalse(options(short).validForSave())
        val budget = requireNotNull(options(short).farmBudget())
        assertTrue("还差 1 AP" in budget.message)
        assertEquals(8, budget.suggestedLimit)
        assertNull(FarmBudget("测试 · 150 AP", "999", "99999").suggestedLimit)
        val limit = options(short).single { it.name == "全自动周回上限" }
        val edited = limit.inputs.associate {
            it.name to if (it.name == "max_ap") budget.suggestedLimit.toString() else it.value
        }
        assertEquals(mapOf("max_ap" to "8", "cost_limit" to "117"), edited)
        assertEquals("7", limit.inputs.single { it.name == "max_ap" }.value)
        val small = (RunPlanBuilder.build(definition, short) as RunPlanResult.Success).plan
        assertTrue(guard.prepare(small, short, null, RunTrigger.Manual, emptySet()).stop is RunLaunchResult.Rejected)
        val exact = configured("999", "3996")
        assertTrue(options(exact).validForSave())
        assertNull(options(exact).farmBudget()?.suggestedLimit)
        val full = (RunPlanBuilder.build(definition, exact) as RunPlanResult.Success).plan
        val prompt = guard.prepare(full, exact, null, RunTrigger.Overlay, emptySet()).stop as RunLaunchResult.NeedsConfirmation
        val text = (prompt.prompt as UiText.Verbatim).value
        assertTrue("4 AP × 999 场 = 3996 AP" in text && "预算剩余 0 AP" in text && "本机 BOX" in text)
        assertFalse("下一批" in text)
    }

    @Test fun farmChaptersDisplayRealPathsAndPreserveTheSavedStage() = runBlocking {
        val assets = File(requireNotNull(System.getenv("MAAFGO_COMPAT_ASSETS")))
        val definition = (ProjectLoader(DirectoryProjectSource(assets)).load() as ProjectLoadResult.Ready).definition
        fun task(chapter: String, quest: String, count: String = "2", cap: String = "0") =
            source(ConfiguredTask(AUTO_FARM, optionValues = mapOf(
                "全自动周回章节" to OptionValue.SingleCase(chapter),
                "全自动周回选关-$chapter" to OptionValue.SingleCase(quest),
                "全自动周回风暴罐上限-94137201" to OptionValue.Inputs(mapOf("max_pods" to cap)),
                GOAL to OptionValue.Inputs(mapOf(COUNT to count)),
            ))).copy(initialized = true)
        fun resolved(value: UserConfiguration) =
            ConfigurationResolver.resolve(definition, value).activeConfiguration!!.tasks.single()
        fun path(value: UserConfiguration): List<OptionCaseState> {
            val stages = resolved(value).withFarmChapters().options.single { it.name == "全自动周回章节" }
            val section = stages.activeCases.single()
            val chapter = section.children.single().activeCases.single()
            val quest = chapter.children.single().activeCases.single()
            return listOf(section, chapter, quest)
        }
        val original = task("冬木", "93000002")
        val old = path(original)
        assertEquals("主线 1", old[0].label)
        assertEquals("冬木", old[1].name)
        assertEquals("93000002", old[2].name)
        assertTrue(resolved(original).options.validForSave())

        val guard = TaskAdmission { temp.root }
        suspend fun review(value: UserConfiguration): RunLaunchResult? {
            val plan = (RunPlanBuilder.build(definition, value) as RunPlanResult.Success).plan
            return guard.prepare(plan, value, null, RunTrigger.Overlay, emptySet()).stop
        }
        val ready = task("OrdealCall", "94137201", cap = "2")
        assertEquals(listOf("白纸化地球", "阿拉伯半岛", "赏金猎人数光年 · 风暴罐 × 1 · 40 AP"), path(ready).map { it.label })
        assertTrue(resolved(ready).options.validForSave())
        val confirmation = review(ready) as RunLaunchResult.NeedsConfirmation
        val detail = (confirmation.prompt as UiText.Verbatim).value
        assertTrue("40 AP × 2 场 = 80 AP" in detail)
        assertTrue("使用 2 个风暴罐" in detail && "不会兑换" in detail)
        for (unsafe in listOf(task("OrdealCall", "94137201"), task("OrdealCall", "94137201", cap = "1"),
            task("OrdealCall", "94137201", "10", "9"), task("OrdealCall", "94137202", cap = "2"))) {
            assertFalse(resolved(unsafe).options.validForSave())
            assertTrue(review(unsafe) is RunLaunchResult.Rejected)
        }
    }

    @Test fun refillEditsKeepProgressAndTheLastBatchStillRequiresApproval() = runBlocking {
        val assets = File(requireNotNull(System.getenv("MAAFGO_COMPAT_ASSETS")))
        val definition = (ProjectLoader(DirectoryProjectSource(assets)).load() as ProjectLoadResult.Ready).definition
        val original = ConfiguredTask("日常战斗", optionValues = mapOf(
            GOAL to OptionValue.Inputs(mapOf(COUNT to "1200")),
            "吃苹果" to OptionValue.SingleCase("none"),
        ))
        val stored = source(original).copy(initialized = true)
        val key = stored.taskKey(id, original.instanceId)
        val drafts = TaskDrafts()
        val guard = TaskAdmission(drafts) { temp.root }
        fun preview() = drafts.changes.value.preview(stored)
        suspend fun admit(token: ConfirmToken? = null): Admission {
            val current = preview().config
            val plan = (RunPlanBuilder.build(definition, current) as RunPlanResult.Success).plan
            return guard.prepare(plan, current, null, RunTrigger.Overlay, setOfNotNull(token))
        }
        drafts.completed(Batch(key, original, "receipt"))
        drafts.edit(stored, key, "吃苹果", OptionValue.SingleCase("limited"))
        drafts.edit(stored, key, "本次苹果使用上限", OptionValue.Inputs(mapOf("limit_gold" to "2")))
        assertEquals("201", preview().remaining[original.instanceId])
        assertTrue(admit().stop is RunLaunchResult.Rejected)
        assertTrue(drafts.changes.value.preview(stored.copy(activeResourceName = "日服")).remaining.isEmpty())
        drafts.fillRemaining(stored, key.copy(controller = "other"))
        assertEquals("201", preview().remaining[original.instanceId])
        drafts.edit(stored, key, "队伍", OptionValue.SingleCase("other"))
        assertTrue(preview().remaining.isEmpty())
        assertTrue("暂停" in preview().notices.getValue(original.instanceId))
        drafts.clear(key)
        assertEquals("201", preview().remaining[original.instanceId])
        drafts.fillRemaining(stored, key)
        drafts.edit(stored, key, "吃苹果", OptionValue.SingleCase("limited"))
        drafts.edit(stored, key, "本次苹果使用上限", OptionValue.Inputs(mapOf("limit_gold" to "2")))
        val confirm = admit().stop as RunLaunchResult.NeedsConfirmation
        val text = (confirm.prompt as UiText.Verbatim).value
        for (expected in listOf("总目标 1200 场", "已完成 999 场", "本批最多 201 场", "剩余 0 场", "金苹果 2 次"))
            assertTrue(expected, expected in text)
        drafts.edit(stored, key, "本次苹果使用上限", OptionValue.Inputs(mapOf("limit_gold" to "3")))
        assertTrue(admit(confirm.token).stop is RunLaunchResult.Rejected)
        val fresh = admit().stop as RunLaunchResult.NeedsConfirmation
        val run = admit(fresh.token)
        assertNull(run.stop)
        val last = requireNotNull(run.batch)
        assertEquals("201", last.runCount)
        assertEquals(last.receipt, run.plan.piEnv["PI_MAAFGO_BATCH_ID"])
        assertTrue(run.clearProgress.isEmpty())
        drafts.clearProgress(run.clearProgress)
        drafts.submitted(last)
        assertFalse(guard.completed(last, ExecutionResult.Cancelled(emptyList())))
        val notice = preview().notices.getValue(original.instanceId)
        assertTrue("已确认完成 999 场" in notice && "尚未核实" in notice)
        val retry = admit().stop as RunLaunchResult.NeedsConfirmation
        assertTrue("避免重复出击" in (retry.prompt as UiText.Verbatim).value)
        val retried = requireNotNull(admit(retry.token).batch)
        assertNotEquals(last.receipt, retried.receipt)
        drafts.submitted(retried)
        val success = ExecutionResult.Completed(listOf(TaskResult(original.taskName, true)))
        val file = File(temp.root, "log/maafgo-batch-${retried.receipt}.ok")
        file.parentFile!!.mkdirs()
        file.writeText("999")
        assertFalse(guard.completed(retried, success))
        file.writeText("201")
        assertTrue(guard.completed(retried, success))
        drafts.completed(retried)
        assertTrue(preview().notices.isEmpty())
    }

    @Test fun multipleBatchesKeepTheInitialTotalAndNeverCarryOverToADifferentTarget() {
        val task = ConfiguredTask("日常战斗", optionValues = mapOf(
            GOAL to OptionValue.Inputs(mapOf(COUNT to "2200")),
        ))
        val initial = source(task)
        val key = initial.taskKey(id, task.instanceId)
        val drafts = TaskDrafts()
        val first = Batch(key, task, "first")
        drafts.completed(first)
        drafts.fillRemaining(initial, key)
        val next = drafts.changes.value.preview(initial).config
        drafts.clear(key)
        val second = Batch(key, next.configuration(id)!!.tasks.single(), "second", first.total, first.receipt)
        drafts.submitted(second)
        val pending = drafts.changes.value.preview(next)
        assertTrue("已确认完成 999 场" in pending.notices.getValue(task.instanceId))
        assertEquals("1201", first.remaining)
        assertEquals("1998", second.completed)
        assertEquals("202", second.remaining)
        drafts.completed(second)
        drafts.completed(second.copy(receipt = "late"))
        assertEquals("second", drafts.changes.value.batches.getValue(key).receipt)
        drafts.edit(next, key, "苹果优先级1", OptionValue.SingleCase("silver"))
        val changed = drafts.changes.value.preview(next).config
        drafts.clear(key)
        assertEquals("202", drafts.changes.value.preview(changed).remaining[task.instanceId])
        drafts.edit(changed, key, GOAL, OptionValue.Inputs(mapOf(COUNT to "3")))
        val different = drafts.changes.value.preview(changed)
        assertTrue(different.remaining.isEmpty())
        assertTrue("暂停" in different.notices.getValue(task.instanceId))
        assertTrue(drafts.changes.value.preview(changed.copy(activeControllerName = "other")).notices.isEmpty())
    }

    @Test fun scheduleReadsSavedSettingsWhileManualConfirmationIsPending() = runBlocking {
        val assets = File(requireNotNull(System.getenv("MAAFGO_COMPAT_ASSETS")))
        val definition = (ProjectLoader(DirectoryProjectSource(assets)).load() as ProjectLoadResult.Ready).definition
        fun saved(count: String) = source(ConfiguredTask(
            "日常战斗", instanceId = "daily", optionValues = mapOf(
                GOAL to OptionValue.Inputs(mapOf(COUNT to count)),
                "吃苹果" to OptionValue.SingleCase("none"),
            ),
        )).copy(initialized = true)
        val original = saved("7")
        val store = InMemoryUserConfigurationStore(original)
        val calls = mutableListOf<RunPlan>()
        val runner = object : RunnerPort {
            override val state = MutableStateFlow(RunnerState())
            override val events = emptyFlow<RunnerEventEnvelope>()
            override suspend fun start(plan: RunPlan, executionId: String): RunnerCommandResult {
                calls += plan
                return RunnerCommandResult.Rejected(uiTextFromProject("dry run"))
            }
            override suspend fun stop() = RunnerCommandResult.Accepted
        }
        val launcher = RunLauncher(
            projectRepository = FakeProjectRepository(ProjectState.Ready(definition, emptyList())),
            configurationStore = store, runnerPort = runner, prechecks = emptyList(), hooks = emptyList(),
            runMode = { RunMode.BACKGROUND }, scope = this, journal = DiscardingRunJournal,
            renderText = { it.toString() },
        )
        val key = original.taskKey(id, "daily")
        launcher.taskDrafts.edit(original, key, GOAL, OptionValue.Inputs(mapOf(COUNT to "2222000000000000000000000")))
        launcher.taskDrafts.edit(original, key, "吃苹果", OptionValue.SingleCase("gold"))
        val trigger = RunTrigger.Schedule("alarm")
        val prompt = launcher.launch(RunTrigger.Manual) as RunLaunchResult.NeedsConfirmation
        fun RunPlan.setting(node: String, field: String): JsonElement? =
            tasks.single().pipelineOverrides.mapNotNull {
                (it[node] as? JsonObject)?.get("attach")?.jsonObject?.get(field)
            }.lastOrNull()

        launcher.launch(trigger)
        val scheduled = calls.single()
        assertEquals(JsonPrimitive(7), scheduled.setting(repeat, COUNT))
        assertNull(scheduled.setting("全局-苹果接续-执行", "preferred"))
        assertNull(scheduled.piEnv["PI_MAAFGO_BATCH_ID"])

        launcher.launch(RunTrigger.Manual, setOf(prompt.token))
        assertEquals(2, calls.size)
        assertEquals(JsonPrimitive(999), calls.last().setting(repeat, COUNT))
        assertEquals(JsonPrimitive("gold"), calls.last().setting("全局-苹果接续-执行", "preferred"))
        assertNotNull(calls.last().piEnv["PI_MAAFGO_BATCH_ID"])
        assertEquals(original, store.current)

        store.update { saved("3100") }
        assertTrue(launcher.launch(trigger) is RunLaunchResult.Rejected)
        assertEquals(2, calls.size)
    }

    @Test fun draftNeverLeaksBetweenTasksResourcesOrConfigurations() {
        val one = ConfiguredTask("自由本")
        val two = ConfiguredTask("自由本")
        val persisted = source(one, two)
        val draft = TaskDrafts()
        val key = persisted.taskKey(id, one.instanceId)
        val unfinished = OptionValue.Inputs(mapOf(COUNT to ""))
        draft.edit(persisted, key, GOAL, unfinished)
        val snapshot = draft.changes.value
        val view = snapshot.preview(persisted)
        assertEquals(setOf(one.instanceId), view.drafts)
        assertEquals(unfinished, view.config.configuration(id)!!.tasks.first().optionValues[GOAL])
        assertEquals(two, view.config.configuration(id)!!.tasks.last())
        assertTrue(snapshot.preview(persisted.copy(activeResourceName = "日服")).drafts.isEmpty())
        assertTrue(snapshot.preview(persisted.copy(activeConfigurationId = RunConfigurationId("second"))).drafts.isEmpty())
        assertTrue(one.optionValues.isEmpty())
        draft.clear(key)
        assertEquals(persisted, draft.changes.value.preview(persisted).config)
    }

    @Test fun confirmationBindsBytesOptionsAndSingleTaskAndCanOnlyBeUsedOnce() = runBlocking {
        val root = temp.root
        val file = File(root, "config/Battle/甲.json")
        file.parentFile!!.mkdirs()
        file.writeText("""{"team":{},"_maaFarm":{"test":1}}""")
        val guard = TaskAdmission { root }
        val stored = source(config)
        val plan = grand()
        suspend fun review(): Set<ConfirmToken> {
            val prompt = guard.prepare(plan, stored, null, RunTrigger.Manual, emptySet())
            assertTrue(prompt.plan.piEnv.isEmpty())
            return setOf((prompt.stop as RunLaunchResult.NeedsConfirmation).token)
        }
        suspend fun denied(input: RunPlan, trigger: RunTrigger, tokens: Set<ConfirmToken> = emptySet()) {
            val result = guard.prepare(input, stored, null, trigger, tokens)
            assertTrue(result.stop is RunLaunchResult.Rejected)
            assertNull(result.plan.piEnv["PI_MAAFGO_STORM_GRANT"])
        }
        denied(plan, RunTrigger.Overlay, review())
        denied(plan, RunTrigger.Schedule("automatic"))
        denied(plan.copy(tasks = plan.tasks + plan.tasks), RunTrigger.Manual)
        denied(grand(41), RunTrigger.Manual)
        denied(grand(file = "../a.json"), RunTrigger.Manual)
        denied(plan.copy(resource = ResourceDefinition("日服", emptyList())), RunTrigger.Manual)
        denied(grand(12), RunTrigger.Manual, review())
        val changed = review()
        file.writeText("""{"team":{},"_maaFarm":{"test":2}}""")
        denied(plan, RunTrigger.Manual, changed)
        val approval = review()
        val run = guard.prepare(plan, stored, null, RunTrigger.Manual, approval)
        assertNull(run.stop)
        val grant = Json.parseToJsonElement(run.plan.piEnv.getValue("PI_MAAFGO_STORM_GRANT")).jsonObject
        assertEquals(JsonPrimitive(30), grant["limit"])
        assertEquals(Json.parseToJsonElement("""{"gold":3,"blue":2}"""), grant["apples"])
        val digest = MessageDigest.getInstance("SHA-256").digest(file.readBytes()).joinToString("") { "%02x".format(it) }
        assertEquals(JsonPrimitive(digest), grant["sha256"])
        val override = run.plan.tasks.single().pipelineOverrides.last()
        assertTrue(override[GRAND]!!.jsonObject["attach"]!!.jsonObject["grand_payload"]!!.jsonPrimitive.content.startsWith("data=G"))
        denied(plan, RunTrigger.Manual, approval)
    }

    @Test fun generatedGrandOptionsNeedAnOverlayReceiptAndContainNoAuthorityBeforeConfirmation() = runBlocking {
        val assets = File(requireNotNull(System.getenv("MAAFGO_COMPAT_ASSETS")))
        val definition = (ProjectLoader(DirectoryProjectSource(assets)).load() as ProjectLoadResult.Ready).definition
        val file = File(temp.root, "config/Battle/测试.json")
        file.parentFile!!.mkdirs()
        file.writeText("""{"team":{},"_maaFarm":{}}""")
        val options = mapOf(
            "冠位固定队模式" to OptionValue.SingleCase("exchange"),
            "冠位固定队方案" to OptionValue.Inputs(mapOf("chaldea_import_source" to file.name)),
            "清罐兑换上限" to OptionValue.Inputs(mapOf("storm_limit" to "23")),
            "冠位固定队补体" to OptionValue.SingleCase("limited"),
            "本次苹果使用上限" to OptionValue.Inputs(mapOf("limit_gold" to "3", "limit_blue" to "5")),
            GOAL to OptionValue.Inputs(mapOf(COUNT to "1002")),
        )
        val stored = source(config.copy(optionValues = options))
        val plan = (RunPlanBuilder.build(definition, stored) as RunPlanResult.Success).plan
        val guard = TaskAdmission { temp.root }
        val prompt = guard.prepare(plan, stored, null, RunTrigger.Overlay, emptySet())
        assertNull(prompt.plan.piEnv["PI_MAAFGO_STORM_GRANT"])
        val confirmation = prompt.stop as RunLaunchResult.NeedsConfirmation
        val text = (confirmation.prompt as UiText.Verbatim).value
        for (expected in listOf("23 个风暴罐", "230 个绿方块", "32 场", "金苹果 3 次", "蓝苹果 5 次", file.name)) {
            assertTrue("确认框缺少 $expected", expected in text)
        }
        val run = guard.prepare(plan, stored, null, RunTrigger.Overlay, setOf(confirmation.token))
        assertNull(run.stop)
        assertNull(run.batch)
        val grant = Json.parseToJsonElement(run.plan.piEnv.getValue("PI_MAAFGO_STORM_GRANT")).jsonObject
        assertEquals(JsonPrimitive(file.name), grant["plan"])
        assertEquals(JsonPrimitive(23), grant["limit"])
        assertEquals(Json.parseToJsonElement("""{"gold":3,"blue":5}"""), grant["apples"])
        val ordinary = source(config.copy(optionValues = options + mapOf(
            "冠位固定队模式" to OptionValue.SingleCase("repeat"),
            GOAL to OptionValue.Inputs(mapOf(COUNT to "4")),
        )))
        val repeatPlan = (RunPlanBuilder.build(definition, ordinary) as RunPlanResult.Success).plan
        val regular = guard.prepare(repeatPlan, ordinary, null, RunTrigger.Overlay, emptySet())
        assertNull(regular.stop)
        assertNull(regular.plan.piEnv["PI_MAAFGO_STORM_GRANT"])
        assertTrue(regular.plan.tasks.single().pipelineOverrides.last()[GRAND]!!.jsonObject["attach"]!!.jsonObject.containsKey("grand_payload"))
    }

    @Test fun largeGoalEntersBuilderAsOneBatchAndRequiresACompleteReceipt() = runBlocking {
        val task = ConfiguredTask("自由本", optionValues = mapOf(
            GOAL to OptionValue.Inputs(mapOf(COUNT to "1000000000000000000000000000007")),
        ))
        val definition = ProjectDefinition(
            name = "test", version = "v1", resources = listOf(cn), groups = emptyList(), templates = emptyList(),
            tasks = listOf(TaskDefinition(task.taskName, task.taskName, description = null,
                groups = emptyList(), optionNames = listOf(GOAL), pipelineOverride = JsonObject(emptyMap()),
                controllers = emptyList(), resources = emptyList(), defaultCheck = false)),
            options = mapOf(GOAL to OptionDefinition.Input(
                GOAL, GOAL, null,
                listOf(InputFieldDefinition(COUNT, PipelineType.IntType, "1", Regex("[1-9][0-9]{0,2}"), null, null)),
                buildJsonObject { putJsonObject(repeat) { putJsonObject("attach") { put(COUNT, "{battle_count}") } } },
            )),
        )
        val persisted = source(task)
        val built = (RunPlanBuilder.build(definition, persisted) as RunPlanResult.Success).plan
        val run = built.tasks.single()
        assertEquals(JsonPrimitive(999), run.pipelineOverrides.single()[repeat]!!.jsonObject["attach"]!!.jsonObject[COUNT])
        val guard = TaskAdmission { temp.root }
        val spending = buildJsonObject {
            putJsonObject("全局-苹果接续-执行") { putJsonObject("attach") { put("preferred", "colorful") } }
        }
        val withStone = built.copy(tasks = listOf(run.copy(pipelineOverrides = run.pipelineOverrides + spending)))
        val warning = guard.prepare(withStone, persisted, null, RunTrigger.Manual, emptySet())
        val warningText = (warning.stop as RunLaunchResult.NeedsConfirmation).prompt as UiText.Verbatim
        assertTrue("圣晶石" in warningText.value && "无独立次数上限" in warningText.value)
        val prompt = guard.prepare(built, persisted, null, RunTrigger.Manual, emptySet())
        val confirmation = prompt.stop as RunLaunchResult.NeedsConfirmation
        val text = (confirmation.prompt as UiText.Verbatim).value
        assertTrue("总目标 1000000000000000000000000000007 场" in text)
        assertTrue("本批最多 999 场" in text)
        assertTrue("只用自然 AP" in text)
        assertTrue("剩余 999999999999999999999999999008 场" in text)
        val ok = confirmation.token
        val accepted = guard.prepare(built, persisted, null, RunTrigger.Manual, setOf(ok))
        val batch = requireNotNull(accepted.batch)
        assertEquals(batch.receipt, accepted.plan.piEnv["PI_MAAFGO_BATCH_ID"])
        val success = ExecutionResult.Completed(listOf(TaskResult(task.taskName, true)))
        val receipt = File(temp.root, "log/maafgo-batch-${batch.receipt}.ok")
        receipt.parentFile!!.mkdirs()
        assertFalse(guard.completed(batch, success))
        receipt.writeText("998")
        assertFalse(guard.completed(batch, success))
        receipt.writeText("999")
        assertFalse(guard.completed(batch, ExecutionResult.Cancelled(emptyList())))
        receipt.writeText("999")
        assertTrue(guard.completed(batch, success))
        assertFalse(guard.completed(batch, success))
        val drafts = TaskDrafts()
        drafts.completed(batch)
        drafts.fillRemaining(persisted, batch.key)
        val next = drafts.changes.value.preview(persisted)
        assertTrue(next.remaining.isEmpty())
        val remainder = next.config.configuration(id)!!.tasks.single().largeGoal()
        assertEquals("999999999999999999999999999008", remainder)
    }
}
