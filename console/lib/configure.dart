import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import 'library.dart';
import 'jobs.dart';
import 'schema_form.dart';
import 'workshop/panels.dart';
import 'resources.dart';
import 'session.dart';
import 'tasks.dart';
import 'widgets.dart';

Map<Task, (IconData, Color)> get taskIcons => {
  Task.battle: (Icons.repeat_rounded, sea),
  Task.weekly: (Icons.calendar_month_outlined, Color(0xff3677d4)),
  Task.rotate: (Icons.favorite_border_rounded, Color(0xffd3587c)),
  Task.story: (Icons.auto_stories_outlined, Color(0xff8461ce)),
  Task.strengthen: (Icons.auto_awesome_outlined, Color(0xffbc781a)),
  Task.scan: (Icons.document_scanner_outlined, Color(0xff218aa9)),
  Task.formation: (Icons.people_outline_rounded, sea),
};

class Configure extends StatefulWidget {
  const Configure(this.workspace, this.preview, {this.onResources, super.key});
  final VoidCallback? onResources;
  final Workspace workspace;
  final VoidCallback? preview;
  @override
  State<Configure> createState() => _ConfigureState();
}

class _ConfigureState extends State<Configure> {
  Workspace get w => widget.workspace;
  Draft get draft => w.draft;

  Future<void> choose() async {
    final item = await pickProject(context, w);
    if (item != null && mounted) {
      setState(() {
        if (draft.project != null) draft.useCurrent = false;
        draft.project = item['name'];
      });
    }
  }

  Widget selector(
    String label,
    String value,
    Map<String, String> options,
    ValueChanged<String> change,
  ) {
    return DropdownButtonFormField<String>(
      key: ValueKey(label + value),
      initialValue: value,
      isExpanded: true,
      style: strong,
      decoration: InputDecoration(labelText: label),
      items: options.entries
          .map(
            (e) => DropdownMenuItem(
              value: e.key,
              child: Text(e.value, overflow: TextOverflow.ellipsis),
            ),
          )
          .toList(),
      onChanged: (value) {
        if (value != null) setState(() => change(value));
      },
    );
  }

  Widget number(String label, String initial, ValueChanged<String> change) =>
      TextFormField(
        key: ValueKey(label),
        initialValue: initial,
        decoration: InputDecoration(labelText: label),
        keyboardType: TextInputType.number,
        inputFormatters: [
          FilteringTextInputFormatter.digitsOnly,
          LengthLimitingTextInputFormatter(10),
        ],
        onChanged: change,
      );

