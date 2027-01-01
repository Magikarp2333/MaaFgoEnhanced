import 'dart:async';
import 'dart:convert';

import 'package:material_ui/material_ui.dart';

import '../components.dart';
import '../current_quest.dart';
import '../stage_picker.dart';
import '../session.dart';
import '../tasks.dart';
import '../widgets.dart';
import 'model.dart';
import 'fields.dart';
import 'box.dart';
import 'panels.dart';

Future<void> strategy(
  BuildContext context,
  WorkshopModel model,
  Apply apply,
) async {
  final cfg = copyJson(
    model.document['maaAdvancedStrategy'] ??
        model.catalog!.defaults['newBattle']['maaAdvancedStrategy'] ??
        {},
  );
  final opening = copyJson(
    cfg['openingHand'] ??
        {
          'enabled': false,
          'requiredColors': ['B', 'Q'],
          'maxWaitTurns': 2,
        },
  );
  String overrides = pretty(cfg['nativeStrategyOverrides'] ?? {}),
      colors = (opening['requiredColors'] as List? ?? ['B', 'Q']).join(', '),
      problem = '';
  final ok = await sheet<bool>(
    context,
    '自动战斗策略',
    (ctx, update) => Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        chooseField<String>('自动补牌', cfg['preset'] ?? 'balanced', const {
          'balanced': '平衡 · 三色与勇猛链',
          'mighty': '三色链',
          'brave': '同一从者勇猛链',
          'np': '蓝卡与 NP 回收',
          'stars': '绿卡与打星',
          'same_color': '同色连携',
          'legacy': '沿用原策略',
        }, (s) => update(() => cfg['preset'] = s)),
        gap,
        chooseField<String>('补牌顺序', cfg['fillPriority'] ?? 'servant', const {
          'servant': '优先从者',
          'chain': '优先连携',
        }, (s) => update(() => cfg['fillPriority'] = s)),
        gap,
        digits('回合上限', cfg['maxTurns'] ?? 40, (n) => cfg['maxTurns'] = n),
        toggle(
          '允许自动释放从者技能',
          cfg['autoServantSkills'] != false,
          (v) => update(() => cfg['autoServantSkills'] = v),
        ),
        group('主攻手与开局等牌', [
          chooseField<Object>('优先补牌', cfg['preferredAttacker'] ?? '', {
            '': '跟随默认',
            1: '前排 1',
            2: '前排 2',
            3: '前排 3',
            if (cfg['preferredAttacker'] is String &&
                cfg['preferredAttacker'] != '')
              cfg['preferredAttacker']:
                  model.catalog!.byId[int.tryParse(
                    cfg['preferredAttacker'],
                  )]?['name'] ??
                  cfg['preferredAttacker'],
          }, (v) => update(() => cfg['preferredAttacker'] = v)),
          action('按从者指定主攻手', () async {
            final s = await catalogPicker(ctx, model, EntryKind.servant);
            if (s != null && ctx.mounted) {
              update(() => cfg['preferredAttacker'] = '${s['id']}');
            }
          }),
          toggle(
            '开局等待关键牌',
            opening['enabled'] == true,
            (v) => update(() => opening['enabled'] = v),
          ),
          if (opening['enabled'] == true) ...[
            action(
              model.catalog!.byId[int.tryParse(
                    '${opening['servantId']}',
                  )]?['name'] ??
                  '指定等牌从者',
              () async {
                final s = await catalogPicker(ctx, model, EntryKind.servant);
                if (s != null && ctx.mounted) {
                  update(() => opening['servantId'] = s['id']);
                }
              },
            ),
            if (opening['servantId'] != null)
              action('清除等牌从者', () => update(() => opening['servantId'] = null)),
            digits(
              '前排号位',
              opening['servantSlot'],
              (n) => opening['servantSlot'] = n,
            ),
            line('牌色 B / A / Q，逗号分隔', colors, (v) => colors = v),
            digits(
              '等待上限（0–5）',
              opening['maxWaitTurns'],
              (n) => opening['maxWaitTurns'] = n,
              width: 168,
            ),
          ],
        ]),
        group('原生策略微调', [
          line('覆盖参数 JSON', overrides, (v) => overrides = v, lines: 4),
        ]),
        if (problem.isNotEmpty) Text(problem, style: TextStyle(color: bad)),
        Align(
          alignment: Alignment.centerRight,
          child: footer(ctx, '应用', () {
            try {
              final params = jsonDecode(overrides);
              final keys = colors.toUpperCase().trim().split(
                RegExp(r'[\s,，、]+'),
              );
              if (params is! Json ||
                  keys.length > 3 ||
                  keys.any((k) => !['A', 'B', 'Q'].contains(k))) {
                throw const FormatException('请检查牌色和覆盖参数');
              }
              cfg['openingHand'] = {...opening, 'requiredColors': keys};
              cfg['nativeStrategyOverrides'] = params;
              Navigator.pop(ctx, true);
            } catch (e) {
              update(() => problem = message(e));
            }
          }),
        ),
      ],
    ),
  );
  if (ok == true && context.mounted) {
    apply((doc) => doc['maaAdvancedStrategy'] = cfg);
  }
}

