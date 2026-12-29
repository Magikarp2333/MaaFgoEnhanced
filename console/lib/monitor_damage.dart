part of 'monitor.dart';

const _classes = {
  'saber': '剑阶',
  'archer': '弓阶',
  'lancer': '枪阶',
  'rider': '骑阶',
  'caster': '术阶',
  'assassin': '杀阶',
  'berserker': '狂阶',
  'ruler': '裁定者',
  'avenger': '复仇者',
  'moonCancer': '月之癌',
  'alterEgo': '他人格',
  'foreigner': '降临者',
  'pretender': '身披角色者',
  'shielder': '盾阶',
  'beast': '兽阶',
};
const _attributes = {
  'sky': '天',
  'earth': '地',
  'human': '人',
  'star': '星',
  'beast': '兽',
};
const _outcomes = {'guaranteed': '必达', 'possible': '有机会', 'insufficient': '不足'};

/// Manual target choices are supplied by the installed damage formula, including
/// event-specific classes. Keep common classes near the top of the menu.
Map<String, String> _choices(
  Json manual,
  String key,
  Map<String, String> names,
) {
  final values = (manual[key]?['enum'] as List? ?? names.keys.toList())
      .cast<String>();
  return {
    for (final entry in names.entries)
      if (values.contains(entry.key)) entry.key: entry.value,
    for (final v in values)
      if (!names.containsKey(v)) v: v,
  };
}

List<Object> _traits(String? input) => [
  for (final v in (input ?? '').trim().split(RegExp(r'[,，、\s]+')))
    if (v.isNotEmpty) int.tryParse(v) ?? v,
];

