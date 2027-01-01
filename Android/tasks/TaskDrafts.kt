package com.aliothmoon.maafw.runner

import com.aliothmoon.maafw.domain.ConfiguredTask
import com.aliothmoon.maafw.domain.OptionEditorState
import com.aliothmoon.maafw.domain.OptionValue
import com.aliothmoon.maafw.domain.RunConfigurationId
import com.aliothmoon.maafw.domain.UserConfiguration
import com.aliothmoon.maafw.domain.validateInputCandidate
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import java.math.BigInteger

internal const val GOAL = "原生自动战斗次数"
internal const val COUNT = "battle_count"
internal const val GRAND = "国服冠位固定队"

private val positive = Regex("[1-9][0-9]*")

/** Keep arbitrary precision on the phone. Only a single bounded job enters MaaFramework. */
internal fun batchInput(option: String, field: String, value: String): String =
    if (option == GOAL && field == COUNT && value.length > 3 && positive.matches(value)) "999" else value

/** Editor and compiled labels both end in the verified stage cost ("… · 4 AP"). */
internal class FarmBudget(stage: String?, rawCount: String?, rawLimit: String?, rawPods: String? = null) {
    private val ap = stage?.let { Regex(" · ([1-9][0-9]{0,4}) AP$").find(it)?.groupValues?.get(1)?.toInt() }
    val count = rawCount?.toIntOrNull()?.takeIf { it in 1..999 && it.toString() == rawCount }
    private val required = if (count != null && ap != null) count * ap else null
    val automatic = rawLimit == "0"
    val batchAP = required?.takeIf { it <= 99999 }
    private val limit = if (automatic) batchAP else
        rawLimit?.toIntOrNull()?.takeIf { it in 1..99999 && it.toString() == rawLimit }
    val suggestedLimit = batchAP?.takeIf { it != limit }
    val apReady = required != null && limit != null && required <= limit
    private val podLimit = rawPods?.toIntOrNull()?.takeIf { it in 0..9 && it.toString() == rawPods }
    val podsReady = rawPods == null || count != null && podLimit != null && count <= podLimit
    val ready = apReady && podsReady
    val podMessage = when {
        rawPods == null || count == null -> null
        count > 9 -> "每场需要 1 个风暴罐，库存上限 9 个，请减少场数。"
        !podsReady -> "本批需要 $count 个风暴罐，请核对并设置库存使用上限。"
        else -> "本批使用 $count 个风暴罐，上限 $podLimit 个。只用库存，不会兑换。"
    }
    val apMessage = when {
        count == null -> "全自动周回每批只能运行 1～999 场，请修改次数。"
        required == null -> "无法确认单场 AP，请重新选关。"
        required > 99999 -> "本批需要 $required AP，超过上限 99999 AP，请减少场数。"
        automatic -> "$ap AP × $count 场 = $required AP，自动按本批所需设置上限。"
        limit == null -> "本批需要 $required AP，请填写 1～99999 的自然 AP 上限或恢复自动。"
        else -> "$ap AP × $count 场 = $required AP，上限 $limit AP。" +
            if (apReady) "预算剩余 " + (limit - required) + " AP。"
            else "还差 " + (required - limit) + " AP，请减少场数或核对上限。"
    }
    val message = listOfNotNull(apMessage, podMessage).joinToString("\n")
}

internal fun List<OptionEditorState>.farmBudget(): FarmBudget? {
    val chapter = firstOrNull { it.name == "全自动周回章节" } ?: return null
    val stage = chapter.activeCases.singleOrNull()?.children?.singleOrNull()?.activeCases?.singleOrNull()
    fun field(option: String, name: String) =
        firstOrNull { it.name == option }?.inputs?.firstOrNull { it.name == name }?.value
    val pods = stage?.children?.firstOrNull { it.name == "全自动周回风暴罐上限-${stage.name}" }
        ?.inputs?.singleOrNull { it.name == "max_pods" }?.value
    return FarmBudget(stage?.label, field(GOAL, COUNT), field("全自动周回上限", "max_ap"), pods)
}

internal fun List<OptionEditorState>.validForSave(): Boolean {
    val budget = farmBudget()
    if (budget?.ready == false) return false
    return all { option ->
        !option.belowMinCount && option.inputs.all { field ->
            val raw = if (budget != null) field.value else batchInput(option.name, field.name, field.value)
            validateInputCandidate(field.pipelineType, field.verify, raw)
        } && option.activeCases.all { it.children.validForSave() }
    }
}

internal data class TaskKey(
    val config: RunConfigurationId,
    val instance: String,
    val resource: String?,
    val controller: String?,
)

internal fun UserConfiguration.taskKey(id: RunConfigurationId, instance: String) =
    TaskKey(id, instance, activeResourceName, activeControllerName)

internal data class TaskPreview(
    val config: UserConfiguration,
    val drafts: Set<String> = emptySet(),
    val remaining: Map<String, String> = emptyMap(),
    val notices: Map<String, String> = emptyMap(),
)

internal fun ConfiguredTask.largeGoal(): String? {
    if (taskName == GRAND && (optionValues["冠位固定队模式"] as? OptionValue.SingleCase)?.case == "exchange") {
        return null
    }
    val raw = (optionValues[GOAL] as? OptionValue.Inputs)?.values?.get(COUNT) ?: return null
    return raw.takeIf { it.length > 3 && positive.matches(it) }
}