List<int> rotationIds(String value, Catalog cat) {
  final ids = <int>{};
  final source = String.fromCharCodes(
    value.runes.map((r) => r >= 0xff01 && r <= 0xff5e ? r - 0xfee0 : r),
  );
  for (final part
      in source
          .trim()
          .replaceFirst(RegExp(r'^\['), '')
          .replaceFirst(RegExp(r'\]$'), '')
          .split(RegExp(r'[\s,、;|]+'))) {
    if (part.isEmpty) continue;
    final m = RegExp(
      r'^(no\.?|#)?(\d+)$',
      caseSensitive: false,
    ).firstMatch(part);
    final n = int.tryParse(m?[2] ?? '');
    int? id;
    if (n != null) {
      if (m?[1] == null) id = cat.byId[n]?['id'];
      id ??= cat.servants
          .where((s) => s['collectionNo'] == n)
          .firstOrNull?['id'];
    }
    if (id == null) throw FormatException('无法识别「$part」，已保留原名单');
    ids.add(id);
  }
  if (ids.isEmpty) throw const FormatException('请填写从者 ID 或图鉴编号');
  return ids.toList();
}

Future<void> rotation(
  BuildContext context,
  WorkshopModel model,
  Apply apply,
) async {
  final cfg = copyJson(
    model.document['maaBondRotation'] ??
        {'enabled': true, 'replaceMax': true, 'replaceNine': false},
  );
  final ids = List<int>.from(cfg['servantIds'] ?? []);
  final previous = <List<int>>[];
  void remember() => previous.add(List.of(ids));
  final party = members(model.document);
  final flexible = party.every((m) => !identified(m) || isSupport(m));
  final eligible = [
    for (final (i, m) in party.indexed)
      if (!isSupport(m) && (flexible || identified(m))) i + 1,
  ];
  final slots = List<int>.from(cfg['slots'] ?? eligible)
      .where(eligible.contains)
      .toSet();
  final cat = model.catalog!;
  final ok = await sheet<bool>(context, '满绊换人', (ctx, update) {
    final enabled = cfg['enabled'] == true;
    Widget slotTile(int i) {
      final m = party[i];
      final slot = i + 1;
      final allowed = eligible.contains(slot);
      final selected = slots.contains(slot);
      final note = isSupport(m)
          ? '助战 · 跳过'
          : !allowed
          ? '空位 · 跳过'
          : identified(m)
          ? cat.member(m)
          : '待编队';
      return Expanded(
        child: Tooltip(
          message: '$slot 号位 · ${isSupport(m) ? cat.member(m) : note}',
          child: Tile(
            key: ValueKey('rotation-slot-$slot'),
            padding: 5,
            border: true,
            selected: selected,
            color: !allowed ? sky : null,
            tap: allowed
                ? () => update(() {
                    if (!slots.remove(slot)) slots.add(slot);
                  })
                : null,
            child: Column(
              children: [
                Row(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    Icon(
                      !allowed
                          ? Icons.block
                          : selected
                          ? Icons.check_circle
                          : Icons.radio_button_unchecked,
                      color: selected ? sea : muted,
                      size: 16,
                    ),
                    Flexible(
                      child: Text(
                        ' $slot 号位',
                        style: caption,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 5),
                Portrait(model.workspace.api, m?['svtId'], size: 40),
                if (isSupport(m) && identified(m))
                  Text(
                    cat.member(m),
                    style: caption,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                Text(
                  note,
                  style: allowed ? strong : caption,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  textAlign: TextAlign.center,
                ),
              ],
            ),
          ),
        ),
      );
    }

    final ready =
        !enabled ||
        ((cfg['replaceMax'] == true || cfg['replaceNine'] == true) &&
            slots.isNotEmpty &&
            ids.isNotEmpty);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        toggle('启用轮换', enabled, (v) => update(() => cfg['enabled'] = v)),
        if (enabled) ...[
          toggle(
            '达到羁绊上限时换人',
            cfg['replaceMax'] == true,
            (v) => update(() => cfg['replaceMax'] = v),
          ),
          toggle(
            '升到羁绊 9 时换人',
            cfg['replaceNine'] == true,
            (v) => update(() => cfg['replaceNine'] = v),
          ),
          Text('参与轮换的位置', style: strong),
          Text(
            flexible
                ? '尚未指定自有从者，可先选位置。实际轮换时跳过助战和空位。'
                : '点选参与轮换的自有从者，助战和空位自动跳过。',
            style: caption,
          ),
          flow([
            action(
              '只换后排',
              eligible.any((n) => n > 3)
                  ? () => update(
                      () => slots
                        ..clear()
                        ..addAll(eligible.where((n) => n > 3)),
                    )
                  : null,
            ),
            action(
              '全选可换位置',
              () => update(
                () => slots
                  ..clear()
                  ..addAll(eligible),
              ),
            ),
          ]),
          for (final start in [0, 3]) ...[
            Text(start == 0 ? '前排' : '后排', style: caption),
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                slotTile(start),
                space,
                slotTile(start + 1),
                space,
                slotTile(start + 2),
              ],
            ),
          ],
          gap,
          Text('按添加顺序选择替补，点名字可调整顺序。', style: strong),
          flow([
            action(
              '复制名单',
              ids.isEmpty ? null : () => copyText(ctx, ids.join(',')),
            ),
            action('粘贴名单', () async {
              final text = await prompt(
                ctx,
                '粘贴替补名单',
                '',
                multiline: true,
                note: '填写 ID 或 #图鉴编号，用逗号或换行分隔。确认后替换当前名单。',
              );
              if (!ctx.mounted || text == null) return;
              try {
                final list = rotationIds(text, cat);
                update(() {
                  remember();
                  ids
                    ..clear()
                    ..addAll(list);
                });
              } catch (e) {
                await reportDialog(ctx, '请核对名单', message(e));
              }
            }),
            action(
              '撤销名单修改',
              previous.isEmpty
                  ? null
                  : () => update(() {
                      ids
                        ..clear()
                        ..addAll(previous.removeLast());
                    }),
            ),
          ]),
          Wrap(
            spacing: 6,
            runSpacing: 4,
            children: [
              for (final (index, id) in ids.indexed)
                InputChip(
                  avatar: Portrait(model.workspace.api, id, size: 22),
                  label: Text(
                    '${index + 1} · ${cat.member({'svtId': id})}',
                    overflow: TextOverflow.ellipsis,
                  ),
                  onPressed: () async {
                    final dest = await sheet<int>(
                      ctx,
                      '移动至第几位',
                      (c, _) => ConstrainedBox(
                        constraints: const BoxConstraints(maxHeight: 440),
                        child: ListView.builder(
                          shrinkWrap: true,
                          itemCount: ids.length,
                          itemBuilder: (_, i) => ListTile(
                            leading: Portrait(model.workspace.api, ids[i]),
                            title: Text(
                              '${i + 1} · ${cat.member({'svtId': ids[i]})}',
                            ),
                            selected: i == index,
                            onTap: () => Navigator.pop(c, i),
                          ),
                        ),
                      ),
                    );
                    if (ctx.mounted && dest != null && dest != index) {
                      update(() {
                        remember();
                        ids.insert(dest, ids.removeAt(index));
                      });
                    }
                  },
                  onDeleted: () => update(() {
                    remember();
                    ids.removeAt(index);
                  }),
                ),
              ActionChip(
                avatar: const Icon(Icons.add_rounded),
                label: const Text('添加候选'),
                onPressed: () async {
                  final row = await catalogPicker(
                    ctx,
                    model,
                    EntryKind.servant,
                  );
                  if (row != null && ctx.mounted && !ids.contains(row['id'])) {
                    update(() {
                      remember();
                      ids.add(row['id']);
                    });
                  }
                },
              ),
            ],
          ),
          if (!ready) Text('请至少选择一个条件、一个位置与一名候选。', style: caption),
        ],
        Align(
          alignment: Alignment.centerRight,
          child: footer(
            ctx,
            '应用',
            ready ? () => Navigator.pop(ctx, true) : null,
          ),
        ),
      ],
    );
  });
  if (ok == true && context.mounted) {
    apply(
      (d) => d['maaBondRotation'] = {
        ...cfg,
        'slots': slots.toList()..sort(),
        'servantIds': ids,
      },
    );
  }
}