Future<void> damageCalculator(
  BuildContext context,
  Workspace w,
  WorkshopModel book,
) async {
  Json? attacker, phase, result;
  final stats = <String, dynamic>{'npLevel': 1, 'equipAtk': 0};
  final mods = <String, dynamic>{
    'attack': '0',
    'card': '0',
    'npDamage': '0',
    'flatDamage': '0',
  };
  final power = <Json>[];
  Json? special;
  final selected = <int>{};
  bool fromQuest = false;
  int? wave;
  final Json schema;
  try {
    schema = (await w.toolSchemas())['estimate_damage']?['inputSchema'] ?? {};
  } catch (e) {
    if (context.mounted) toast(context, message(e));
    return;
  }
  if (!context.mounted) return;
  Json manual = {};
  for (final variant in rows(schema['properties']?['targets']?['anyOf'])) {
    if (variant['type'] == 'array') manual = variant['items']['properties'];
  }
  final classes = _choices(manual, 'class', _classes),
      attributes = _choices(manual, 'attribute', _attributes);
  Json target() => {
    'class': classes.keys.first,
    'attribute': attributes.keys.first,
    'hp': null,
  };
  final enemies = <Json>[target()];

  num number(String? raw, String label, {bool integer = false}) {
    final v = integer ? int.tryParse(raw ?? '') : num.tryParse(raw ?? '');
    if (v == null || !v.isFinite) throw FormatException('请填写有效的$label');
    return v;
  }

  Json bonus(Json row) => {
    'percent': number(row['percent'], '特攻数值'),
    'traits': _traits(row['traits']),
  };

  await panel<void>(context, '宝具伤害预估', (ctx, update, run) {
    void edit(VoidCallback change) => update(() {
      change();
      result = null;
    });
    void set(Json d, String k, dynamic v) => edit(() => d[k] = v);
    Widget mod(String label, String key) => SizedBox(
      width: 126,
      child: line(label, mods[key], (v) => set(mods, key, v)),
    );
    Widget bonusRow(Json row, {bool intrinsic = false}) => KeyedSubtree(
      key: ObjectKey(row),
      child: flow([
        SizedBox(
          width: 135,
          child: line(
            intrinsic ? '总倍率 %' : '加成 %',
            row['percent'],
            (v) => set(row, 'percent', v),
          ),
        ),
        SizedBox(
          width: 200,
          child: line(
            '特性名或 ID，逗号分隔',
            row['traits'],
            (v) => set(row, 'traits', v),
          ),
        ),
        if (!intrinsic)
          IconButton(
            tooltip: '移除特攻',
            onPressed: () => edit(() => power.remove(row)),
            icon: const Icon(Icons.remove_circle_outline),
          ),
      ]),
    );

    Future<void> calculate() async {
      final member = attacker;
      if (member == null) throw const FormatException('请先选择从者');
      if ((stats['level'] ?? 1) <= 0 ||
          (stats['level'] ?? 1) > 120 ||
          stats['equipAtk'] == null) {
        throw const FormatException('请核对等级与礼装 ATK');
      }
      if (fromQuest && (phase == null || wave == null)) {
        throw const FormatException('请先选择关卡和波次');
      }
      if (!fromQuest && enemies.any((e) => (e['hp'] ?? 0) <= 0)) {
        throw const FormatException('请填写每个敌人的 HP');
      }
      final args = <String, dynamic>{
        'servantId': member['id'],
        'npLevel': stats['npLevel'],
        'level': stats['level'],
        'equipAtk': stats['equipAtk'],
        'buffs': {
          for (final e in mods.entries)
            e.key: number(e.value, '加成', integer: e.key == 'flatDamage'),
          'power': power.map(bonus).toList(),
          'npSpecial': special == null ? null : bonus(special!),
        },
        'targets': fromQuest
            ? {
                for (final key in ['region', 'questId', 'phase'])
                  key: phase![key],
                'wave': wave,
                'enemies': selected.toList(),
              }
            : [
                for (final e in enemies) {...e, 'traits': _traits(e['traits'])},
              ],
      };
      result = null;
      result = await w.call('estimate_damage', args);
    }

    Future<void> selectQuest() async {
      final value = await _questPicker(ctx, w);
      if (value == null || !ctx.mounted) return;
      edit(() {
        phase = value;
        wave = rows(value['waves']).firstOrNull?['wave'];
        selected.clear();
      });
    }

    return stack([
      Text('按默认宝具和实际礼装 ATK 试算，不计芙芙。请把已生效的被动、技能和宝具前置效果计入加成。', style: caption),
      flow([
        action(attacker?['name'] ?? '选择从者', () async {
          await run(book.loadCatalog);
          if (!ctx.mounted || book.catalog == null) return;
          final row = await catalogPicker(ctx, book, EntryKind.servant);
          if (row != null && ctx.mounted) edit(() => attacker = row);
        }, icon: Icons.person_search_outlined),
        if (attacker != null) ...[
          Portrait(w.api, attacker!['id']),
          action('宝具详情', () async {
            Json? np;
            await run(() async {
              np = await w.call('get_servant', {
                'id': attacker!['id'],
                'part': 'np',
              });
            });
            if (ctx.mounted && np != null) await reportDialog(ctx, '宝具详情', np);
          }),
          if (attacker?['training'] is Json &&
              (attacker!['training'] as Json).isNotEmpty)
            action(
              '使用 BOX 练度',
              () => edit(() {
                final training = attacker!['training'];
                stats['level'] = training['level'] ?? training['lv'];
                stats['npLevel'] = training['tdLv'] ?? 1;
                stats['fromBox'] = (stats['fromBox'] ?? 0) + 1;
              }),
            ),
        ],
      ]),
      flow([
        digits(
          '等级，留空自然满级',
          stats['level'],
          (v) => set(stats, 'level', v),
          width: 180,
          key: ValueKey(stats['fromBox']),
        ),
        SizedBox(
          width: 120,
          child: chooseField<int>('宝具等级', stats['npLevel'], {
            for (int i = 1; i <= 5; i++) i: '宝 $i',
          }, (v) => set(stats, 'npLevel', v)),
        ),
        digits(
          '礼装 ATK',
          stats['equipAtk'],
          (v) => set(stats, 'equipAtk', v),
          length: 5,
        ),
      ]),
      group('伤害加成与特攻', [
        flow([
          mod('净攻防 %', 'attack'),
          mod('色卡 %', 'card'),
          mod('宝具威力 %', 'npDamage'),
          mod('固定伤害', 'flatDamage'),
        ]),
        Text('特性留空表示无条件。每条命中任一特性就生效一次，多条叠加。', style: caption),
        for (final p in power) bonusRow(p),
        action(
          '添加特攻',
          () => edit(() => power.add({'percent': '0', 'traits': ''})),
          icon: Icons.add,
        ),
        toggle(
          '自定义宝具特攻倍率',
          special != null,
          (v) => edit(
            () => special = v
                ? <String, dynamic>{'percent': '150', 'traits': ''}
                : null,
          ),
        ),
        if (special != null) bonusRow(special!, intrinsic: true),
        Text('总倍率 150% 表示 1.5 倍。关闭时按宝具自带的 OC1 特攻计算。', style: caption),
      ]),
      flow([
        for (final b in [false, true])
          ChoiceChip(
            label: Text(b ? '引用关卡' : '手填敌人'),
            selected: fromQuest == b,
            onSelected: (_) => edit(() => fromQuest = b),
          ),
      ]),
      if (fromQuest) ...[
        action(
          phase == null ? '查询关卡' : '重新选择关卡',
          selectQuest,
          icon: Icons.travel_explore,
        ),
        if (phase != null) ...[
          Text(
            '${phase!['name']}   ·   ${phase!['region']}   ·   第 ${phase!['phase']} 节',
            style: strong,
          ),
          if (phase!['regionNote'] != null)
            Text(phase!['regionNote'], style: caption.copyWith(color: amber)),
          chooseField<int>(
            '选择波次',
            wave ?? 1,
            {
              for (final row in rows(phase!['waves']))
                row['wave']: '第 ${row['wave']} 波',
            },
            (v) => edit(() {
              selected.clear();
              wave = v;
            }),
          ),
          Text('可多选，不选时计算整波。单体宝具会分别估算每个候选目标。', style: caption),
          for (final enemy in rows(
            rows(phase!['waves'])
                .where((row) => row['wave'] == wave)
                .firstOrNull?['enemies'],
          ))
            CheckboxListTile(
              contentPadding: EdgeInsets.zero,
              title: Text('${enemy['enemy']} · ${enemy['name']}'),
              value: selected.contains(enemy['enemy']),
              subtitle: Text(
                'HP ${enemy['hp']}  ·  ${classes[enemy['class']] ?? enemy['class']}  ·  ${attributes[enemy['attribute']] ?? enemy['attribute']}',
              ),
              onChanged: (b) => edit(() {
                if (b == true) {
                  selected.add(enemy['enemy']);
                } else {
                  selected.remove(enemy['enemy']);
                }
              }),
            ),
          group('出战限制与敌方资料', [reportView(phase)]),
        ],
      ] else ...[
        for (final (i, e) in enemies.indexed)
          KeyedSubtree(
            key: ObjectKey(e),
            child: stack([
              flow([
                SizedBox(
                  width: 170,
                  child: chooseField<String>(
                    '敌方 ${i + 1} 职阶',
                    e['class'],
                    classes,
                    (v) => set(e, 'class', v),
                  ),
                ),
                SizedBox(
                  width: 110,
                  child: chooseField<String>(
                    '属性',
                    e['attribute'],
                    attributes,
                    (v) => set(e, 'attribute', v),
                  ),
                ),
                digits(
                  '当前 HP',
                  e['hp'],
                  (v) => set(e, 'hp', v),
                  length: 10,
                  width: 140,
                ),
                if (enemies.length > 1)
                  IconButton(
                    tooltip: '移除敌人',
                    onPressed: () => edit(() => enemies.remove(e)),
                    icon: const Icon(Icons.remove_circle_outline),
                  ),
              ]),
              line('特性名或 ID，逗号分隔，可留空', e['traits'], (v) => set(e, 'traits', v)),
            ]),
          ),
        flow([
          action(
            '添加敌人',
            () => edit(() => enemies.add(target())),
            icon: Icons.add,
          ),
        ]),
      ],
      FilledButton.icon(
        onPressed: () => run(calculate),
        icon: const Icon(Icons.calculate_outlined),
        label: const Text('计算伤害'),
      ),
      if (result != null) _DamageResult(result!),
    ]);
  }, width: 720);
}

