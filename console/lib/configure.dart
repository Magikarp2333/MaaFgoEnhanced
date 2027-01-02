import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import 'auto_farm.dart';
import 'library.dart';
import 'project_card.dart' show ProjectShortcut;
import 'jobs.dart';
import 'schema_form.dart';
import 'workshop/panels.dart';
import 'resources.dart';
import 'run_counter.dart';
import 'session.dart';
import 'stage_picker.dart';
import 'tasks.dart';
import 'widgets.dart';

Map<Task, (IconData, Color)> get taskIcons => {
  Task.battle: (Icons.repeat_rounded, sea),
  Task.autoFarm: (Icons.auto_awesome_rounded, sea),
  Task.weekly: (Icons.calendar_month_outlined, Color(0xff3677d4)),
  Task.rotate: (Icons.favorite_border_rounded, Color(0xffd3587c)),
  Task.story: (Icons.auto_stories_outlined, Color(0xff8461ce)),
  Task.strengthen: (Icons.auto_awesome_outlined, Color(0xffbc781a)),
  Task.scan: (Icons.document_scanner_outlined, Color(0xff218aa9)),
  Task.formation: (Icons.people_outline_rounded, sea),
};

String _exchangeNote(int? limit) {
  const rule = '单次任务最多兑换 ${StormPodExchange.maxExchange} 个，按实际余量兑换，不跨月。';
  if (limit != null && limit < StormPodExchange.maxExchange) {
    return '$rule若商店余量超过 $limit 个，本批会在售罄前停止。';
  }
  return '$rule商店售罄且库存用完即停止。';
}

class Configure extends StatefulWidget {
  const Configure(
    this.workspace,
    this.preview, {
    this.onResources,
    this.onPlanQuest,
    this.onCurrentQuest,
    this.onGuardedChange,
    super.key,
  });
  final VoidCallback? onResources;
  final ValueChanged<Json>? onPlanQuest;
  final VoidCallback? onCurrentQuest;
  final void Function(String, Object)? onGuardedChange;
  final Workspace workspace;
  final VoidCallback? preview;
  @override
  State<Configure> createState() => _ConfigureState();
}

class _ConfigureState extends State<Configure> {
  Workspace get w => widget.workspace;
  Draft get draft => w.draft;

  Future<void> chooseRotation() async {
    final source = w;
    final chosen = await chooseFarmStage(context, w, daily: false);
    if (!mounted ||
        chosen == null ||
        source != w ||
        draft.task != Task.rotate ||
        widget.preview == null) {
      return;
    }
    setState(() => setRotationStage(w, chosen));
  }

  @override
  void dispose() {
    w.clearExchange();
    super.dispose();
  }