Widget lineup(WorkshopModel model, Json data) {
  final cat = model.catalog!;
  return Column(
    children: [
      for (final (i, m) in members(data).indexed)
        if (m != null)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 4),
            child: Row(
              children: [
                Text('${i + 1}', style: caption),
                space,
                Portrait(model.workspace.api, m['svtId'], size: 38),
                space,
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(cat.member(m), style: strong),
                      Text(cat.equip(ceOf(m)), style: caption),
                    ],
                  ),
                ),
                if (isSupport(m)) Pill('助战', color: sea),
              ],
            ),
          ),
    ],
  );
}

Future<void> bondPreview(
  BuildContext context,
  WorkshopModel model,
  bool fill,
  Apply apply,
) async {
  final options = <String, dynamic>{
    'bondBase': 1200,
    if (fill) 'excludeBondSlots': <int>[],
    if (fill) ...{
      'costLimit': model.limit,
      'modifyEquips': false,
      'preferFullEquips': false,
      'preferOwnerBond': false,
      'ownedServantsOnly': true,
      'ownedEquipsOnly': true,
      'confirmedMlbOnly': false,
      'preferredRarity': 5,
      'allowedClassKeys': <String>[],
      'excludeServantIds': <int>[],
      'excludeMaxBondServants': true,
    } else ...{
      'runs': 1,
      'teaRuns': 0,
      'frontBonus': true,
      'useInventory': true,
      'slots': <String, dynamic>{},
      'teaMultiplier': 2,
      'eventPercent': 0,
    },
  };
  final party = members(model.document);
  final ok = await sheet<bool>(
    context,
    fill ? '自动羁绊补位' : '羁绊预估',
    (ctx, update) => Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Wrap(
          spacing: 10,
          runSpacing: 10,
          children: [
            for (final key in options.keys)
              if (options[key] is int &&
                  !['reservedSupportSlot', 'currentCost'].contains(key))
                digits(
                  const {
                    'bondBase': '基础羁绊',
                    'preferredRarity': '优先星级',
                    'costLimit': 'COST 上限',
                    'runs': '周回场次',
                    'teaRuns': '茶壶场次',
                    'teaMultiplier': '茶壶倍率',
                    'eventPercent': '活动加成 %',
                  }[key]!,
                  options[key],
                  (n) => options[key] = n ?? 0,
                  length: 6,
                ),
          ],
        ),
        gap,
        if (fill) ...[
          if (!party.any(isSupport))
            chooseField<int>(
              '预留助战',
              options['reservedSupportSlot'] ?? -1,
              {
                -1: '不预留',
                for (final (i, m) in party.indexed)
                  if (m == null) i: '${i + 1} 号位',
              },
              (v) => update(
                () =>
                    optional(options, 'reservedSupportSlot', v < 0 ? null : v),
              ),
            ),
          toggle(
            '允许替换已选礼装',
            options['modifyEquips'],
            (v) => update(() => options['modifyEquips'] = v),
          ),
          toggle(
            '排除已知满绊从者',
            options['excludeMaxBondServants'],
            (v) => update(() => options['excludeMaxBondServants'] = v),
          ),
        ],
        if (!fill)
          group('各位置与活动加成', [
            for (final e in const {
              'frontBonus': '前排加成',
              'useInventory': '使用库存羁绊进度',
            }.entries)
              toggle(
                e.value,
                options[e.key],
                (v) => update(() => options[e.key] = v),
              ),
            for (final (i, r) in party.indexed)
              if (r != null && !isSupport(r)) ...[
                Text('${i + 1} · ${model.catalog!.member(r)}', style: strong),
                flow([
                  for (final e in const {
                    'remaining': '距上限',
                    'to15': '距绊 15',
                    'eventPercent': '活动 %',
                  }.entries)
                    digits(
                      e.value,
                      options['slots']['${i + 1}']?[e.key],
                      (v) => optional(
                        options['slots']['${i + 1}'] ??= <String, dynamic>{},
                        e.key,
                        v,
                      ),
                      length: 9,
                    ),
                ]),
              ],
          ]),
        if (fill)
          group('不计羁绊的号位', [
            flow([
              for (final (i, r) in party.indexed)
                if (r != null && !isSupport(r))
                  FilterChip(
                    label: Text('${i + 1} · ${model.catalog!.member(r)}'),
                    selected: options['excludeBondSlots'].contains(i),
                    onSelected: (v) => update(() {
                      if (v) {
                        options['excludeBondSlots'].add(i);
                      } else {
                        options['excludeBondSlots'].remove(i);
                      }
                    }),
                  ),
            ]),
          ]),
        if (fill)
          group('补位与礼装偏好', [
            for (final e in const {
              'preferFullEquips': '优先满礼装',
              'preferOwnerBond': '优先自身羁绊收益',
              'ownedServantsOnly': '只用持有从者',
              'ownedEquipsOnly': '只用持有礼装',
              'confirmedMlbOnly': '仅采用已确认满破的加成',
            }.entries)
              toggle(
                e.value,
                options[e.key],
                (v) => update(() => options[e.key] = v),
              ),
            digits(
              '当前 COST（手动）',
              options['currentCost'],
              (v) => optional(options, 'currentCost', v),
              width: 180,
            ),
            Text('允许的职阶 · 留空不限', style: caption),
            flow([
              for (final k in {
                for (final s in model.catalog!.servants)
                  if (s['classKey'] != null) s['classKey']: s['className'],
              }.entries)
                FilterChip(
                  label: Text(k.value ?? k.key),
                  selected: options['allowedClassKeys'].contains(k.key),
                  onSelected: (v) => update(() {
                    if (v) {
                      options['allowedClassKeys'].add(k.key);
                    } else {
                      options['allowedClassKeys'].remove(k.key);
                    }
                  }),
                ),
            ]),
            flow([
              action('排除从者', () async {
                final s = await catalogPicker(ctx, model, EntryKind.servant);
                if (s != null &&
                    ctx.mounted &&
                    !options['excludeServantIds'].contains(s['id'])) {
                  update(() => options['excludeServantIds'].add(s['id']));
                }
              }),
              for (final id in options['excludeServantIds'])
                InputChip(
                  label: Text(model.catalog!.byId[id]!['name']),
                  onDeleted: () =>
                      update(() => options['excludeServantIds'].remove(id)),
                ),
            ]),
          ]),
        Text('使用当前实例的本地 BOX 试算，不操作游戏。', style: caption),
        Align(
          alignment: Alignment.centerRight,
          child: footer(ctx, '预览结果', () => Navigator.pop(ctx, true)),
        ),
      ],
    ),
  );
  if (ok != true || !context.mounted) return;
  final data = await model.workspace.call(fill ? 'autofill' : 'bond_forecast', {
    'data': model.document,
    'options': options,
  });
  if (!context.mounted) return;
  final s = data['summary'];
  final accept = await sheet<bool>(
    context,
    fill ? '补位预览' : '预计羁绊收益',
    (ctx, _) => Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (fill) ...[
          Text(
            'COST  ${s['beforeCost']} → ${s['afterCost']}   ·   羁绊增量  ${s['gain']}',
            style: strong,
          ),
          gap,
          lineup(model, data['data']),
        ] else ...[
          Text(
            '${s['runs']} 场   ·   有效 ${s['effective']}   ·   溢出 ${s['overflow']}',
            style: strong,
          ),
          gap,
          for (final m in rows(data['members']))
            ListTile(
              contentPadding: EdgeInsets.zero,
              leading: Portrait(model.workspace.api, m['servantId']),
              title: Text(m['name'], style: strong),
              subtitle: Text('首场 ${m['firstRun']}   ·   溢出 ${m['overflow']}'),
              trailing: Text('+${m['effective']}', style: strong),
            ),
        ],
        group('羁绊计算明细', [
          reportView({...data}..remove('data')),
        ]),
        for (final warning in data['warnings'] ?? [])
          Text(warning, style: caption),
        if (fill)
          Align(
            alignment: Alignment.centerRight,
            child: footer(ctx, '应用到编队', () => Navigator.pop(ctx, true)),
          ),
      ],
    ),
  );
  if (accept == true && context.mounted) {
    apply((d) {
      d
        ..clear()
        ..addAll(data['data']);
      model.limit = options['costLimit'];
    });
  }
}

