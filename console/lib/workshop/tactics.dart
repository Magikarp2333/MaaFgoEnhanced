import 'dart:convert';

import 'package:material_ui/material_ui.dart';

import '../session.dart';
import '../widgets.dart';
import 'fields.dart';
import 'model.dart';
import 'rules.dart';
import 'panels.dart';
import '../tasks.dart';

Future<Json?> condition(BuildContext context) async {
  int actor = 1, number = 1, target = 0, monitor = 1, threshold = 79;
  String comparison = '<=';
  const slots = {1: '前排 1', 2: '前排 2', 3: '前排 3'};
  return sheet<Json>(
    context,
    '添加 NP 条件技能',
    (ctx, update) => Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        chooseField('观察对象', monitor, slots, (v) => update(() => monitor = v)),
        gap,
        Row(
          children: [
            Expanded(
              child: chooseField('条件', comparison, {
                '<=': 'NP 不高于',
                '>=': 'NP 不低于',
              }, (v) => update(() => comparison = v)),
            ),
            space,
            digits('NP %', threshold, (n) => threshold = n ?? 0),
          ],
        ),
        gap,
        Row(
          children: [
            Expanded(
              child: chooseField(
                '执行者',
                actor,
                slots,
                (v) => update(() => actor = v),
              ),
            ),
            space,
            Expanded(
              child: chooseField('技能', number, {
                1: '技能 1',
                2: '技能 2',
                3: '技能 3',
              }, (v) => update(() => number = v)),
            ),
          ],
        ),
        gap,
        chooseField('我方目标', target, {
          0: '无指定目标',
          ...slots,
        }, (v) => update(() => target = v)),
        Align(
          alignment: Alignment.centerRight,
          child: footer(
            ctx,
            '添加',
            () => Navigator.pop(ctx, <String, dynamic>{
              'when': {
                'np': [
                  [monitor, comparison, threshold],
                ],
              },
              'steps': [
                {
                  'skill': (actor - 1) * 3 + number,
                  if (target != 0) 'target': target,
                },
              ],
            }),
          ),
        ),
      ],
    ),
  );
}

