import 'package:material_ui/material_ui.dart';

import 'current_quest.dart';
import 'run_counter.dart';
import 'schema_form.dart';
import 'session.dart';
import 'stage_picker.dart';
import 'tasks.dart';
import 'widgets.dart';
import 'workshop/fields.dart';
import 'workshop/panels.dart';

class AutoFarm extends StatefulWidget {
  const AutoFarm(
    this.workspace,
    this.preview, {
    this.onPlan,
    this.onCurrent,
    super.key,
  });
  final ValueChanged<Json>? onPlan;
  final VoidCallback? onCurrent;
  final Workspace workspace;
  final VoidCallback? preview;

  @override
  State<AutoFarm> createState() => _AutoFarmState();
}

class _AutoFarmState extends State<AutoFarm> {
  Workspace get w => widget.workspace;
  Draft get draft => w.draft;
  AutoFarmDraft get farm => draft.autoFarm;
  bool get enabled => widget.preview != null;

  @override
  void initState() {
    super.initState();
    farm.clearApprovals();
    if (farm.recognize) {
      farm.select(null);
      farm.recognize = canReadQuest(w);
    }
  }

  Future<void> enemyData() async {
    final scope = w.draftScope;
    final id = int.parse(farm.quest), phase = farm.phase!;
    String hash = '';
    Json? info;
    final chosen = await panel<String>(
      context,
      '核对敌方样本',
      (ctx, update, run) => stack([
        Text('关卡 $id · 第 $phase 小节', style: strong),
        Text(
          '优先使用国服资料。查询会按需从 Atlas 获取公开数据。仅在国服缺少敌方资料时，核对同关日服敌人后再确认。',
          style: caption,
        ),
        action(
          '查询敌方资料',
          () => run(() async {
            final result = await w.call('farm_quest', {
              'questId': id,
              'phase': phase,
            });
            if (result['questId'] != id ||
                result['phase'] != phase ||
                (w.multi && result['instance'] != w.alias)) {
              throw const FormatException('查询结果与当前实例或关卡不符。');
            }
            info = result;
            hash = result['enemySource'] == 'JP'
                ? result['enemyHash'] ?? ''
                : '';
          }),
        ),
        if (info != null) reportView(info),
        if (info == null)
          line('已核对的日服样本编号', hash, (v) => update(() => hash = v.trim())),
        if (info?['enemySource'] == 'CN')
          Text('本关已有国服敌方资料，无需使用日服样本。', style: strong),
        if (hash.isNotEmpty && hash.length <= 128)
          FilledButton(
            onPressed: () => Navigator.pop(ctx, hash),
            child: const Text('确认本次使用该日服样本'),
          ),
      ]),
    );
    if (mounted &&
        chosen != null &&
        scope == w.draftScope &&
        farm.quest == '$id' &&
        phase == farm.phase &&
        enabled) {
      setState(() => farm.enemyHash = chosen);
    }
  }

  Future<void> choose() async {
    final scope = w.draftScope;
    final selected = await chooseFarmStage(context, w);
    if (!mounted || selected == null || scope != w.draftScope || !enabled) {
      return;
    }
    setState(() {
      farm.recognize = false;
      farm.chooseStage(selected);
    });
  }

  Widget input(
    String label,
    String value,
    ValueChanged<String> change, {
    Key? key,
  }) => TextFormField(
    key: key ?? ValueKey(label),
    initialValue: value,
    enabled: enabled,
    selectAllOnFocus: true,
    keyboardType: TextInputType.number,
    decoration: InputDecoration(labelText: label),
    onChanged: (s) => setState(() => change(s.trim())),
  );