Widget _farmGrandReplay(Catalog catalog, Json result) {
  final Json? grand = result['grand'];
  if (grand == null || grand['verified'] != true) {
    return Text('仅按职阶试算，未验证伤害。请在「数据导入」中导入含本人冠位登记的完整登录快照。', style: caption);
  }
  final effect = switch (grand['bondMode']) {
    'np50' => '初始 NP 50%',
    'bond' => '原始效果',
    _ => '未启用',
  };
  String equip(Json? ce) => ce == null
      ? '未装备'
      : '${catalog.equip(ce['id'])} · Lv.${ce['lv']} · ${ce['limitBreak'] == true ? '满破' : '未满破'}';
  String describeAction(Json action) {
    final target = action['target'] == null ? '' : ' 给 ${action['target']} 号位';
    return switch (action['kind']) {
      'swap' => '换人 ${action['out']} ↔ ${action['in']}',
      'np' => '${action['actor']} 号位宝具',
      'master' => '御主技能 ${action['skill']}$target',
      'skill' => '${action['actor']} 号位技能 ${action['skill']}$target',
      _ => '请核对动作',
    };
  }

  return Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      gap,
      Text(
        '本人冠位 · ${grand['slot']} 号位　${catalog.member(grand)}',
        style: strong,
      ),
      Text(
        '羁绊礼装效果 · $effect${grand['switchRequired'] == true ? '（请在游戏内核对）' : ''}',
        style: caption,
      ),
      Text(
        '职阶刻痕 ${grand['baseSquares']} 格　冠位刻痕 ${grand['grandSquares']} 格',
        style: caption,
      ),
      for (final (index, label) in ['普通礼装', '羁绊礼装', '报酬礼装'].indexed)
        Text('$label　${equip(grand['equip${index + 1}'])}'),
      gap,
      for (final turn in rows(result['turns']))
        Text(
          '第 ${turn['turn']} 回合（按初始站位）　${rows(turn['actions']).map(describeAction).join(' → ')}',
          style: strong,
        ),
      for (final wave in rows(result['replay']))
        Text(
          '第 ${wave['wave']} 波 · 伤害 / 敌方 HP　${rows(wave['damage']).map((hit) => "${hit['damage']} / ${hit['hp']}").join('　')}',
        ),
      for (final warning in result['warnings'] ?? [])
        Text(warning, style: caption),
    ],
  );
}