  @override
  Widget build(BuildContext context) {
    final task = draft.task;
    final project = w.selected;
    final jp = w.device['layer'] == 'jp';
    final choices = jp
        ? [Task.battle, Task.formation]
        : Task.values.take(6).toList();
    return Panel(
      Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(child: Text('任务配置', style: heading)),
              if (!jp)
                TextButton.icon(
                  icon: const Icon(Icons.groups_outlined, size: 18),
                  label: const Text('仅编队'),
                  style: TextButton.styleFrom(
                    visualDensity: VisualDensity.compact,
                    backgroundColor: task == Task.formation ? foam : null,
                  ),
                  onPressed: () => setState(() => draft.task = Task.formation),
                ),
            ],
          ),
          const SizedBox(height: 12),
          LayoutBuilder(
            builder: (context, bounds) {
              final n = jp || bounds.maxWidth < 416 ? 2 : 3;
              return Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  for (final t in choices)
                    SizedBox(
                      width: (bounds.maxWidth - 8 * (n - 1)) / n,
                      child: Tile(
                        tap: () => setState(() => draft.task = t),
                        border: true,
                        padding: 0,
                        selected: t == task,
                        child: SizedBox(
                          height: 48,
                          child: Row(
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              Icon(
                                taskIcons[t]!.$1,
                                size: 20,
                                color: taskIcons[t]!.$2,
                              ),
                              const SizedBox(width: 7),
                              Flexible(
                                child: Text(
                                  t.label,
                                  style: strong.copyWith(
                                    color: t == task ? sea : ink,
                                  ),
                                  overflow: TextOverflow.ellipsis,
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),
                    ),
                ],
              );
            },
          ),
          const Divider(height: 32),
          if (task.usesProject) ...[
            if (project != null) ...[
              Tile(
                tap: choose,
                border: true,
                padding: 12,
                child: Row(
                  children: [
                    Faces(w.api, project),
                    space,
                    Expanded(
                      child: Text(
                        titleOf(project),
                        style: strong,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                    const Icon(Icons.expand_more_rounded),
                  ],
                ),
              ),
              if (task == Task.battle) gap,
            ],
            if (task == Task.battle) ...[
              selector(
                '编队方式',
                draft.useCurrent
                    ? 'current'
                    : draft.automatic
                    ? 'auto'
                    : 'manual',
                const {
                  'manual': '手动编队',
                  'auto': '自动编队',
                  'current': '沿用当前队伍（仅无编队方案）',
                },
                (s) {
                  draft.automatic = s == 'auto';
                  draft.useCurrent = s == 'current';
                },
              ),
            ],
          ],
          if (task.hasCount) ...[
            if (task.usesProject) const SizedBox(height: 10),
            _Counter(
              value: draft.count,
              onChanged: (n) => setState(() => draft.count = n),
            ),
          ],
          if (task.hasBudget) ...[
            gap,
            Row(
              children: [
                if (task == Task.rotate) ...[
                  Expanded(
                    child: number('关卡 ID', draft.quest, (v) => draft.quest = v),
                  ),
                  space,
                ],
                Expanded(
                  child: number(
                    '自然 AP 上限',
                    draft.budget,
                    (v) => draft.budget = v,
                  ),
                ),
              ],
            ),
            gap,
            selector(
              '满绊处理',
              draft.rotation,
              rotations,
              (s) => draft.rotation = s,
            ),
          ],
          if (task.guarded) ...[
            gap,
            selector('关前检查', draft.bond, bonds, (s) => draft.bond = s),
          ],
          if (task == Task.scan)
            selector('扫描范围', draft.scope, scopes, (s) => draft.scope = s),
          if (w.directory.isNotEmpty) ...[
            const SizedBox(height: 8),
            flow([
              if ((JobDirectory(w).schema(
                        task.kind,
                        quick: true,
                        scanMode: 'import',
                      )['properties']
                      as Json)
                  .isNotEmpty)
                TextButton.icon(
                  icon: const Icon(Icons.tune_rounded, size: 17),
                  onPressed: () async {
                    await configureJob(context, w, task.kind, quick: true);
                    if (mounted) setState(() {});
                  },
                  label: Text(
                    w.forms.containsKey(w.formKey(task.kind, quick: true))
                        ? '更多参数 · 已配置'
                        : '更多参数',
                  ),
                ),
              if (task == Task.battle)
                TextButton.icon(
                  onPressed: widget.onResources,
                  icon: const Icon(Icons.savings_outlined, size: 17),
                  label: const Text('本次额度'),
                ),
            ]),
          ],
          gap,
          Row(
            children: [
              const Icon(Icons.info_outline_rounded, size: 16),
              const SizedBox(width: 6),
              Expanded(
                child: Text(switch (task) {
                  Task.battle =>
                    '${w.limitsFor(project) == null ? '仅用自然 AP' : '已设置本次额度'}，${w.forms[w.formKey('battle', quick: true)]?['stopOnBondMax'] == false ? '满绊停止已关闭' : '检测到满绊时停止'}',
                  Task.formation => '只调整当前队伍，不出击',
                  _ => task.hint,
                }, style: caption),
              ),
            ],
          ),
          gap,
          SizedBox(
            width: double.infinity,
            child: FilledButton.icon(
              onPressed: widget.preview == null
                  ? null
                  : task.usesProject && project == null
                  ? choose
                  : widget.preview,
              icon: Icon(
                task.usesProject && project == null
                    ? Icons.folder_open_rounded
                    : Icons.fact_check_outlined,
                size: 20,
              ),
              label: Text(
                task.usesProject && project == null ? '选择方案' : '预检任务',
              ),
            ),
          ),
        ],
      ),
      padding: MediaQuery.sizeOf(context).width < 470 ? 14 : 22,
    );
  }
}