internal data class Batch(
    val key: TaskKey,
    val task: ConfiguredTask,
    val receipt: String,
    val total: String = requireNotNull(task.largeGoal()),
    val previousReceipt: String? = null,
    val unverified: Boolean = false,
) {
    private val goal = BigInteger((task.optionValues.getValue(GOAL) as OptionValue.Inputs).values.getValue(COUNT))
    val runCount: String = goal.min(BigInteger.valueOf(999)).toString()
    val remaining: String = (goal - BigInteger(runCount)).toString()
    val completed: String = (BigInteger(total) - BigInteger(remaining)).toString()
    val progress: String get() = if (unverified)
        "总目标 $total 场，已确认完成 $completed 场。$retryNotice"
    else "总目标 $total 场，已完成 $completed 场，剩余 $remaining 场。"
    val retryNotice: String get() = "续批结果尚未核实，未扣除可能已完成的场次。请对照游戏记录调整次数，避免重复出击。"

    // Only refill controls may change between batches. Never reuse approvals or spending limits.
    private fun ConfiguredTask.target() = copy(optionValues = optionValues - refillOptions)

    fun matches(candidate: ConfiguredTask): Boolean = task.target() == candidate.target()
    fun continued(candidate: ConfiguredTask): Boolean =
        task.target().copy(optionValues = task.target().optionValues +
            (GOAL to OptionValue.Inputs(mapOf(COUNT to remaining)))) == candidate.target()

    private companion object {
        val refillOptions = setOf("吃苹果", "冠位固定队补体", "本次苹果使用上限", "苹果优先级1",
            "苹果优先级2", "苹果优先级3", "苹果优先级4", "铜苹果一次拉满", "消耗完后吃其他苹果")
    }
}

internal data class DraftState(
    val edits: Map<TaskKey, Map<String, OptionValue>> = emptyMap(),
    val batches: Map<TaskKey, Batch> = emptyMap(),
    val filled: Set<TaskKey> = emptySet(),
) {
    fun preview(source: UserConfiguration): TaskPreview {
        val active = source.configuration(source.activeConfigurationId) ?: return TaskPreview(source)
        if (edits.isEmpty() && batches.isEmpty()) return TaskPreview(source)
        val unsaved = mutableSetOf<String>()
        val remaining = mutableMapOf<String, String>()
        val notices = mutableMapOf<String, String>()
        val tasks = active.tasks.map { saved ->
            val key = source.taskKey(active.id, saved.instanceId)
            val patch = edits[key].orEmpty()
            val edited = if (patch.isEmpty()) saved else {
                unsaved += saved.instanceId
                saved.copy(optionValues = saved.optionValues + patch)
            }
            val batch = batches[key]
            if (batch != null) {
                notices[saved.instanceId] = batch.progress + when {
                    batch.matches(edited) -> {
                        remaining[saved.instanceId] = batch.remaining
                        "请先填入剩余场数。"
                    }
                    key in filled && batch.continued(edited) -> "已填入剩余场数，启动前请核对补体额度。"
                    else -> "目标或任务设置已改变，原进度暂停。恢复原设置可继续，启动新任务将清除原进度。"
                }
            }
            edited
        }
        val merged = if (unsaved.isEmpty()) source else source.copy(
            configurations = source.configurations.map { if (it.id == active.id) it.copy(tasks = tasks) else it },
        )
        return TaskPreview(merged, unsaved, remaining, notices)
    }
}

/** Owned by one application session. No file, preferences or saved-state handles. */
internal class TaskDrafts {
    val changes = MutableStateFlow(DraftState())

    fun edit(source: UserConfiguration, key: TaskKey, name: String, value: OptionValue) {
        val task = source.configuration(key.config)?.tasks?.singleOrNull { it.instanceId == key.instance } ?: return
        changes.update { state ->
            val previous = state.edits[key].orEmpty()
            val patch = if (task.optionValues[name] == value) previous - name else previous + (name to value)
            state.copy(
                edits = if (patch.isEmpty()) state.edits - key else state.edits + (key to patch),
            )
        }
    }

    fun clear(key: TaskKey) {
        changes.update { it.copy(edits = it.edits - key) }
    }

    fun clearProgress(keys: Set<TaskKey>) {
        if (keys.isNotEmpty()) changes.update { it.copy(batches = it.batches - keys, filled = it.filled - keys) }
    }

    // Until the new receipt is verified, keep the last confirmed checkpoint.
    fun submitted(batch: Batch) {
        if (batch.previousReceipt == null) return
        changes.update { state ->
            val last = state.batches[batch.key] ?: return@update state
            if (last.receipt != batch.previousReceipt) return@update state
            state.copy(batches = state.batches + (batch.key to last.copy(unverified = true)))
        }
    }

    fun completed(batch: Batch) {
        changes.update { state ->
            if (batch.previousReceipt != null && batch.previousReceipt != state.batches[batch.key]?.receipt) {
                return@update state
            }
            val next = if (batch.remaining == "0") state.batches - batch.key
                else state.batches + (batch.key to batch)
            state.copy(batches = next, filled = state.filled - batch.key)
        }
    }

    fun fillRemaining(source: UserConfiguration, key: TaskKey) {
        if (source.activeConfigurationId != key.config || source.taskKey(key.config, key.instance) != key) return
        changes.update { state ->
            val remaining = state.preview(source).remaining[key.instance] ?: return@update state
            val patch = state.edits[key].orEmpty() + (GOAL to OptionValue.Inputs(mapOf(COUNT to remaining)))
            state.copy(edits = state.edits + (key to patch), filled = state.filled + key)
        }
    }
}