Future<void> tactics(
  BuildContext context,
  WorkshopModel model,
  Apply apply,
) async {
  final actions = rows(model.document['actions']);
  final count = actions.where((e) => e['type'] == 'attack').length;
  if (count == 0) {
    toast(context, '请先添加一个攻击回合');
    return;
  }
  if (actions.any(
    (a) =>
        a['maaExtraTurns'] is List && (a['maaExtraTurns'] as List).isNotEmpty,
  )) {
    toast(context, '动态策略和额外回合不能同时使用。');
    return;
  }
  final original = model.document['delegate']?['maaTactics'];
  final cfg = copyJson(original ?? {});
  final rules = List<Json>.of(rows(cfg['turns']));
  String waves = (cfg['waves'] as List? ?? []).join(' / ');
  final extras = List<Json>.of(rows(cfg['extra']));
  String? error;
  int index = 0;
  final ok = await sheet<String>(context, '动态策略', (ctx, update) {
    final blocks = rows(rules.elementAtOrNull(index)?['blocks']);
    final waveCount = waves.trim().isEmpty
        ? 0
        : waves.trim().split(RegExp(r'[\s/,，、]+')).length.clamp(0, 30);
    Future<void> editRule(List<Json> list, int i, String title) async {
      final result = await ruleEditor(
        ctx,
        title,
        'turn',
        list.elementAtOrNull(i) ?? {},
      );
      if (result != null && ctx.mounted) {
        update(() {
          while (list.length <= i) {
            list.add({});
          }
          list[i] = result;
        });
      }
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('共 $count 个攻击回合。填写每一波的回合数，留空按固定顺序执行。', style: caption),
        gap,
        TextFormField(
          initialValue: waves,
          onChanged: (v) => update(() => waves = v),
          decoration: const InputDecoration(
            labelText: '波次分配',
            hintText: '例如 1 / 2 / 1',
          ),
        ),
        toggle(
          '末面允许借用后续回合',
          cfg['borrowLast'] == true,
          (v) => update(() => cfg['borrowLast'] = v),
        ),
        flow([
          action(cfg['grand'] == null ? '设置冠位阵容' : '编辑冠位阵容', () async {
            final r = await ruleEditor(
              ctx,
              '冠位阵容',
              'grand',
              cfg['grand'] ?? {'class': 'archer', 'main': 1},
            );
            if (r != null && ctx.mounted) update(() => cfg['grand'] = r);
          }),
          if (cfg['grand'] != null)
            action('清除冠位', () => update(() => cfg.remove('grand'))),
        ]),
        if (waveCount > 0 || extras.isNotEmpty)
          group('分波补刀', [
            for (int i = 0; i < waveCount; i++)
              action(
                '第 ${i + 1} 面补刀',
                () => editRule(extras, i, '第 ${i + 1} 面补刀'),
              ),
            if (extras.isNotEmpty)
              action('清除全部补刀', () => update(() => extras.clear())),
          ]),
        const Divider(),
        gap,
        chooseField('条件技能所属回合', index, {
          for (int i = 0; i < count; i++) i: '第 ${i + 1} 回合',
        }, (v) => update(() => index = v)),
        gap,
        flow([
          action(
            '编辑条件、等牌与出卡',
            () => editRule(rules, index, '第 ${index + 1} 回合'),
          ),
          if (index < rules.length)
            action('清空本回合', () => update(() => rules[index] = {})),
        ]),
        gap,
        Text('条件命中后先执行以下动作，再执行本回合的固定技能。', style: caption),
        for (final (i, block) in blocks.indexed)
          ListTile(
            title: Text('条件组 ${i + 1}', style: strong),
            subtitle: Text(
              jsonEncode(block),
              maxLines: 3,
              overflow: TextOverflow.ellipsis,
            ),
            trailing: IconButton(
              tooltip: '移除条件组',
              icon: const Icon(Icons.remove_circle_outline_rounded),
              onPressed: () => update(() {
                (rules[index]['blocks'] as List).removeAt(i);
              }),
            ),
          ),
        TextButton.icon(
          onPressed: () async {
            final block = await condition(ctx);
            if (block == null || !ctx.mounted) return;
            update(() {
              while (rules.length <= index) {
                rules.add({});
              }
              (rules[index]['blocks'] ??= <dynamic>[]).add(block);
            });
          },
          icon: const Icon(Icons.add_rounded),
          label: const Text('添加 NP 条件技能'),
        ),
        if (model.native)
          action('预览规则并检查模板', () async {
            try {
              final doc = copyJson(model.document);
              final draft = {
                ...cfg,
                'turns': rules,
                'extra': extras,
                'waves': waves.trim().isEmpty
                    ? []
                    : waves
                          .trim()
                          .split(RegExp(r'[\s/,，、]+'))
                          .map(int.parse)
                          .toList(),
              };
              (doc['delegate'] ??= <String, dynamic>{})['maaTactics'] = draft;
              final result = await model.tool('audit', {'data': doc});
              if (ctx.mounted) {
                await reportDialog(ctx, '策略检查', {'规则': draft, ...result});
              }
            } catch (e) {
              if (ctx.mounted) update(() => error = message(e));
            }
          }),
        if (error != null) Text(error!, style: TextStyle(color: bad)),
        Align(
          alignment: Alignment.centerRight,
          child: footer(
            ctx,
            '应用',
            () {
              final values = waves.trim().isEmpty
                  ? <int>[]
                  : waves
                        .trim()
                        .split(RegExp(r'[\s/,，、]+'))
                        .map((v) => int.tryParse(v) ?? -1)
                        .toList();
              if (values.length > 30 ||
                  values.any((n) => n < 0 || n > 100) ||
                  values.isNotEmpty &&
                      values.reduce((a, b) => a + b) != count) {
                update(() => error = '请使用 0 到 100 的整数，合计应为 $count。');
                return;
              }
              if (extras.length > values.length) {
                update(() => error = '仍有未分配的补刀，请先清除或调整波次。');
                return;
              }
              optional(cfg, 'extra', extras.isEmpty ? null : extras);
              cfg['turns'] = rules;
              cfg['waves'] = values;
              Navigator.pop(ctx, 'apply');
            },
            extra: original == null
                ? null
                : TextButton(
                    onPressed: () async {
                      if (await ask(
                            ctx,
                            '移除动态策略',
                            '同时移除波次、条件技能、冠位规则与动态选卡。可撤销。',
                            '移除',
                          ) &&
                          ctx.mounted) {
                        Navigator.pop(ctx, 'remove');
                      }
                    },
                    child: Text('移除策略', style: TextStyle(color: bad)),
                  ),
          ),
        ),
      ],
    );
  });
  if (ok == null || !context.mounted) return;
  apply((doc) {
    final delegate = doc['delegate'] ??= <String, dynamic>{};
    optional(delegate, 'maaTactics', ok == 'remove' ? null : cfg);
  });
}