Future<Json?> _questPicker(BuildContext context, Workspace w) {
  String query = '';
  int? next;
  List<Json> items = [];
  bool searched = false;
  return panel<Json>(context, '查找关卡', (ctx, update, run) {
    Future<void> search([int page = 1]) async {
      if (query.isEmpty) throw const FormatException('请填写关卡名或编号');
      final response = await w.call('search', {
        'kind': 'quest',
        'query': query,
        'page': page,
      });
      items = [if (page > 1) ...items, ...rows(response['results'])];
      next = response['nextPage'];
      searched = true;
    }

    return stack([
      Text('查询可能联网获取公开关卡资料。国服缺少数据时会标注日服来源。', style: caption),
      line(
        '关卡名或 key',
        query,
        (s) => update(() {
          query = s.trim();
          items = [];
          next = null;
          searched = false;
        }),
      ),
      action('查找', () => run(search), icon: Icons.search),
      if (searched && items.isEmpty) const Blank('没有匹配的关卡'),
      for (final item in items)
        ListTile(
          title: Text(item['name']),
          subtitle: Text(item['detail'] ?? item['key']),
          trailing: const Icon(Icons.chevron_right),
          onTap: () => run(() async {
            final data = await w.call('get_quest', {
              'key': item['key'],
              'part': 'enemies',
            });
            if (data['status'] == 'unavailable' ||
                rows(data['waves']).isEmpty) {
              throw FormatException(data['reason'] ?? '缺少敌方数据，请改用手填');
            }
            if (ctx.mounted) {
              Navigator.pop(ctx, <String, dynamic>{
                ...data,
                'name': item['name'],
              });
            }
          }),
        ),
      if (next != null) action('加载更多', () => run(() => search(next!))),
    ]);
  });
}