  @override
  Widget build(BuildContext context) {
    final stage = farm.stage;
    final byId = !farm.recognize && stage == null;
    final issue = farm.issue;
    return stack([
      Text('优先使用当前国服账号已导入的登录抓包，自动配队、选助战并连续出击。仅使用自然 AP。', style: caption),
      if (w.inventory['account'] == null ||
          w.inventory['servants']?['count'] == 0)
        Text(
          '首次使用请在「扫描 BOX」核验好友 ID，再到「个人 BOX → BOX 管理 → 导入数据」导入完整账号快照。',
          style: caption,
        ),
      flow([
        if (canReadQuest(w))
          ChoiceChip(
            label: const Text('识别当前关卡'),
            selected: farm.recognize,
            onSelected: !enabled
                ? null
                : (selected) {
                    if (!selected) return;
                    setState(() {
                      farm.select(null);
                      farm.recognize = true;
                    });
                  },
          ),
        if (w.api is WorkshopGateway)
          ChoiceChip(
            label: const Text('手动选关'),
            selected: !farm.recognize && !byId,
            onSelected: enabled ? (_) => choose() : null,
          ),
        ChoiceChip(
          label: const Text('输入 ID'),
          selected: byId,
          onSelected: !enabled
              ? null
              : (selected) {
                  if (!selected) return;
                  setState(() {
                    farm.recognize = false;
                    farm.select(null);
                  });
                },
        ),
      ]),
      if (farm.recognize)
        CurrentQuest(
          w,
          key: ValueKey(w.draftScope),
          enabled: enabled,
          onMatch: (result) {
            if (farm.recognize) setState(() => farm.chooseStage(result));
          },
          onPlan: widget.onPlan == null
              ? null
              : (match) => widget.onPlan!({
                  ...match,
                  'runs': draft.target.valid ? draft.count : 1,
                }),
        )
      else if (stage != null)
        Tile(
          tap: enabled ? choose : null,
          border: true,
          child: Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(stage['name'], style: strong),
                    Text(stageLine(stage), style: caption),
                  ],
                ),
              ),
              const Icon(Icons.expand_more),
            ],
          ),
        )
      else
        input('关卡 ID', farm.quest, (s) => farm.select(null, typed: s)),
      if (stage?['kind'] == 'event') ...[
        Text(issue!, style: caption.copyWith(color: amber)),
        if (widget.onCurrent != null)
          action('转到普通周回 · 当前关卡', enabled ? widget.onCurrent : null),
      ] else ...[
        if (farm.recognize && stage != null)
          Text('已识别关卡 ID ${farm.quest}', style: caption),
        Text('支持可导航的自由本、冠位钻研战、当日种火与修炼场、极级 QP 本。', style: caption),
        flow([
          for (final e in farmStrategies.entries)
            ChoiceChip(
              label: Text(e.value),
              selected: farm.strategy == e.key,
              onSelected: enabled && farm.supports(e.key)
                  ? (_) => setState(() => farm.strategy = e.key)
                  : null,
            ),
        ]),
        if (farm.daily)
          Text('日常本仅支持通用挂机。', style: caption)
        else if (farm.grand)
          Text('冠位本请选择效率优先或羁绊优先，需要 Laplace 回放。', style: caption),
        Text(switch (farm.strategy) {
          'speed' => '用 Laplace 试算，优先选择换人和操作少的队伍。支持自由本、冠位本。',
          'bond' => '用 Laplace 试算，优先提高本批的有效羁绊收益。支持自由本、冠位本。',
          _ => '按 BOX 组队并使用原生战斗，无需安装 Laplace。支持自由本和日常本。',
        }, style: caption),
        RunCounter(
          target: draft.target,
          onChanged: (value) => setState(() => draft.countText = value),
        ),
        FarmBudget(draft, enabled: enabled, onEdit: () => setState(() {})),
        if (farm.canUsePods && (byId || farm.grand)) ...[
          input(
            '风暴罐上限',
            farm.pods,
            (s) => farm.pods = s,
            key: ValueKey(('pods', farm.approvalRevision)),
          ),
          Text(
            farm.grand && stage?['stormPods'] == 1 && draft.target.valid
                ? '本批需 ${draft.count} 个风暴罐，仅使用库存。'
                : '仅必耗风暴罐的冠位本需要填写，其他关卡请保留 0。不会兑换风暴罐。',
            style: caption,
          ),
        ],
        chooseField(
          '满绊处理',
          draft.rotation,
          rotations,
          (s) => setState(() => draft.rotation = s),
        ),
        Text(
          draft.rotation == 'reserve'
              ? '后排满绊自动替换，核心成员满绊时停止。'
              : '成员满绊后重新搜索队伍，可能替换前排。',
          style: caption,
        ),
        group('高级选项', [
          input('COST 上限', farm.cost, (s) => farm.cost = s),
          if (byId)
            input('关卡小节（留空自动选择）', farm.phaseText, (s) {
              farm.phaseText = s;
              farm.enemyHash = null;
            }, key: ValueKey(('phase', farm.quest))),
          if (farm.strategy != 'native') ...[
            input('试算上限', farm.trials, (s) => farm.trials = s),
            if (farm.phase == null)
              Text('手选关卡或填写小节后可核对敌方样本。', style: caption)
            else if (farm.enemyHash == null)
              action('核对敌方样本', enabled && farm.issue == null ? enemyData : null)
            else
              flow([
                Text('已确认日服样本 ${farm.enemyHash}', style: caption),
                action('清除样本', () => setState(() => farm.enemyHash = null)),
              ]),
          ],
        ], note: farm.strategy == 'native' ? 'COST 上限' : 'COST、试算上限与日服敌方样本'),
        if (issue != null) Text(issue, style: caption.copyWith(color: amber)),
        Text(Task.autoFarm.hint, style: strong),
        FilledButton.icon(
          onPressed:
              issue == null && draft.target.valid && draft.budgetIssue == null
              ? widget.preview
              : null,
          icon: const Icon(Icons.fact_check_outlined),
          label: const Text('预检任务'),
        ),
      ],
    ]);
  }
}

