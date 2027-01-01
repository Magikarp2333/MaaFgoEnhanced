import 'package:material_ui/material_ui.dart';

import 'current_quest.dart';
import 'run_counter.dart';
import 'schema_form.dart';
import 'session.dart';
import 'tasks.dart';
import 'widgets.dart';
import 'workshop/fields.dart';
import 'workshop/panels.dart';

String _stageLine(Json stage) => [
  if (stage['detail'] == null && stage['chapter'] != null) stage['chapter'],
  questSummary(stage),
  'ID ${stage['questId']}',
  if (stage['stormPods'] == 1) '每场 1 个风暴罐',
].join('  ·  ');

Future<Json?> _chooseStage(BuildContext context, Workspace w) {
  final api = w.api as WorkshopGateway;
  Future<Json> load() => api.workshop(w.device, 'farmStages', {});
  Future<Json>? result;
  var query = '';
  return sheet<Json>(
    context,
    '选择周回关卡',
    (ctx, update) => stack([
      TextField(
        autofocus: true,
        decoration: const InputDecoration(
          labelText: '按章节、关卡名或 ID 搜索',
          prefixIcon: Icon(Icons.search),
        ),
        onChanged: (s) => update(() => query = s.trim().toLowerCase()),
      ),
      FutureBuilder<Json>(
        future: result ??= load(),
        builder: (_, snapshot) {
          if (snapshot.hasError) {
            return stack([
              Text(message(snapshot.error!), style: caption),
              action('重新加载', () => update(() => result = load())),
            ]);
          }
          if (!snapshot.hasData) return const LinearProgressIndicator();
          final matches = rows(snapshot.data!['stages']).where((s) {
            if (s['questId'] is! int ||
                s['questId'] <= 0 ||
                s['phase'] is! int ||
                s['phase'] <= 0 ||
                s['name'] is! String) {
              return false;
            }
            return '${s['name']} ${_stageLine(s)}'.toLowerCase().contains(
              query,
            );
          }).toList();
          if (matches.isEmpty) return const Text('没有找到可周回的关卡。');
          return SizedBox(
            height: 360,
            child: ListView.builder(
              key: ValueKey(query),
              itemCount: matches.length,
              itemBuilder: (_, i) {
                final row = matches[i];
                return ListTile(
                  contentPadding: EdgeInsets.zero,
                  title: Text(row['name'], style: strong),
                  subtitle: Text(_stageLine(row), style: caption),
                  trailing: const Icon(Icons.chevron_right),
                  onTap: () => Navigator.pop(ctx, row),
                );
              },
            ),
          );
        },
      ),
    ]),
  );
}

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
  int budgetRevision = 0;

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
    final selected = await _chooseStage(context, w);
    if (!mounted || selected == null || scope != w.draftScope || !enabled) {
      return;
    }
    setState(() {
      farm.recognize = false;
      farm.select(selected);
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
    final ap = int.tryParse(draft.budget, radix: 10) ?? 0;
    final total = stage?['ap'] is int && draft.target.valid
        ? (stage!['ap'] as int) * draft.count
        : null;
    final issue =
        farm.issue ??
        (ap < 1 || ap > 99999 ? '自然 AP 上限应在 1 到 99999 之间。' : null);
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
            if (farm.recognize) setState(() => farm.select(result));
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
                    Text(_stageLine(stage), style: caption),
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
              onSelected: enabled
                  ? (_) => setState(() => farm.strategy = e.key)
                  : null,
            ),
        ]),
        Text(switch (farm.strategy) {
          'speed' => '用 Laplace 试算，优先选择换人和操作少的队伍。支持自由本、冠位本。',
          'bond' => '用 Laplace 试算，优先提高本批的有效羁绊收益。支持自由本、冠位本。',
          _ => '按 BOX 组队并使用原生战斗，无需安装 Laplace。支持自由本和日常本。',
        }, style: caption),
        RunCounter(
          target: draft.target,
          onChanged: (value) => setState(() => draft.countText = value),
        ),
        input(
          '自然 AP 上限',
          draft.budget,
          (s) => draft.budget = s,
          key: ValueKey(('ap', budgetRevision)),
        ),
        if (total != null)
          flow([
            Text(
              '本批预计消耗 $total AP',
              style: strong.copyWith(color: ap < total ? amber : sea),
            ),
            if (ap < total && total <= 99999)
              TextButton(
                onPressed: !enabled
                    ? null
                    : () => setState(() {
                        draft.budget = '$total';
                        budgetRevision++;
                      }),
                child: Text('上限设为 $total AP'),
              ),
          ]),
        if (farm.canUsePods && (byId || farm.grand)) ...[
          input(
            '风暴罐上限',
            farm.pods,
            (s) => farm.pods = s,
            key: ValueKey(('pods', farm.quest)),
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
          onPressed: issue == null && draft.target.valid
              ? widget.preview
              : null,
          icon: const Icon(Icons.fact_check_outlined),
          label: const Text('预检任务'),
        ),
      ],
    ]);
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
        Text(_stageLine(stage), style: caption),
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