class _DamageResult extends StatelessWidget {
  const _DamageResult(this.data);
  final Json data;
  @override
  Widget build(BuildContext context) => stack([
    _section(
      data['npName'] ?? '试算结果',
      note:
          '等级 ${_v(data['level'])}  ·  ATK ${_v(data['atk'])}  ·  宝具倍率 ${_v(data['multiplierPercent'], '%')}',
    ),
    for (final (i, r) in rows(data['results']).indexed)
      Tile(
        border: true,
        tap: () => reportDialog(context, '伤害详情', r),
        child: stack([
          flow([
            Text(r['name'] ?? '目标 ${i + 1}', style: strong),
            Text('HP ${_v(r['hp'])}', style: caption),
            if (r['currentBar'] != null)
              Pill(
                '本血条 · ${_outcomes[r['currentBar']] ?? '未知'}',
                color: r['currentBar'] == 'guaranteed' ? good : amber,
              ),
            if (r['kill'] != null)
              Pill(
                '击杀 · ${_outcomes[r['kill']] ?? '未知'}',
                color: r['kill'] == 'guaranteed' ? good : amber,
              ),
          ]),
          if (r['reason'] != null)
            _errorText(r['reason'])
          else
            _facts({
              '最低': r['min'],
              '平均': (r['average'] as num?)?.toStringAsFixed(1),
              '标准': r['standard'],
              '最高': r['max'],
            }),
        ]),
      ),
  ]);
}