class FarmBudget extends StatefulWidget {
  const FarmBudget(
    this.draft, {
    required this.enabled,
    required this.onEdit,
    super.key,
  });
  final Draft draft;
  final bool enabled;
  final VoidCallback onEdit;

  @override
  State<FarmBudget> createState() => _FarmBudgetState();
}

class _FarmBudgetState extends State<FarmBudget> {
  int revision = 0;

  void change(String text) {
    widget.draft.budget = text.trim();
    widget.onEdit();
  }

  @override
  Widget build(BuildContext context) {
    final draft = widget.draft;
    final total = draft.requiredAP;
    final issue = draft.budgetIssue;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        TextFormField(
          key: ValueKey(('ap', revision)),
          initialValue: draft.budget,
          selectAllOnFocus: true,
          enabled: widget.enabled,
          keyboardType: TextInputType.number,
          decoration: const InputDecoration(labelText: '自然 AP 上限'),
          onChanged: change,
        ),
        if (total != null)
          flow([
            Text(
              '${draft.selectedStage!['ap']} AP × ${draft.count} 场 = $total AP',
              style: strong.copyWith(color: issue == null ? sea : amber),
            ),
            if (issue != null && total <= 99999)
              TextButton(
                onPressed: !widget.enabled
                    ? null
                    : () {
                        revision++;
                        change('$total');
                      },
                child: Text('上限设为 $total AP'),
              ),
          ]),
        if (issue != null) Text(issue, style: caption.copyWith(color: amber)),
      ],
    );
  }
}

Widget autoFarmSummary(Json validation, Json options) {
  final Json? stage = validation['stage'];
  final Json? missing = validation['boxOCR'];
  final strategy = validation['autoStrategy'] ?? options['autoStrategy'];
  final source = switch (validation['boxSource']) {
    'capture' => '登录抓包',
    'standalone' => '独立 BOX 清单',
    'inventory' => '本地库存',
    _ => null,
  };
  return Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(farmStrategies[strategy] ?? '全自动周回', style: strong),
      if (stage != null) ...[
        Text(stage['name'] ?? '关卡 ${options['questId']}', style: strong),
        Text(stageLine(stage), style: caption),
      ] else
        Text('关卡 ID ${options['questId']}'),
      if (source != null) Text('BOX 来源 · $source'),
      if (validation['capturedAt'] != null)
        Text('抓包时间 · ${validation['capturedAt']}', style: caption),
      if (options['jpEnemyHashes'] != null)
        Text('本次使用已核对的同关日服敌方样本。', style: strong.copyWith(color: amber)),
      if (missing != null)
        Text(
          missing.isEmpty
              ? '无需扫描 BOX。'
              : '仅补读缺项 · ${missing.entries.map((e) => "${boxStageLabels[e.key] ?? e.key} ${e.value} 项").join("、")}',
          style: caption,
        ),
    ],
  );
}