class _Counter extends StatefulWidget {
  const _Counter({required this.value, required this.onChanged});
  final int value;
  final ValueChanged<int> onChanged;
  @override
  State<_Counter> createState() => _CounterState();
}

class _CounterState extends State<_Counter> {
  int get value => widget.value;
  void onChanged(int n) => widget.onChanged(n);
  late final controller = TextEditingController(text: '$value');
  @override
  void dispose() {
    controller.dispose();
    super.dispose();
  }

  @override
  void didUpdateWidget(_Counter oldWidget) {
    super.didUpdateWidget(oldWidget);
    if ((int.tryParse(controller.text) ?? 0) != value) {
      controller.text = '$value';
    }
  }

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, c) => Row(
      children: [
        Expanded(child: Text('场次上限', style: strong)),
        if (c.maxWidth > 385)
          for (final n in [1, 3, 5, 10])
            Padding(
              padding: const EdgeInsets.only(right: 6),
              child: Tile(
                selected: n == value,
                padding: 0,
                border: n != value,
                tap: () => onChanged(n),
                child: SizedBox(
                  width: 34,
                  height: 34,
                  child: Center(
                    child: Text(
                      '$n',
                      style: strong.copyWith(color: n == value ? sea : muted),
                    ),
                  ),
                ),
              ),
            ),
        const SizedBox(width: 6),
        Container(
          decoration: BoxDecoration(
            border: Border.all(color: edge),
            borderRadius: small,
          ),
          child: Row(
            children: [
              IconButton(
                tooltip: '减少场次',
                visualDensity: VisualDensity.compact,
                onPressed: value > 1 ? () => onChanged(value - 1) : null,
                icon: const Icon(Icons.remove_rounded, size: 18),
              ),
              SizedBox(
                width: 46,
                child: TextFormField(
                  controller: controller,
                  keyboardType: TextInputType.number,
                  textAlign: TextAlign.center,
                  style: strong,
                  decoration: const InputDecoration.collapsed(hintText: '场次'),
                  inputFormatters: [
                    FilteringTextInputFormatter.digitsOnly,
                    LengthLimitingTextInputFormatter(3),
                  ],
                  onTapOutside: (_) => FocusScope.of(context).unfocus(),
                  onEditingComplete: () => FocusScope.of(context).unfocus(),
                  onChanged: (text) => onChanged(int.tryParse(text) ?? 0),
                  onFieldSubmitted: (text) =>
                      onChanged((int.tryParse(text) ?? 1).clamp(1, 999)),
                ),
              ),
              IconButton(
                tooltip: '增加场次',
                visualDensity: VisualDensity.compact,
                onPressed: value < 999 ? () => onChanged(value + 1) : null,
                icon: const Icon(Icons.add_rounded, size: 18),
              ),
            ],
          ),
        ),
      ],
    ),
  );
}

enum Decision { start, queue, review }

List<String> confirmationCodes(Json plan) =>
    List<String>.from(plan['validation']?['requiredConfirmations'] ?? []);

