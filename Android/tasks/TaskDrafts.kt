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

internal fun List<OptionEditorState>.validForSave(): Boolean = all { option ->
    !option.belowMinCount && option.inputs.all { field ->
        validateInputCandidate(field.pipelineType, field.verify, batchInput(option.name, field.name, field.value))
    } && option.activeCases.all { it.children.validForSave() }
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
) {
    val remaining: String = (BigInteger(requireNotNull(task.largeGoal())) - BigInteger.valueOf(999)).toString()
}

internal data class DraftState(
    val edits: Map<TaskKey, Map<String, OptionValue>> = emptyMap(),
    val batches: Map<TaskKey, Batch> = emptyMap(),
) {
    fun preview(source: UserConfiguration): TaskPreview {
        val active = source.configuration(source.activeConfigurationId) ?: return TaskPreview(source)
        if (edits.isEmpty() && batches.isEmpty()) return TaskPreview(source)
        val unsaved = mutableSetOf<String>()
        val remaining = mutableMapOf<String, String>()
        val tasks = active.tasks.map { saved ->
            val key = source.taskKey(active.id, saved.instanceId)
            val patch = edits[key].orEmpty()
            val edited = if (patch.isEmpty()) saved else {
                unsaved += saved.instanceId
                saved.copy(optionValues = saved.optionValues + patch)
            }
            val batch = batches[key]
            if (batch != null && batch.task == edited) remaining[saved.instanceId] = batch.remaining
            edited
        }
        val merged = if (unsaved.isEmpty()) source else source.copy(
            configurations = source.configurations.map { if (it.id == active.id) it.copy(tasks = tasks) else it },
        )
        return TaskPreview(merged, unsaved, remaining)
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
                batches = state.batches - key,
            )
        }
    }

    fun clear(key: TaskKey, saved: Boolean = false) {
        changes.update { it.copy(edits = it.edits - key, batches = if (saved) it.batches else it.batches - key) }
    }

    fun submitted(batch: Batch) {
        changes.update { it.copy(batches = it.batches - batch.key) }
    }

    fun completed(batch: Batch) {
        changes.update { it.copy(batches = it.batches + (batch.key to batch)) }
    }

    fun fillRemaining(source: UserConfiguration, key: TaskKey) {
        val preview = changes.value.preview(source)
        val remaining = preview.remaining[key.instance] ?: return
        if (source.activeConfigurationId != key.config) return
        edit(source, key, GOAL, OptionValue.Inputs(mapOf(COUNT to remaining)))
    }
}