Future<Json?> farmTeam(
  BuildContext context,
  WorkshopModel model, {
  Json? step,
}) async {
  while (context.mounted) {
    var retry = false;
    final request = await _farmAttempt(
      context,
      model,
      step,
      () => retry = true,
    );
    if (!retry) return request;
  }
  return null;
}

// Each attempt starts with fresh permission, quest recognition and enemy data.
Future<Json?> _farmAttempt(
  BuildContext context,
  WorkshopModel model,
  Json? step,
  VoidCallback retry,
) async {
  final grandClasses = {
    '': '按关卡自动识别',
    ...standardClassNames,
    'ex1': 'EXⅠ（尺、仇、月、盾）',
    'ex2': 'EXⅡ（他、降、伪、兽）',
    'extra': 'EX 合并（EXⅠ与 EXⅡ）',
  };
  var grandBondMode = 'preset';
  final cfg = <String, dynamic>{
    'costLimit': model.limit,
    'count': step?['runs'] ?? 1,
    'maxTrials': 24,
    'offline': true,
  };
  Json? prepared;
  int phase = step?['phase'] ?? 1, quest = step?['questId'] ?? 0;
  final scan = step == null && canReadQuest(model.workspace);
  Json? selectedStage;
  int stageRevision = 0;
  Json? detected = step?['status'] == 'matched' ? step : null;
  bool manual = !scan && detected == null;
  final w = model.workspace;
  final scope = w.draftScope;
  final draftKey = step == null ? 'farm-edit' : 'farm-edit:$quest:$phase';
  // Only reuse manually entered constraints. In particular, a captured
  // target, permission to go online and confirmed enemy data must be fresh.
  Json inputs() => {
    'manual': manual,
    if (manual) ...{'quest': quest, 'phase': phase},
    'options': {
      for (final key in [
        'costLimit',
        'count',
        'maxTrials',
        'attacker',
        'exclude',
        'mysticCodeId',
        'grandClass',
      ])
        if (cfg.containsKey(key)) key: cfg[key],
    },
  };
  final initial = jsonEncode(inputs());
  final draft = w.transientForms[draftKey];
  if (draft != null) {
    cfg.addAll(copyJson(draft['options']));
    if (step != null && step['runs'] != draft['sourceRuns']) {
      cfg['count'] = step['runs'] ?? 1;
    }
    if (detected == null && draft['manual'] == true) {
      manual = true;
      quest = draft['quest'];
      phase = draft['phase'];
    }
  }
  Json? info;
  (int, int, bool, String?) questKey() =>
      (quest, phase, cfg['offline'], cfg['grandClass']);

  void invalidate() {
    info = null;
    grandBondMode = 'preset';
    cfg.remove('jpEnemyHash');
  }

  void useDetected(Json? result) {
    selectedStage = null;
    detected = result;
    quest = result?['questId'] ?? 0;
    phase = result?['phase'] ?? 1;
    cfg.remove('grandClass');
    invalidate();
  }

  final ok = await sheet<bool>(
    context,
    '自动配队 · 国服',
    (ctx, update) => Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          '从个人 BOX 搜索队伍并用 Laplace 回放。冠位本可先点「关卡资料」选择羁绊礼装效果。试算不会出击。',
          style: caption,
        ),
        if (draft != null)
          Text(
            '已恢复暂存。请重新核对关卡资料，点「取消」可放弃暂存。',
            style: caption.copyWith(color: sea),
          ),
        if (model.native)
          TextButton.icon(
            onPressed: () => showComponents(ctx, model),
            icon: const Icon(Icons.download_for_offline_outlined, size: 18),
            label: const Text('Chaldea 与 Laplace'),
          ),
        gap,
        if (step == null && model.native && w.device['layer'] == 'cn') ...[
          action('手动选关', () async {
            final row = await chooseFarmStage(ctx, w, daily: false);
            if (!ctx.mounted || row == null || w.draftScope != scope) return;
            update(() {
              manual = true;
              useDetected(null);
              selectedStage = row;
              quest = row['questId'];
              phase = row['phase'];
              stageRevision++;
            });
          }, icon: Icons.search),
          if (selectedStage != null) ...[
            Text(selectedStage!['name'], style: strong),
            Text(stageLine(selectedStage!), style: caption),
          ],
          gap,
        ],
        if (scan) ...[
          if (!manual)
            CurrentQuest(
              model.workspace,
              canRefresh: !cfg['offline'],
              onMatch: (row) => update(() => useDetected(row)),
            ),
          TextButton.icon(
            icon: Icon(
              manual ? Icons.center_focus_strong_rounded : Icons.edit_outlined,
              size: 17,
            ),
            label: Text(manual ? '识别当前关卡' : '手动输入关卡'),
            onPressed: () => update(() {
              manual = !manual;
              useDetected(null);
            }),
          ),
        ] else if (detected != null) ...[
          Text(detected!['name'], style: strong),
          Text(questSummary(detected!), style: caption),
          gap,
        ],
        Wrap(
          spacing: 10,
          runSpacing: 14,
          children: [
            if (manual)
              digits(
                '关卡 ID',
                quest == 0 ? null : quest,
                (n) => update(() {
                  quest = n ?? 0;
                  selectedStage = null;
                  invalidate();
                }),
                key: ValueKey(('farm-stage', stageRevision)),
                width: 172,
                length: 10,
              ),
            if (manual)
              digits(
                '小节',
                phase,
                (n) => update(() {
                  phase = n ?? 0;
                  selectedStage = null;
                  invalidate();
                }),
                key: ValueKey(('farm-phase', stageRevision)),
              ),
            digits(
              'COST 上限',
              cfg['costLimit'],
              (n) => cfg['costLimit'] = n ?? 0,
              key: const ValueKey('farm-cost'),
            ),
            digits(
              '场次',
              cfg['count'],
              (n) => cfg['count'] = n ?? 0,
              key: const ValueKey('farm-count'),
            ),
            digits(
              '试算上限',
              cfg['maxTrials'],
              (n) => cfg['maxTrials'] = n ?? 0,
              key: const ValueKey('farm-trials'),
            ),
          ],
        ),
        gap,
        if (detected == null && manual)
          chooseField<String>(
            '冠位职阶',
            cfg['grandClass'] ?? '',
            grandClasses,
            (key) => update(() {
              optional(cfg, 'grandClass', key.isEmpty ? null : key);
              invalidate();
            }),
          ),
        if (info?['grandClass'] != null)
          Text(
            '关卡限定职阶 · ${grandClasses[info!['grandClass']] ?? info!['grandClass']}',
            style: strong,
          ),
        if (info?['grandClass'] != null) ...[
          gap,
          chooseField<String>('冠位羁绊礼装效果', grandBondMode, const {
            'preset': '按本人预设',
            'auto': '比较两种效果',
            'bond': '原始效果',
            'np50': '初始 NP 50%',
          }, (key) => update(() => grandBondMode = key)),
          if (grandBondMode == 'preset')
            Text('预设中没有效果记录时，请指定效果或选择「比较两种效果」。', style: caption),
          if (info?['ap'] != null)
            Text(
              '每场 ${info!['ap']} AP · 强制消耗 ${info!['stormPods'] ?? 0} 个风暴罐',
              style: caption,
            ),
          Text(
            info?['executionBlocker'] ?? '自动出击需本人三槽礼装与登记预设一致。通过回放后可设置满绊轮换。',
            style: caption,
          ),
        ] else if (cfg['grandClass'] != null)
          Text('限制全队职阶，包括助战和后排。手动指定职阶时不支持周常与轮换。', style: caption),
        toggle(
          '仅用本地资料',
          cfg['offline'],
          (v) => update(() {
            cfg['offline'] = v;
            invalidate();
          }),
        ),
        flow([
          action(
            model.catalog!.byId[cfg['attacker']]?['name'] ?? '指定主攻手',
            () async {
              final s = await catalogPicker(ctx, model, EntryKind.servant);
              if (ctx.mounted && s != null) {
                update(() => cfg['attacker'] = s['id']);
              }
            },
          ),
          if (cfg['attacker'] != null)
            action('不限', () => update(() => cfg.remove('attacker'))),
          if (model.native && (manual || detected != null))
            action('关卡资料', () async {
              if (quest <= 0 || phase <= 0) {
                toast(ctx, '请填写关卡 ID 和小节');
                return;
              }
              final key = questKey();
              try {
                final response = await boxCall(model, 'quest', {
                  'questId': quest,
                  'phase': phase,
                  'options': cfg,
                });
                if (ctx.mounted && key == questKey()) {
                  update(() => info = response);
                }
              } catch (e) {
                if (ctx.mounted && key == questKey()) {
                  await reportDialog(ctx, '查询失败', message(e));
                }
              }
            }),
          if (cfg['grandClass'] == null &&
              info?['grandClass'] == null &&
              (manual ||
                  detected != null &&
                      !const {'event', 'grand'}.contains(detected!['kind'])))
            action('周常与轮换', () async {
              prepared = await automation(ctx, cfg, quest, phase);
              if (prepared != null && ctx.mounted) Navigator.pop(ctx, false);
            }),
          action(
            model.catalog!.byMaster[cfg['mysticCodeId']]?['name'] ?? '指定御主礼装',
            () async {
              final code = await catalogPicker(ctx, model, EntryKind.master);
              if (ctx.mounted && code != null) {
                update(() => cfg['mysticCodeId'] = code['id']);
              }
            },
          ),
          if (cfg['mysticCodeId'] != null)
            action('清除御主礼装', () => update(() => cfg.remove('mysticCodeId'))),
          action('排除从者', () async {
            final s = await catalogPicker(ctx, model, EntryKind.servant);
            if (s != null && ctx.mounted) {
              update(() {
                final list = cfg['exclude'] ??= <int>[];
                if (!list.contains(s['id'])) list.add(s['id']);
              });
            }
          }),
          for (final id in cfg['exclude'] ?? [])
            InputChip(
              label: Text(model.catalog!.byId[id]?['name'] ?? '#$id'),
              onDeleted: () => update(() => cfg['exclude'].remove(id)),
            ),
        ]),
        if (info != null) group('查看敌方数据', [reportView(info)], open: true),
        if (info?['enemySource'] == 'JP')
          toggle(
            '确认使用日服敌方数据',
            cfg['jpEnemyHash'] != null,
            (v) => update(
              () => optional(cfg, 'jpEnemyHash', v ? info!['enemyHash'] : null),
            ),
          ),
        if (!cfg['offline']) Text('缺少资料时会联网查询 Atlas 公开数据。', style: caption),
        Align(
          alignment: Alignment.centerRight,
          child: footer(
            ctx,
            '搜索队伍',
            quest > 0 && phase > 0 ? () => Navigator.pop(ctx, true) : null,
            onCancel: () => Navigator.pop(ctx, false),
          ),
        ),
      ],
    ),
  );
  if (scope != w.draftScope) return null;
  w.transientForms.remove(draftKey);
  if (ok != false && jsonEncode(inputs()) != initial) {
    w.transientForms[draftKey] = copyJson({
      ...inputs(),
      'sourceRuns': step?['runs'],
    });
  }
  if (prepared != null) return prepared;
  if (ok != true || !context.mounted) return null;
  Json result;
  try {
    result = await w.call('farm_search', {
      'questId': quest,
      'phase': phase,
      'options': {
        ...cfg,
        if (info?['grandClass'] != null) 'grandBondMode': grandBondMode,
      },
    });
  } catch (e) {
    result = {'status': 'failed', 'message': message(e)};
  }
  final request = {'searchId': result['searchId']};
  if (!context.mounted || scope != w.draftScope) {
    if (result['status'] == 'running') await w.call('farm_cancel', request);
    return null;
  }
  var closed = false;
  bool isGrand(Json status) =>
      info?['grandClass'] != null ||
      status['result']?['grand'] != null ||
      status['result']?['previewOnly'] == true;
  bool canSave(Json status) {
    final Json? team = status['result'];
    return status['status'] == 'ready' &&
        team != null &&
        team['previewOnly'] != true &&
        team['executionBlocker'] == null &&
        info?['executionBlocker'] == null &&
        (!isGrand(status) ||
            team['grand']?['verified'] == true &&
                team['grand']?['switchRequired'] == false);
  }

  String guidance(Json status) {
    if (!canSave(status)) {
      return status['result']['executionBlocker'] ??
          info?['executionBlocker'] ??
          '当前方案只能试算，不能另存作业、自动出击或轮换。';
    }
    if (!isGrand(status)) return '模拟通过后仍需核对实际助战和关卡。';
    final pods = status['result']['stormPods'] == 1
        ? '每场必耗 1 个风暴罐，请在任务中心确认本批上限。'
        : '';
    return '固定队伍请另存后点「检查方案」和「用于周回」，从目标助战页开始。满绊即停。$pods';
  }

  String progress(Json status) {
    final Json? team = status['result'];
    final trials = '试算 ${status['trials'] ?? 0} 次';
    if (isGrand(status) && team?['grand']?['verified'] != true) {
      final count = team?['stats']?['candidates'];
      return count == null ? trials : '$trials   ·   候选 $count 组';
    }
    return '$trials   ·   通过 ${team?['stats']?['passed'] ?? status['passed'] ?? 0} 组';
  }

  final dialog = ValueNotifier<Json>(result);
  final answer = showDialog<String>(
    barrierDismissible: false,
    context: context,
    builder: (ctx) => ValueListenableBuilder(
      valueListenable: dialog,
      builder: (_, value, _) => AlertDialog(
        scrollable: true,
        title: Text(value['status'] == 'ready' ? '试算结果' : '搜索队伍'),
        content: SizedBox(
          width: 432,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(progress(value)),
              gap,
              if (value['status'] == 'running')
                const LinearProgressIndicator()
              else if (value['status'] == 'ready') ...[
                lineup(model, value['result']['data']),
                if (isGrand(value))
                  _farmGrandReplay(model.catalog!, value['result']),
                group('试算与关卡详情', [
                  reportView({...value['result'] as Json}..remove('data')),
                ]),
                Text(
                  '预计有效羁绊  ${value['result']['summary']?['effective'] ?? '—'}',
                  style: strong,
                ),
                Text(guidance(value), style: caption),
              ] else ...[
                Text(value['message'] ?? '未找到可用队伍'),
                if (value['status'] == 'failed')
                  Text('可修改条件后重新搜索。联网许可和敌方资料需重新确认。', style: caption),
              ],
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: Text(value['status'] == 'running' ? '取消搜索' : '关闭'),
          ),
          if (value['status'] == 'failed')
            FilledButton(
              onPressed: () => Navigator.pop(ctx, 'retry'),
              child: const Text('修改条件重试'),
            ),
          if (canSave(value) && isGrand(value))
            OutlinedButton(
              onPressed: () => Navigator.pop(ctx, 'rotate'),
              child: const Text('冠位满绊轮换'),
            ),
          if (canSave(value))
            FilledButton(
              onPressed: () => Navigator.pop(ctx, 'save'),
              child: const Text('另存并打开'),
            ),
        ],
      ),
    ),
  ).whenComplete(() => closed = true);
  try {
    while (result['status'] == 'running' && !closed) {
      await Future.any([
        Future<void>.delayed(const Duration(milliseconds: 900)),
        answer,
      ]);
      if (!closed) {
        try {
          result = await w.call('farm_status', request);
        } catch (e) {
          dialog.value = {'status': 'failed', 'message': message(e)};
          break;
        }
        dialog.value = result;
      }
    }
    final choice = await answer;
    if (!context.mounted || scope != w.draftScope) return null;
    if (choice == 'retry') {
      retry();
      return null;
    }
    if (result['status'] == 'ready') w.transientForms.remove(draftKey);
    if (choice == 'rotate' &&
        canSave(result) &&
        isGrand(result) &&
        context.mounted) {
      return await automation(
        context,
        cfg,
        quest,
        phase,
        grand: result['result'],
      );
    }
    if (choice == 'save' && canSave(result)) {
      final saved = await w.call('farm_prepare', request);
      await w.loadProjects();
      return saved['request'];
    }
    return null;
  } finally {
    dialog.dispose();
    if (result['status'] == 'running') await w.call('farm_cancel', request);
  }
}
