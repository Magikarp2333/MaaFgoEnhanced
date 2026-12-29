import 'package:material_ui/material_ui.dart';

import '../session.dart';
import 'fields.dart';
import 'model.dart';
import 'panels.dart';

const classes = {
  'saber': '剑',
  'archer': '弓',
  'lancer': '枪',
  'rider': '骑',
  'caster': '术',
  'assassin': '杀',
  'berserker': '狂',
  'extra': '其他',
};
const stepsMap = {
  'skill': '从者技能',
  'master': '御主技能',
  'enemy': '敌方目标',
  'swap': '换人',
  'spell': '令咒',
  'steps': '嵌套条件组',
};

/// Each nested editor operates on a copy. Cancel discards that level only.
Future<Json?> ruleEditor(
  BuildContext context,
  String title,
  String kind,
  Json source,
) {
  final d = copyJson(source);
  return sheet<Json>(context, title, (ctx, update) {
    Widget flag(String k, String label, {bool initial = false}) =>
        toggle(label, d[k] ?? initial, (v) => update(() => d[k] = v));
    Widget select(String k, String label, Map<String, String> values) =>
        chooseField<String>(
          label,
          d[k] ?? values.keys.first,
          values,
          (v) => update(() => optional(d, k, v == '' ? null : v)),
        );
    Widget number(String k, String label) => digits(
      label,
      d[k],
      (v) => optional(d, k, v),
      key: ValueKey(k),
      width: 137,
    );
    Widget rowsEditor(
      String key,
      String label,
      String type,
      Json initial, {
      int min = 0,
      int max = 100,
      int? col,
    }) {
      final list = (col == null ? d[key] : d[key][col]) as List? ?? [];
      Future<void> edit(int? index) async {
        final value = index == null ? initial : list[index];
        final data = value is List
            ? <String, dynamic>{type == 'control' ? 'steps' : 'values': value}
            : value as Json;
        final result = await ruleEditor(ctx, label, type, data);
        if (!ctx.mounted || result == null) return;
        final out = ['np', 'ready', 'statuses'].contains(type)
            ? result['values']
            : type == 'control'
            ? result['steps']
            : result;
        update(() {
          if (col == null) d[key] = list;
          if (index == null) {
            list.add(out);
          } else {
            list[index] = out;
          }
        });
      }

      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          for (final (i, row) in list.indexed)
            Row(
              children: [
                Expanded(
                  child: TextButton(
                    onPressed: () => edit(i),
                    child: Align(
                      alignment: Alignment.centerLeft,
                      child: Text(
                        '$label ${i + 1}   ${type == 'step' ? stepsMap[stepsMap.keys.where((k) => row.containsKey(k)).firstOrNull] ?? '' : ''}',
                      ),
                    ),
                  ),
                ),
                if (i > 0)
                  IconButton(
                    tooltip: '上移',
                    onPressed: () =>
                        update(() => list.insert(i - 1, list.removeAt(i))),
                    icon: const Icon(Icons.arrow_upward, size: 18),
                  ),
                if (list.length > min)
                  IconButton(
                    tooltip: '删除',
                    onPressed: () => update(() => list.removeAt(i)),
                    icon: const Icon(Icons.remove_circle_outline, size: 18),
                  ),
              ],
            ),
          if (list.length < max)
            TextButton.icon(
              onPressed: () => edit(null),
              icon: const Icon(Icons.add, size: 17),
              label: Text('添加$label'),
            ),
        ],
      );
    }

    Widget cards(String name) => rowsEditor('cards', name, 'cards', {
      'slots': [
        [{}],
        [{}],
        [{}],
      ],
    });
    Widget steps() => rowsEditor('steps', '动作', 'step', {'skill': 1});
    Widget when() => action('编辑触发条件 · ${d['when']?.length ?? 0} 项', () async {
      final rule = await ruleEditor(
        ctx,
        '同时满足以下条件',
        'condition',
        d['when'] ?? {},
      );
      if (ctx.mounted && rule != null) update(() => d['when'] = rule);
    });
    final values = d['values'] as List?;
    final step = stepsMap.keys.where(d.containsKey).firstOrNull ?? 'skill';
    final target = d.containsKey('target')
        ? 'target'
        : d.containsKey('targetMember')
        ? 'targetMember'
        : '';
    final widgets = <Widget>[];
    switch (kind) {
      case 'grand':
        widgets.addAll([
          select('class', '冠位职阶', classes),
          flow([number('main', '主冠位号位'), number('second', '副冠位（可空）')]),
        ]);
      case 'turn':
        widgets.addAll([
          select('mode', '补牌模式', const {'normal': '普通', 'grand': '冠位'}),
          flag('autoSwap', '自动换入主冠位'),
          flag('relaxCrit', '无解时放宽暴击条件'),
          toggle(
            '启动前等牌',
            d['wait'] != null,
            (v) => update(
              () => optional(
                d,
                'wait',
                v ? <String, dynamic>{'limit': 1, 'when': {}} : null,
              ),
            ),
          ),
          if (d['wait'] != null)
            action('设置等待条件和控制动作', () async {
              final r = await ruleEditor(ctx, '等待关键牌', 'wait', d['wait']);
              if (r != null && ctx.mounted) update(() => d['wait'] = r);
            }),
          rowsEditor('blocks', '条件动作组', 'block', {'when': {}, 'steps': []}),
          cards('出卡方案'),
        ]);
      case 'wait':
        widgets.addAll([
          number('limit', '等待回合上限'),
          when(),
          rowsEditor('controls', '等待回合动作组', 'control', {
            'steps': [],
          }, max: d['limit'] ?? 30),
        ]);
      case 'block':
      case 'control':
        widgets.addAll([if (kind == 'block') when(), steps()]);
      case 'condition':
        widgets.addAll([
          flag('invert', '判断结果取反'),
          rowsEditor('np', 'NP 条件', 'np', {
            'values': [1, '>=', 100],
          }, max: 6),
          rowsEditor('ready', '宝具就绪条件', 'ready', {
            'values': [1, 'number', true],
          }, max: 3),
          rowsEditor('statuses', '状态条件', 'statuses', {
            'values': [1, 'sleep', true],
          }, max: 12),
          cards('手牌条件（任一组命中）'),
        ]);
      case 'np':
      case 'ready':
      case 'statuses':
        final v = values!;
        widgets.addAll([
          digits('前排号位', v[0], (n) => v[0] = n),
          if (kind == 'np') ...[
            chooseField('比较方式', v[1], const {
              '>=': '不低于',
              '<=': '不高于',
            }, (s) => update(() => v[1] = s)),
            digits('NP %', v[2], (n) => v[2] = n),
          ] else ...[
            if (kind == 'ready')
              chooseField('判断方式', v[1], const {
                'number': 'NP ≥ 100%',
                'card': '宝具卡',
                'gauge': '亮条',
              }, (s) => update(() => v[1] = s))
            else
              line('状态模板名', v[1], (s) => v[1] = s.trim()),
            toggle(
              kind == 'ready' ? '已就绪' : '有此状态',
              v[2],
              (b) => update(() => v[2] = b),
            ),
          ],
        ]);
      case 'step':
        widgets.addAll([
          chooseField<String>(
            '类型',
            step,
            stepsMap,
            (v) => update(() {
              d.clear();
              if (v == 'steps') {
                d.addAll({'steps': [], 'when': {}});
              } else if (v == 'spell') {
                d.addAll({'spell': 'np', 'target': 1});
              } else {
                d[v] = v == 'swap' ? [1, 4] : 1;
              }
            }),
          ),
          if (step == 'steps') ...[
            when(),
            steps(),
          ] else if (step == 'swap')
            flow([
              for (int i = 0; i < 2; i++)
                digits(
                  i == 0 ? '前排 1–3' : '后排 4–6',
                  d['swap'][i],
                  (n) => d['swap'][i] = n,
                ),
            ])
          else ...[
            if (step == 'skill') number('member', '初始成员（可空）'),
            if (step == 'spell')
              select('spell', '令咒效果', const {'np': '充能', 'heal': '回复'})
            else
              number(
                step,
                step == 'enemy'
                    ? '敌方号位'
                    : step == 'skill'
                    ? '技能序号 1–9'
                    : '技能序号 1–3',
              ),
            if (step != 'enemy') ...[
              chooseField(
                '指定目标',
                target,
                {
                  if (step != 'spell') '': '无',
                  'target': '当前号位',
                  'targetMember': '初始成员',
                },
                (v) => update(() {
                  d.remove('target');
                  d.remove('targetMember');
                  if (v != '') d[v] = 1;
                }),
              ),
              if (target != '') number(target, '目标'),
            ],
          ],
        ]);
      case 'cards':
        widgets.addAll([
          select('chain', '连携', const {
            'any': '不限',
            'same': '同色',
            'BAQ': '红蓝绿',
          }),
          flag('colorFirst', '候选顺序优先于暴击', initial: true),
          for (int i = 0; i < 2; i++)
            toggle(
              '第 ${i + 1}、${i + 2} 张普通卡来自不同从者',
              d['different']?[i] ?? false,
              (v) => update(() => (d['different'] ??= [false, false])[i] = v),
            ),
          for (int i = 0; i < 3; i++)
            rowsEditor(
              'slots',
              '第 ${i + 1} 张候选',
              'selector',
              {},
              min: 1,
              max: 40,
              col: i,
            ),
          rowsEditor('include', '必含卡', 'selector', {}, max: 8),
          rowsEditor('exclude', '排除卡', 'selector', {}, max: 8),
        ]);
      case 'selector':
        widgets.addAll([
          select('kind', '卡种', const {'face': '普通卡', 'np': '宝具', 'any': '不限'}),
          select('color', '卡色', const {'': '不限', 'B': '红', 'A': '蓝', 'Q': '绿'}),
          select('role', '冠位', const {
            '': '不限',
            'main': '主',
            'second': '副',
            'grand': '主或副',
          }),
          flow([
            number('slot', '当前号位'),
            number('member', '初始成员'),
            number('minCrit', '最低暴击 %'),
            number('maxCrit', '最高暴击 %'),
          ]),
          line(
            '纹章模板名',
            d['code'],
            (v) => optional(d, 'code', v.isEmpty ? null : v.trim()),
          ),
        ]);
    }
    return stack([...widgets, footer(ctx, '确定', () => Navigator.pop(ctx, d))]);
  }, width: 565);
}