Future<Decision?> confirmPreview(
  BuildContext context,
  Workspace w,
  Json plan,
  Json request,
) {
  final kind = plan['kind'] ?? request['kind'];
  final task = Task.values.where((t) => t.kind == kind).firstOrNull;
  final blockers = List<String>.from(plan['blockers'] ?? []);
  final labels = List<String>.from(plan['riskLabels'] ?? []);
  final steps = rows(plan['validation']?['steps']);
  final grand = plan['policy']?['stormPodsRequired'] != null;
  final options = <String, dynamic>{
    ...?request['options'] as Json?,
    if (grand && kind == 'battle') 'stopOnBondMax': true,
    if (grand) 'maxStormPods': plan['policy']['maxStormPods'],
  };
  final native = JobDirectory(w);
  final title =
      task?.label ?? native.definition(kind)['title'] ?? kindName(kind);
  final project = kind == 'project';
  final outstanding = confirmationCodes(plan)
      .where((s) => !(options['confirmRisks'] as List? ?? []).contains(s))
      .toList();
  final checked = <String>{};
  final riskLabels = {
    for (final r in rows(plan['risks'])) r['code']: r['label'],
  };
  // A project can mix native battles with BBC steps. Check each step separately.
  final nativeBattle =
      !project ||
      steps.any((step) {
        final codes = rows(step['risks']).map((r) => r['code']).toSet();
        return codes.contains('ap') && !codes.contains('bbc');
      });
  final ready =
      plan['canStart'] == true &&
      blockers.isEmpty &&
      plan['planId'] != null &&
      outstanding.isEmpty;
  final recovering =
      plan['recoveryFrom'] != null || request['recovery'] != null;
  final canReview = project && outstanding.isNotEmpty && steps.isNotEmpty;
  final detail = <String, dynamic>{
    for (final e in options.entries)
      if (!['tasks', 'confirmRisks', 'limits'].contains(e.key))
        fieldLabels[e.key] ?? e.key: e.value is String
            ? valueLabel(e.key, e.value)
            : e.value,
  };
  return showDialog<Decision>(
    context: context,
    builder: (context) => StatefulBuilder(
      builder: (ctx, update) => AlertDialog(
        scrollable: true,
        title: Text(
          ready
              ? '确认任务'
              : canReview
              ? '核对任务与消耗'
              : '预检未通过',
        ),
        content: SizedBox(
          width: 550,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                '${w.name}  ·  ${region(w.device)}  ·  ${plan['device'] ?? '未绑定设备'}',
                style: caption,
              ),
              gap,
              Text(
                '$title${project
                    ? '  ·  ${steps.length} 步'
                    : plan['count'] != null
                    ? '   ×  ${plan['count']}'
                    : ''}',
                style: heading,
              ),
              if (plan['name'] != null) Text(titleOf(plan)),
              if (riskLabels.containsKey('ap')) ...[
                const SizedBox(height: 8),
                Text(
                  '字幕可能干扰战斗识别。请在「个人空间 → 游戏设置」关闭'
                  '「战斗中宝具语音字幕显示」和「战斗中语音字幕显示」。',
                  style: strong.copyWith(color: amber),
                ),
                if (nativeBattle &&
                    (plan['layer'] ?? w.device['layer']) == 'cn')
                  Text(
                    '每次任务首次进入国服战斗时，程序会尝试关闭「技能使用确认」、'
                    '开启「缩短敌人消失时间」，并在首次选卡时开启二倍速。'
                    '设置会保留到任务结束后。',
                    style: caption,
                  ),
                const SizedBox(height: 8),
              ],
              if (kind == 'battle') ...[
                Text(
                  options['automatic'] == true
                      ? '自动编队'
                      : options['useCurrentTeam'] == true
                      ? '沿用当前队伍'
                      : '手动编队',
                ),
                Text(policySummary(plan['policy'] ?? {}), style: strong),
                if (options['stopOnBondMax'] == true) const Text('检测到满绊时停止'),
              ],
              if (recovering)
                Text(
                  '已确认完成 ${plan['confirmedCompleted'] ?? request['recovery']?['confirmedCompleted'] ?? 0} 场。请从同关入口重新开始，只使用自然 AP。',
                  style: strong,
                ),
              if (task == Task.scan && options['importScope'] != null)
                Text(scopes[options['importScope']] ?? options['importScope']),
              if (task?.guarded == true)
                Text(bonds[options['bondHandling']] ?? '关前检查'),
              if (task?.hasBudget == true)
                Text(
                  '自然 AP 上限 ${options['maxAP']} · ${rotations[options['rotation']] ?? '保留核心'}',
                ),
              if (task == Task.rotate)
                Text(
                  '关卡 ${options['questId']}  ${plan['validation']?['stage']?['name'] ?? ''}',
                ),
              if (grand)
                Text(
                  '本批强制消耗 ${plan['policy']['stormPodsRequired']} 个风暴罐，上限 ${options['maxStormPods']} 个。',
                  style: strong,
                ),
              if (task == Task.scan && options['importScope'] == null)
                Text(
                  options['boxStage'] != null
                      ? '请先进入所选扫描阶段的游戏页面。'
                      : '请先进入游戏中的持有库页面。',
                  style: caption,
                )
              else if (grand && kind == 'battle')
                Text('请从目标冠位关卡的助战选择页开始。', style: caption)
              else if (task != null)
                Text(task.hint, style: caption),
              if (plan['effects'] != null)
                Text(
                  plan['effects'].toString().replaceAll(
                    'validation.steps',
                    '执行步骤',
                  ),
                  style: caption,
                ),
              if (steps.isNotEmpty) ...[
                const Divider(height: 24),
                for (final (i, step) in steps.indexed)
                  group(
                    '${i + 1}   ${step['name']}',
                    [
                      reportView(step['options']),
                      if (step['sourceHashes'] != null)
                        reportView(step['sourceHashes']),
                    ],
                    note: rows(step['risks'])
                        .map((r) => r['label'])
                        .join(' · '),
                  ),
              ],
              if (detail.isNotEmpty) group('执行参数', [reportView(detail)]),
              if ((plan['policy'] as Map? ?? {}).isNotEmpty)
                group('生效额度及掉落限制', [reportView(plan['policy'])]),
              if (plan['fusion'] != null)
                group('识别设置', [reportView(plan['fusion'])]),
              if ((plan['requiredTemplates'] as List? ?? []).isNotEmpty)
                group('所需识别模板', [reportView(plan['requiredTemplates'])]),
              if (!project && plan['validation'] != null)
                group('预检明细', [reportView(plan['validation'])]),
              if (labels.isNotEmpty) const Divider(height: 24),
              for (final item in labels)
                Text('•  $item', style: TextStyle(color: amber, fontSize: 14)),
              if (!ready) ...[
                gap,
                for (final b in blockers)
                  if (!canReview || !b.contains('requiredConfirmations'))
                    Text(b, style: TextStyle(color: bad)),
                if (canReview) ...[
                  Text('逐项确认后将重新预检，仍需单独启动。', style: strong),
                  for (final code in outstanding)
                    CheckboxListTile(
                      contentPadding: EdgeInsets.zero,
                      controlAffinity: ListTileControlAffinity.leading,
                      title: Text(riskLabels[code] ?? code),
                      value: checked.contains(code),
                      onChanged: (v) => update(() {
                        if (v == true) {
                          checked.add(code);
                        } else {
                          checked.remove(code);
                        }
                      }),
                    ),
                ],
              ] else ...[
                gap,
                Text('确认后将执行以上操作，请核对实例、账号和当前页面。', style: strong),
                if (w.multi) Text('排队后有空位即自动启动，预检计划 5 分钟内有效。', style: caption),
              ],
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('返回修改'),
          ),
          if (canReview)
            FilledButton(
              onPressed: checked.containsAll(outstanding)
                  ? () => Navigator.pop(ctx, Decision.review)
                  : null,
              child: const Text('确认风险并重新预检'),
            ),
          if (ready && w.multi)
            OutlinedButton(
              onPressed: () => Navigator.pop(ctx, Decision.queue),
              child: const Text('确认排队'),
            ),
          if (ready)
            FilledButton(
              onPressed: () => Navigator.pop(ctx, Decision.start),
              child: const Text('确认启动'),
            ),
        ],
      ),
    ),
  );
}