  Future<void> choose() async {
    final item = await pickProject(
      context,
      w,
      initial: w.selected,
      purpose: draft.task == Task.formation ? '仅编队' : '同关周回',
    );
    if (item != null && mounted) {
      setState(() {
        if (w.limitsFor(item) == null) w.clearLimits();
        draft.chooseProject(item['name']);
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

  Widget grandCost(Json stage) {
    final count = draft.count;
    final ap = stage['ap'] * count;
    final pods = stage['stormPods'] * count;
    final key = w.formKey('battle', quick: true);
    final limit = w.forms[key]?['maxStormPods'] ?? 0;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('本批最多 $ap AP · 需 $pods 个风暴罐', style: strong),
        if (pods > 0) ...[
          Text('苹果只补 AP，风暴罐请核对游戏库存。', style: caption),
          Wrap(
            spacing: 8,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Text(
                '本批风暴罐上限 $limit 个',
                style: caption.copyWith(color: limit < pods ? amber : sea),
              ),
              if (limit != pods)
                TextButton(
                  onPressed: widget.preview == null
                      ? null
                      : () => setState(() => setQuickStormLimit(w, pods)),
                  child: Text('上限设为 $pods 个'),
                ),
              if (limit != 0)
                TextButton(
                  onPressed: widget.preview == null
                      ? null
                      : () => setState(() => setQuickStormLimit(w, 0)),
                  child: const Text('取消用罐'),
                ),
            ],
          ),
        ],
      ],
    );
  }

  Widget exchangeBudget(Json stage, StormPodExchange exchange) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        TextFormField(
          key: const ValueKey('storm-pod-exchange'),
          initialValue: exchange.text,
          selectAllOnFocus: true,
          keyboardType: TextInputType.number,
          decoration: InputDecoration(
            labelText: '本批最多兑换（个）',
            errorText: exchange.valid
                ? null
                : '请输入 1 至 ${StormPodExchange.maxExchange} 的整数',
          ),
          onChanged: (text) => setState(() => exchange.text = text),
        ),
        gap,
        if (exchange.valid) ...[
          Text(
            '最多 ${exchange.runs} 场 · ${exchange.runs * stage['ap']} AP · ${exchange.runs} 个风暴罐',
            style: strong,
          ),
          Text(
            '每罐 ${StormPodExchange.price} 绿方块，最多消耗 ${exchange.cost} 绿方块。',
            style: strong.copyWith(color: amber),
          ),
        ],
        Text(
          '先用完现有库存（最多 ${StormPodExchange.capacity} 个）。${_exchangeNote(exchange.valid ? exchange.quantity : null)}',
          style: caption,
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final task = draft.task;
    if (task == Task.autoFarm) {
      return AutoFarm(
        w,
        widget.preview,
        key: ValueKey(w.draftScope),
        onPlan: widget.onPlanQuest,
        onCurrent: widget.onCurrentQuest,
      );
    }
    final project = w.selected;
    final Json? stage = task == Task.battle && project != null
        ? project['grandStage']
        : null;
    final picking = task.usesProject && project == null;
    final exchange = w.exchange;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (task.usesProject) ...[
          if (project != null) ...[
            Tile(
              tap: choose,
              border: true,
              padding: 12,
              child: ProjectShortcut(w, project, Icons.expand_more_rounded),
            ),
            if (task == Task.battle) gap,
          ],
          if (stage != null)
            Text('冠位固定方案 · 自动编队 · 满绊停止', style: caption)
          else if (task == Task.battle) ...[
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
        if (w.canExchange)
          SwitchListTile.adaptive(
            title: Text('自动清空风暴罐', style: strong),
            subtitle: Text('库存用完后可用绿方块兑换，仅限本批', style: caption),
            dense: true,
            contentPadding: EdgeInsets.zero,
            value: exchange != null,
            onChanged: widget.preview == null
                ? null
                : (enabled) =>
                      setState(enabled ? w.enableExchange : w.clearExchange),
          ),
        if (exchange != null)
          exchangeBudget(stage!, exchange)
        else if (task.hasCount) ...[
          if (task.usesProject) const SizedBox(height: 10),
          RunCounter(
            key: ValueKey((task, project?['hash'])),
            target: draft.target,
            remainder: task == Task.battle
                ? w.completedRemainder(w.battleKey)
                : null,
            onChanged: (n) => setState(() {
              if (task == Task.battle) w.forgetBatch(w.battleKey);
              draft.countText = n;
              if (task.guarded) {
                widget.onGuardedChange?.call('count', draft.count);
              }
            }),
          ),
          if (stage != null && draft.target.valid) ...[gap, grandCost(stage)],
        ],
        if (task == Task.battle) ...[
          gap,
          BattleRefills(w, onChanged: () => setState(() {})),
        ],
        if (task.hasBudget) ...[
          gap,
          Text(farmBondHint, style: caption),
          if (task == Task.rotate) ...[
            if (w.api is WorkshopGateway)
              flow([
                action(
                  '手动选关',
                  widget.preview == null ? null : chooseRotation,
                  icon: Icons.search,
                ),
                if (draft.selectedStage != null)
                  TextButton(
                    onPressed: widget.preview == null
                        ? null
                        : () => setState(() => setRotationStage(w, null)),
                    child: const Text('输入 ID'),
                  ),
              ]),
            if (draft.selectedStage case final Json stage)
              ListTile(
                title: Text(stage['name'], style: strong),
                subtitle: Text(stageLine(stage), style: caption),
                trailing: const Icon(Icons.expand_more),
                onTap: widget.preview == null ? null : chooseRotation,
              )
            else
              number(
                '关卡 ID',
                draft.quest,
                (v) => setState(() => setRotationStage(w, null, typed: v)),
              ),
            gap,
          ],
          FarmBudget(
            draft,
            enabled: widget.preview != null,
            onEdit: () => setState(() {}),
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
          selector('关前检查', draft.bond, bonds, (s) {
            draft.bond = s;
            widget.onGuardedChange?.call('bond', s);
          }),
        ],
        if (task == Task.scan)
          selector('扫描范围', draft.scope, scopes, (s) => draft.scope = s),
        if (w.directory.isNotEmpty) ...[
          const SizedBox(height: 8),
          flow([
            if (exchange == null &&
                (JobDirectory(w).schema(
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
                  hasQuickDraft(w, task.kind)
                      ? '更多参数 · 暂存未应用'
                      : w.forms.containsKey(w.formKey(task.kind, quick: true))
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
                Task.battle when exchange != null =>
                  '请从国服终端首页开始。苹果只补 AP，兑换授权仅限本次。',
                Task.battle when stage != null => '首场从目标助战页开始，连续出击时按本批额度补体。',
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
            onPressed:
                widget.preview == null ||
                    (task.hasBudget && draft.budgetIssue != null) ||
                    !picking &&
                        task.hasCount &&
                        !(exchange?.valid ?? draft.target.valid)
                ? null
                : picking
                ? choose
                : widget.preview,
            icon: Icon(
              picking ? Icons.folder_open_rounded : Icons.fact_check_outlined,
              size: 20,
            ),
            label: Text(
              picking
                  ? '选择方案'
                  : exchange != null
                  ? '预检任务'
                  : draft.target.previewLabel,
            ),
          ),
        ),
      ],
    );
  }
}

enum Decision { start, queue, review }

/// Summarize the resolved preview, including backend defaults.
String? repeatSummary(Json step) {
  final o = step['options'] as Json?;
  if (o == null || o['原生自动战斗次数'] == null) return null;
  final place = switch (step['name']) {
    '日常战斗' => [o['chapter'], o[o['chapter']]],
    '迦勒底之门' => [
      o['chaldea_gate_quest_type'],
      for (final e in o.entries)
        if (e.key.startsWith('chaldea_gate_quest_subtype_') ||
            e.key.endsWith('_level'))
          e.value,
    ],
    '芥雏子学姐连续代打' => ['当前关卡'],
    _ => <dynamic>[],
  };
  if (place.isEmpty) return null;
  const fruit = {
    'none': '不用苹果',
    'gold': '金苹果',
    'silver': '银苹果',
    'blue': '蓝苹果',
    'copper': '铜苹果',
    'colorful': '圣晶石',
  };
  final apple = o['吃苹果'];
  String? refill = fruit[apple];
  if (apple == 'custom' || apple == 'limited') {
    final ordered = <String>{};
    for (var i = 1; i <= 4; i++) {
      final key = o['苹果优先级$i'];
      if (key == 'none') continue;
      // Missing metadata is not an explicit decision to skip this slot.
      if (!fruit.containsKey(key)) return null;
      if (apple == 'limited') {
        final raw = o['本次苹果使用上限']?['limit_$key'];
        final n = int.tryParse('$raw', radix: 10);
        if (n == null || n < 0) return null;
        if (n > 0) ordered.add('${fruit[key]}最多 $n 个');
      } else {
        ordered.add(fruit[key]!);
      }
    }
    refill = ordered.join(' → ');
  }
  return [
    place.nonNulls.join(' / '),
    "最多 ${o['原生自动战斗次数']} 场",
    if (refill != null) refill.isEmpty ? '不用苹果' : refill,
    if (o['消耗完后吃其他苹果'] == 'Yes') '耗尽后改用其他苹果',
    if (o['铜苹果一次拉满'] == 'Yes') '铜苹果一次补满',
  ].join('  ·  ');
}

List<String> confirmationCodes(Json plan) =>
    List<String>.from(plan['validation']?['requiredConfirmations'] ?? []);

Future<Decision?> confirmPreview(
  BuildContext context,
  Workspace w,
  Json plan,
  Json request,
) {
  final kind = plan['kind'] ?? request['kind'];
  final task =
      kind == 'farm_rotate' && request['options']?['autoStrategy'] != null
      ? Task.autoFarm
      : Task.values.where((t) => t.kind == kind).firstOrNull;
  final blockers = List<String>.from(plan['blockers'] ?? []);
  final labels = List<String>.from(plan['riskLabels'] ?? []);
  final steps = rows(plan['validation']?['steps']);
  final Json policy = plan['policy'] ?? {};
  final grand = policy['stormPodsRequired'] != null;
  final requested = request['options']?['stormPodExchange'];
  final exchanging = requested != null || StormPodExchange.requested(plan);
  if (exchanging &&
      (request['recovery'] != null ||
          requested != policy['stormPodExchange'] ||
          !w.matchesExchange(plan))) {
    blockers.add('风暴罐兑换数量、费用或方案与本次授权不符，请返回任务中心重新预检。');
  }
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
                    : exchanging && plan['count'] != null
                    ? '  ·  最多 ${plan['count']} 场'
                    : plan['count'] != null
                    ? '   ×  ${plan['count']}'
                    : ''}',
                style: heading,
              ),
              if (plan['name'] != null) Text(titleOf(plan)),
              if (steps.length == 1)
                if (repeatSummary(steps.single) case final String summary)
                  Text(summary, style: strong.copyWith(color: sea)),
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
                Text(
                  exchanging
                      ? '本次补体  ·  ${policySummary(applePolicy(policy))}'
                      : policySummary(policy),
                  style: strong,
                ),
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
                  '自然 AP 上限 ${policy['maxAP'] ?? options['maxAP'] ?? '自动'} · ${rotations[options['rotation']] ?? '保留核心'}',
                ),
              if (task?.hasBudget == true &&
                  plan['validation']?['costLimit'] != null)
                Text(farmCostSummary(plan['validation'])),
              if (task == Task.rotate)
                Text(
                  '关卡 ${options['questId']}  ${plan['validation']?['stage']?['name'] ?? ''}',
                ),
              if (task == Task.autoFarm)
                autoFarmSummary(plan['validation'] ?? {}, options),
              if (exchanging && policy['stormPodExchange'] is int) ...[
                Text(
                  '自动清空风暴罐 · 本批最多消耗 ${policy['maxStormPods']} 个风暴罐'
                  '${policy['apRequired'] == null ? '' : '、${policy['apRequired']} AP'}。',
                  style: strong,
                ),
                Text(
                  '库存用完才兑换，最多 ${policy['stormPodExchange']} 个，每个 ${StormPodExchange.price} 绿方块，最多消耗 ${policy['maxManaPrisms']} 绿方块。',
                  style: strong.copyWith(color: amber),
                ),
                Text(_exchangeNote(policy['stormPodExchange']), style: caption),
              ] else if (grand && !exchanging)
                Text(
                  '本批强制消耗 ${plan['policy']['stormPodsRequired']} 个风暴罐，上限 ${options['maxStormPods']} 个。',
                  style: strong,
                ),
              if (plan['validation']?['grandBondForecast']
                  case final Json forecast)
                Text(
                  '已按 ${forecast['runs']} 场重新估算羁绊，预计有效 ${forecast['effective']} 点。'
                  '${forecast['overflow'] > 0 ? '预计会有成员提前满绊，实际可能提早停止。' : ''}',
                  style: caption,
                ),
              if (task == Task.scan && options['importScope'] == null)
                Text(
                  options['boxStage'] != null
                      ? '请先进入所选扫描阶段的游戏页面。'
                      : '请先进入游戏中的持有库页面。',
                  style: caption,
                )
              else if (exchanging)
                Text('请从国服终端首页开始。', style: strong)
              else if (grand && kind == 'battle')
                Text('请从目标冠位关卡的助战选择页开始。', style: caption)
              else if (task != null)
                Text(task.hint, style: caption),
              if (!exchanging && plan['effects'] != null)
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
                if (w.multi && !exchanging)
                  Text('排队后有空位即自动启动，预检计划 5 分钟内有效。', style: caption),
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
          if (ready && w.multi && !exchanging)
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
