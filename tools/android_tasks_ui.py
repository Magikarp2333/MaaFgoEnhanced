"""Install MaaFGO's task editor and single-run admission into the private MaaFwApp build copy."""
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "Android/tasks"
PACKAGE = Path("src/main/java/com/aliothmoon/maafw")


def embed(app: Path):
    if app.resolve() == (ROOT / "Android/MaaFwApp/app").resolve():
        raise ValueError("只能向构建副本注入 Android 任务界面")
    base = app / PACKAGE
    staged = {}

    def edit(path: str | Path, old: str, new: str):
        target = base / path if isinstance(path, str) else path
        if target not in staged:
            staged[target] = target.read_text(encoding="utf-8")
        if staged[target].count(old) != 1:
            raise RuntimeError(f"MaaFwApp 的 {path} 接口已变化，请核对 Android 任务设置入口")
        staged[target] = staged[target].replace(old, new)

    # Apply only the active task's transient fields when composing a manual run.
    vm = "session/SessionViewModel.kt"
    contracts = "session/SessionContracts.kt"
    edit(contracts, "data class SessionUiState(", """data class SessionUiState(
    val pendingTaskEdits: Set<String> = emptySet(),
    val batchRemainders: Map<String, String> = emptyMap(),
    val batchNotices: Map<String, String> = emptyMap(),""")
    edit(contracts, "    data class SetTaskOption(", """    data class StageTaskEdit(
        val configurationId: RunConfigurationId, val taskInstanceId: String,
        val optionName: String, val value: OptionValue,
    ) : SessionIntent
    data class SaveTaskEdits(val id: RunConfigurationId, val instance: String) : SessionIntent
    data class DiscardTaskEdits(val id: RunConfigurationId, val instance: String) : SessionIntent
    data class FillNextBatch(val id: RunConfigurationId, val instance: String) : SessionIntent
    data class ResetBatchProgress(val id: RunConfigurationId, val instance: String) : SessionIntent

    data class SetTaskOption(""")
    edit(vm, "import com.aliothmoon.maafw.domain.OptionValue", """import com.aliothmoon.maafw.domain.OptionValue
import com.aliothmoon.maafw.runner.taskKey
import com.aliothmoon.maafw.runner.validForSave""")
    edit(vm, """        configurationStore.data,
        runnerPort.state,""", """        configurationStore.data.combine(runLauncher.taskDrafts.changes) { source, edits -> edits.preview(source) },
        runnerPort.state,""")
    edit(vm, "        buildUiState(project, config, runner, privileged, settings)",
         """        buildUiState(project, config.config, runner, privileged, settings).copy(
            pendingTaskEdits = config.drafts, batchRemainders = config.remaining, batchNotices = config.notices,
        )""")
    marker = "            is SessionIntent.SetTaskOption -> guarded {"
    edit(vm, marker, (SOURCES / "TaskEditHandlers.kt.in").read_text(encoding="utf-8") + "\n" + marker)

    workspace = "ui/tasks/TaskWorkspace.kt"
    edit(workspace, "onIntent(SessionIntent.SetTaskOption(", "onIntent(SessionIntent.StageTaskEdit(")
    edit(workspace, "            task = editingTask,", """            task = editingTask,
            draftBar = { TaskDraftBar(state, active.id, editingTask, onIntent) },""")
    sheets = "ui/tasks/Sheets.kt"
    edit(sheets, "fun TaskOptionSheet(\n    task: ResolvedConfiguredTask,", """fun TaskOptionSheet(
    task: ResolvedConfiguredTask,
    draftBar: @Composable () -> Unit = {},""")
    edit(sheets, """            TaskOptionContent(
                task = task,
                locked = locked,
                onSetOption = onSetOption,
                onClose = onDismiss,
                modifier = Modifier.weight(1f),
            )""", """            androidx.compose.runtime.CompositionLocalProvider(
                LocalTaskDraft provides true, LocalFarmBudget provides task.farmBudgetForEditor(),
            ) {
                TaskOptionContent(
                    task = task.withFarmChapters(), locked = locked, onSetOption = onSetOption,
                    onClose = onDismiss, modifier = Modifier.weight(1f),
                )
            }
            draftBar()""")
    overlay = "overlay/OverlayTaskSplit.kt"
    edit(overlay, "SessionIntent.SetTaskOption(", "SessionIntent.StageTaskEdit(")
    edit(overlay, "                    OverlayOptionPane(", """                    OverlayOptionPane(
                        draftBar = { com.aliothmoon.maafw.ui.tasks.TaskDraftBar(state, active.id, selected, onIntent) },""")
    edit(overlay, "private fun OverlayOptionPane(", """private fun OverlayOptionPane(
    draftBar: @Composable () -> Unit,""")
    edit(overlay, """        OverlayOptionEditorList(
            options = task.options,
            locked = locked,
            onSetOption = onSetOption,
        )""", """        draftBar()
        androidx.compose.runtime.CompositionLocalProvider(
            com.aliothmoon.maafw.ui.tasks.LocalFarmBudget provides task.farmBudgetForEditor(),
        ) {
            OverlayOptionEditorList(options = task.withFarmChapters().options, locked = locked, onSetOption = onSetOption)
        }""")
    edit(overlay, "import com.aliothmoon.maafw.ui.tasks.setPresent",
         "import com.aliothmoon.maafw.ui.tasks.setPresent\nimport com.aliothmoon.maafw.ui.tasks.farmBudgetForEditor\n"
         "import com.aliothmoon.maafw.ui.tasks.withFarmChapters")
    for editor, task_only in (("ui/options/OptionEditor.kt", False), ("overlay/OverlayOptionEditor.kt", True)):
        enabled = "" if task_only else "com.aliothmoon.maafw.ui.tasks.LocalTaskDraft.current && "
        edit(editor, "            val valid = validateInputCandidate(field.pipelineType, field.verify, text)",
             f"""            val drafting = {enabled}option.inputs.none {{ it.password }}
            val budget = com.aliothmoon.maafw.ui.tasks.LocalFarmBudget.current
            val bounded = if (budget != null) text else com.aliothmoon.maafw.runner.batchInput(option.name, field.name, text)
            val valid = validateInputCandidate(field.pipelineType, field.verify, bounded) &&
                (field.name != "max_ap" || budget == null || budget.count == null || budget.apReady) &&
                (field.name != "max_pods" || budget == null || budget.count == null || budget.podsReady)""")
        edit(editor, "            val supporting: String? = if (valid) {", """            val supporting: String? = if (budget != null && field.name == "max_ap") {
                budget.apMessage
            } else if (budget != null && field.name == "max_pods") {
                budget.podMessage
            } else if (text != bounded) {
                "本批最多 999 场，完成后可在此带入剩余场次。"
            } else if (valid) {""")
        edit(editor, "if (validateInputCandidate(field.pipelineType, field.verify, candidate)) {",
             "if (drafting || validateInputCandidate(field.pipelineType, field.verify, candidate)) {")
    input_actions = """            val limitField = budget != null && option.name == "全自动周回上限" &&
                (field.name == "max_ap" || field.name == "cost_limit")
            if (budget != null && limitField) {
                com.aliothmoon.maafw.ui.tasks.FarmBudgetButton(
                    budget, field.name == "max_ap", text == "0", OVERLAY, !locked, setInput,
                )
                if (text == "0") return@forEach
            }
            if (budget != null && field.name == "max_pods") {
                com.aliothmoon.maafw.ui.tasks.PodLimitButton(budget, OVERLAY, !locked, setInput)
            }
            // Only the explicit reset action may switch an existing manual limit to automatic.
            val typedInput: (String) -> Unit = { value ->
                setInput(if (limitField && value == "0") "" else value)
            }
            if (field.name == "chaldea_import_source") {
                com.aliothmoon.maafw.ui.options.SavedPlanPicker(
                    value = text, enabled = !locked, grandOnly = option.name == "冠位固定队方案",
                    overlay = OVERLAY, onSelected = setInput,
                )
            }
"""
    edit("ui/options/OptionEditor.kt", "onValueChange = setInput,", "onValueChange = typedInput,")
    edit("ui/options/OptionEditor.kt", "            OutlinedTextField(\n                value = text,",
         input_actions.replace("OVERLAY", "false") + """            if (field.name == "capture_ref") {
                FarmCaptureButton(value = text, enabled = !locked, overlay = false, onImported = setInput)
            } else OutlinedTextField(
                value = text,""")
    overlay_editor = "overlay/OverlayOptionEditor.kt"
    edit(overlay_editor, """            OverlayField(
                value = text,
                onValueChange = { candidate ->""", """            val setInput: (String) -> Unit = { candidate ->""")
    edit(overlay_editor, """                },
                hint = field.label,""", "            }\n" + input_actions.replace("OVERLAY", "true") + """            if (field.name == "capture_ref") {
                com.aliothmoon.maafw.ui.options.FarmCaptureButton(
                    value = text, enabled = !locked, overlay = true, onImported = setInput,
                )
            } else OverlayField(
                value = text,
                onValueChange = typedInput,
                hint = field.label,""")
    edit("runner/RunPlanBuilder.kt", "val raw = inputValues[field.name] ?: field.default",
         """val rawInput = inputValues[field.name] ?: field.default
                        val raw = if (scopeLabel == "task:$AUTO_FARM") rawInput else batchInput(name, field.name, rawInput)""")

    # Only the launcher can authorize spending. The explicit dialog is the last
    # preflight step. The receipt and the frozen bytes never touch DataStore.
    edit("runner/BattlePlanTransfer.kt", "private fun readBattlePlan(", "internal fun readBattlePlan(")
    edit("runner/MaaFrameworkRunnerPort.kt", "if (battlePlans.isNotEmpty() && wire.length > MAX_BATTLE_RUN_CHARS)",
         "if ((battlePlans.isNotEmpty() || plan.tasks.any { it.taskName == GRAND || it.taskName == AUTO_FARM }) && wire.length > MAX_BATTLE_RUN_CHARS)")
    edit("di/RunnerModule.kt", "        RunLauncher(\n            projectRepository = get(),", """        RunLauncher(
            installedDir = get<com.aliothmoon.maafw.project.PiInstaller>()::installedDir,
            projectRepository = get(),""")
    launch = "runner/RunLauncher.kt"
    edit(launch, "    private val renderText: (UiText) -> String,\n) {", """    private val renderText: (UiText) -> String,
    installedDir: () -> java.io.File = { error("未提供本机方案目录") },
) {
    internal val taskDrafts = TaskDrafts()
    private val admission = TaskAdmission(taskDrafts, installedDir)
""")
    edit(launch, "            val config = configurationStore.data.first()", """            val stored = configurationStore.data.first()
            val config = if (trigger is RunTrigger.Schedule) stored else taskDrafts.changes.value.preview(stored).config""")
    edit(launch, "            runPrechecks(ctx)?.let { return it }", """            runPrechecks(ctx)?.let { return it }
            val approved = admission.prepare(plan, config, startFromInstanceId, trigger, acknowledged)
            approved.stop?.let { return it }""")
    edit(launch, "runnerPort.start(plan, ctx.executionId)", "runnerPort.start(approved.plan, ctx.executionId)")
    edit(launch, "            requestId?.let(::remember)", """            taskDrafts.clearProgress(approved.clearProgress)
            approved.batch?.let(taskDrafts::submitted)
            requestId?.let(::remember)""")
    edit(launch, "awaitSettledThenFinalize(pending, label)", "awaitSettledThenFinalize(pending, label, approved.batch)")
    edit(launch, "awaitSettledThenFinalize(pending: List<Release>, label: String)",
         "awaitSettledThenFinalize(pending: List<Release>, label: String, batch: Batch?)")
    edit(launch, "        finalize(ArrayDeque(pending), RunEndReason.Ran(result))",
         """        finalize(ArrayDeque(pending), RunEndReason.Ran(result))
        if (batch != null && admission.completed(batch, result)) taskDrafts.completed(batch)""")
    edit(contracts, "    data class ConfirmStart(", """    data class ConfirmStart(
        val surface: TaskSurface,""")
    edit(vm, "SessionEffect.ConfirmStart(result.prompt,", "SessionEffect.ConfirmStart(surface, result.prompt,")
    edit("ui/AppRoot.kt", "is SessionEffect.ConfirmStart -> confirmStartDialog = effect",
         "is SessionEffect.ConfirmStart -> confirmStartDialog = effect.takeIf { it.surface == TaskSurface.InApp }")
    edit("ui/AppRoot.kt", "                confirmText = stringResource(R.string.precheck_start_anyway),",
         """                confirmText = if (confirm.acknowledged.any { it.value.startsWith("maafgo-task/") })
                    "确认本次授权并启动" else stringResource(R.string.precheck_start_anyway),""")

    dialog = "ui/components/MaaPromptDialog.kt"
    edit(dialog, "import androidx.compose.foundation.layout.Arrangement", """import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll""")
    edit(dialog, "text = { Text(message, style = MaterialTheme.typography.bodyLarge) }",
         "text = { Text(message, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.verticalScroll(rememberScrollState())) }")
    controller = "overlay/OverlayController.kt"
    edit(controller, "                    OverlayPanel(", """                    TaskOverlayReview(sessionViewModel.effects, state.canStart, sessionViewModel::onIntent) {
                    OverlayPanel(""")
    edit(controller, "                        showLogRequests = overlayLogRequests,\n                    )",
         "                        showLogRequests = overlayLogRequests,\n                    )\n                    }")
    # A read-only query, independent of the shell's game launch and watchdog operations.
    aidl = app / "src/main/aidl/com/aliothmoon/maafw/RemoteService.aidl"
    probe = "int probeFgoStatus(String packageName) = 97;"
    if "= 97;" in aidl.read_text(encoding="utf-8"):
        raise RuntimeError("MaaFwApp Binder 编号 97 已占用，请更新 FGO 检测接口")
    start = "int openBackgroundGame(String component, int width, int height, int dpi) = 96;"
    edit(aidl, start, start + "\n    " + probe)
    watchdog = "    override fun watchdogTargetPackage(): String = AppWatchdog.targetPackage.orEmpty()"
    edit("remote/RemoteServiceImpl.kt", watchdog, watchdog + """

    override fun probeFgoStatus(packageName: String): Int =
        if (destroyed.get()) 0 else com.aliothmoon.maafw.remote.internal.probeFgoStatus(packageName, backgroundDisplayId()).code""")
    fake = app / "src/test/java/com/aliothmoon/maafw/privileged/FakePrivilegedService.kt"
    if fake.is_file():
        marker = '    override fun watchdogTargetPackage(): String = ""'
        edit(fake, marker, marker + "\n    override fun probeFgoStatus(packageName: String): Int = 0")
    bar = "ui/tasks/TasksRunnerBar.kt"
    marker = "                    GroupLabel(stringResource(R.string.quick_actions_title))"
    edit(bar, marker, marker + """
                    if (!chooseGame.value || state.runMode != RunMode.BACKGROUND) {
                        FgoStatusRow(state, state.preferredBackgroundGame(state.backgroundGames))
                    }""")
    marker = "                Text(stringResource(if (games.isEmpty()) R.string.game_open_changed else R.string.game_open_hint))"
    edit(bar, marker, marker + "\n                FgoStatusRow(state, selected.value)")

    copies = [
        "project/FarmCapture.kt", "ui/options/FarmCaptureButton.kt",
        "project/SavedPlanLibrary.kt", "ui/options/SavedPlanPicker.kt",
        "runner/TaskDrafts.kt", "runner/TaskAdmission.kt", "ui/tasks/TaskDraftBar.kt", "overlay/TaskOverlayReview.kt",
        "domain/FgoStatus.kt", "remote/internal/FgoStatusProbe.kt", "ui/tasks/FgoStatusRow.kt",
    ]
    for relative in copies:
        target = base / relative
        if target.exists():
            raise RuntimeError(f"任务组件与外壳文件冲突 {relative}")
    for target, code in staged.items():
        target.write_text(code, encoding="utf-8")
    for relative in copies:
        shutil.copyfile(SOURCES / Path(relative).name, base / relative)
