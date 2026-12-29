import 'dart:convert';

import 'package:material_ui/material_ui.dart';

import '../session.dart';
import '../widgets.dart';
import 'choices.dart';
import 'fields.dart';
import 'model.dart';
import 'panels.dart';
import 'sequence.dart';

const statNames = {'atk': '纯 ATK', 'hp': '纯 HP', 'mixed': '均衡'};

bool matches(Json row, Json filter, bool equip) {
  final data = row['filters'] as Json? ?? {};
  final info = data[filter['state'] ?? 'mlb'] as Json? ?? {};
  final bond = row['bond'] as Json? ?? {};
  final wanted = filter['effects'] as List? ?? [];
  final attributes = <String>[
    for (final key in ['alignment', 'attribute', 'gender'])
      if (filter[key] != null) filter[key],
    ...List<String>.from(filter['traits'] ?? []),
  ];
  Set<String>? validForms;
  if (attributes.isNotEmpty) {
    final projection = row['projections'] as Json? ?? {};
    validForms = {
      for (final e in projection.entries)
        if ((e.key == '基础' || filter['forms'] == true) &&
            attributes.every((e.value as List).contains))
          e.key,
    };
    if (validForms.isEmpty) return false;
  }
  if (wanted.isNotEmpty) {
    final tags = filter['conditional'] == false
        ? rows(info['effects'])
              .where((e) => e['conditional'] != true)
              .expand((e) => e['tags'] as List? ?? [])
              .toList()
        : info['tags'] as List? ?? [];
    if (filter['any'] == true
        ? !wanted.any(tags.contains)
        : !wanted.every(tags.contains)) {
      return false;
    }
  }
  if (filter['type'] != null || filter['card'] != null) {
    if (!rows(row['npFilter']?['variants']).any(
      (v) =>
          (filter['type'] == null || filter['type'] == v['type']) &&
          (filter['card'] == null || filter['card'] == v['card']),
    )) {
      return false;
    }
  }
  final scopes = filter['scopes'] as List? ?? [];
  if (scopes.isNotEmpty) {
    final hits = row['hits'] as Json? ?? {};
    if (filter['any'] == true) {
      if (!scopes.any(
        (k) =>
            hits[k] != null &&
            (hits[k].isEmpty ||
                validForms == null ||
                (hits[k] as List).any(validForms.contains)),
      )) {
        return false;
      }
    } else {
      Set? allowed;
      for (final key in scopes) {
        final forms = hits[key] as List?;
        if (forms == null) return false;
        if (forms.isNotEmpty) {
          allowed = allowed?.intersection(forms.toSet()) ?? forms.toSet();
        }
      }
      if (allowed?.isEmpty == true) return false;
      if (allowed != null &&
          validForms != null &&
          !allowed.any(validForms.contains)) {
        return false;
      }
    }
  }
  for (final e in filter.entries) {
    switch (e.key) {
      case 'sub_attribute':
        if (bond[e.key] != e.value) return false;
      case 'kind':
      case 'source':
      case 'statType':
        if (data[e.key] != e.value) return false;
      case 'initialNp':
      case 'atkMax':
      case 'hpMax':
        if ((info[e.key] ?? data[e.key] ?? 0) < e.value) return false;
      case 'recognition':
        if (row['supportRecognition']?[e.value] != true) return false;
      case 'tag':
        final value = equip ? info : bond;
        if (!e.value
            .toString()
            .trim()
            .toLowerCase()
            .split(RegExp(r'[\s,，]+'))
            .every(value.toString().toLowerCase().contains)) {
          return false;
        }
      case 'minCost':
        if ((row['cost'] ?? -1) < e.value) return false;
      case 'maxNp':
        if ((info['initialNp'] ?? 0) > e.value) return false;
      case 'maxCost':
        if ((row['cost'] ?? 999) > e.value) return false;
      case 'extension':
        if (e.value == true && row['supportExtension'] != true) return false;
    }
  }
  return true;
}

Future<Json?> filters(
  BuildContext context,
  WorkshopModel m,
  bool ce,
  Json original,
) {
  final f = copyJson(original);
  final cat = m.catalog!, index = m.details?['equipFilters'];
  final tags = ce ? 'effects' : 'scopes';
  return sheet<Json>(context, ce ? '礼装筛选' : '从者筛选', (ctx, update) {
    Widget select(String key, String label, Map<String, String> items) =>
        chooseField<String>(label, f[key] ?? '', {
          '': '不限',
          ...items,
        }, (v) => update(() => optional(f, key, v.isEmpty ? null : v)));
    final choices = ce
        ? {
            for (final r in rows(index?['effects']))
              r['id'] as String: r['label'] as String,
          }
        : {for (final e in cat.scopes.entries) e.key: '${e.key} · ${e.value}'};
    return stack([
      if (ce) ...[
        for (final e in const {'kind': '礼装类型', 'source': '来源'}.entries)
          select(e.key, e.value, {
            for (final v in rows(index?['${e.key}s'])) v['id']: v['label'],
          }),
        select('statType', '属性', {
          for (final e in cat.equips)
            if (e['filters']?['statType'] != null)
              e['filters']['statType']:
                  statNames[e['filters']['statType']] ??
                  e['filters']['statType'],
        }),
        select('recognition', '助战识别', {
          'limitBreak': '满破',
          'nonLimitBreak': '未满破',
        }),
        toggle(
          '只看扩展包礼装',
          f['extension'] == true,
          (v) => update(() => f['extension'] = v),
        ),
        chooseField('效果等级', f['state'] ?? 'mlb', const {
          'mlb': '满破',
          'base': '未满破',
        }, (v) => update(() => f['state'] = v)),
      ] else ...[
        select('alignment', '阵营', const {
          'lawful': '秩序',
          'neutral': '中立',
          'chaotic': '混沌',
        }),
        select('attribute', '善恶属性', const {
          'good': '善',
          'balanced': '中庸',
          'evil': '恶',
          'summer': '夏',
          'madness': '狂',
        }),
        select('gender', '性别特性', const {
          'male': '男性',
          'female': '女性',
          'unknown': '不明',
        }),
        select('sub_attribute', '天地人星兽', const {
          'sky': '天',
          'earth': '地',
          'human': '人',
          'star': '星',
          'beast': '兽',
        }),
        flow([
          for (final e in const {
            'has_sprite': '拥有灵衣之人',
            'beast_species': '兽科',
            'living_human': '活在当下的人类',
            'fsn': 'FSN',
            'star_power': '星之力',
          }.entries)
            FilterChip(
              label: Text(e.value),
              selected: f['traits']?.contains(e.key) == true,
              onSelected: (v) => update(() {
                final list = f['traits'] ??= <dynamic>[];
                if (v) {
                  list.add(e.key);
                } else {
                  list.remove(e.key);
                }
              }),
            ),
        ]),
        toggle(
          '包含条件灵基与灵衣',
          f['forms'] == true,
          (v) => update(() => f['forms'] = v),
        ),
        select('type', '宝具类型', {
          for (final s in cat.servants)
            for (final t in s['npFilter']?['types'] ?? []) t: t,
        }),
        select('card', '宝具色卡', {
          'Arts': 'Arts 蓝',
          'Buster': 'Buster 红',
          'Quick': 'Quick 绿',
        }),
      ],
      flow([
        for (final e in {
          'minCost': 'COST 下限',
          'maxCost': 'COST 上限',
          if (ce) ...{
            'initialNp': '最低 NP %',
            'maxNp': '最高 NP %',
            'atkMax': '最低 ATK',
            'hpMax': '最低 HP',
          },
        }.entries)
          digits(
            e.value,
            f[e.key],
            (v) => optional(f, e.key, v),
            length: 5,
            key: ValueKey((e.key, f['preset'])),
          ),
      ]),
      line(
        ce ? '效果关键词' : '特性、灵基或灵衣关键词',
        f['tag'],
        (v) => optional(f, 'tag', v.trim().isEmpty ? null : v.trim()),
      ),
      if (ce) ...[
        flow([
          for (final v in [30, 50, 80, 100])
            action(
              'NP $v%',
              () => update(() {
                f['initialNp'] = v;
                f['maxNp'] = v;
                f['preset'] = (f['preset'] ?? 0) + 1;
              }),
            ),
        ]),
        toggle(
          '包含条件生效的效果',
          f['conditional'] != false,
          (v) => update(() => f['conditional'] = v),
        ),
      ],
      group(ce ? '礼装效果' : '羁绊加成适用范围', [
        toggle('满足任一项', f['any'] == true, (v) => update(() => f['any'] = v)),
        flow([
          for (final e in choices.entries)
            FilterChip(
              label: Text(e.value),
              selected: f[tags]?.contains(e.key) == true,
              onSelected: (v) => update(() {
                final list = f[tags] ??= <dynamic>[];
                if (v) {
                  list.add(e.key);
                } else {
                  list.remove(e.key);
                }
              }),
            ),
        ]),
      ]),
      footer(
        ctx,
        '应用筛选',
        () => Navigator.pop(ctx, f),
        extra: TextButton(
          onPressed: () => Navigator.pop(ctx, <String, dynamic>{}),
          child: const Text('重置'),
        ),
      ),
    ]);
  }, width: 610);
}

Future<void> catalogInfo(
  BuildContext context,
  WorkshopModel model,
  Json item,
  bool ce,
) async {
  await panel<void>(context, item['name'] ?? 'ID ${item['id']}', (
    ctx,
    update,
    run,
  ) {
    final full = ce ? model.catalog?.byCe[item['id']] : null;
    final f = full?['filters'] ?? item['filters'];
    final summary = f?['summaryOnly'] == true;
    return stack([
      if (item['id'] != null)
        Text(
          'ID ${item['id']}  ·  图鉴 ${item['collectionNo'] ?? '—'}',
          style: caption,
        ),
      if (ce && (f == null || summary) && model.details == null && model.native)
        action('加载礼装效果', () => run(model.loadDetails)),
      if (ce && f != null) ...[
        Text(
          '${f['kindLabel']}   ·   ${f['sourceLabel']}   ·   ATK ${f['atkMax']}   HP ${f['hpMax']}',
          style: strong,
        ),
        if (summary) ...[
          Text(
            '效果  ·  ${(item['effectLabels'] as Map?)?.values.join('、') ?? '暂无记录'}',
          ),
          if (f['mlb']?['initialNp'] != null)
            Text('满破初始 NP  ${f['mlb']['initialNp']}%'),
        ] else
          for (final key in ['base', 'mlb']) ...[
            Text(key == 'base' ? '未满破' : '满破', style: heading),
            for (final v in rows(f[key]?['effects']))
              Text(
                '${v['description']}  ·  ${v['target']}${v['conditional'] == true ? '  条件生效' : ''}',
              ),
            reportView(f[key]?['details']),
          ],
        if (full?['supportRecognition'] != null)
          reportView(full!['supportRecognition']),
      ] else if (ce)
        const Text('本地图鉴暂无这件礼装的效果资料。')
      else ...[
        Text(
          '${classOf(item)}   ·   ★${item['rarity']}   ·   COST ${item['cost']}',
        ),
        for (final s in rows(item['skills']))
          group(s['name'], [
            Text(s['detail'] ?? ''),
            Text('冷却  ${s['coolDown'] ?? ''}'),
          ]),
        if (item['npFilter'] != null)
          group('宝具与变体', [reportView(item['npFilter'])]),
        group('羁绊加成与形态', [reportView(item['hits'])], open: true),
        group('从者特性', [reportView(item['bond'])]),
      ],
    ]);
  }, width: 590);
}

Future<void> bondLookup(BuildContext context, WorkshopModel m) async {
  final cat = m.catalog!;
  final filter = <String, dynamic>{'scopes': <String>[]};
  final scopes = filter['scopes'] as List;
  String q = '', job = '';
  bool owned = false;
  await sheet<void>(context, '羁绊户口速查表', (ctx, update) {
    final base = cat.servants.where(
      (s) =>
          (job == '' || classOf(s) == job) &&
          (!owned || s['owned'] == true) &&
          '${s['name']} ${s['id']} ${s['searchAliases']} ${s['collectionNo']}'
              .toLowerCase()
              .contains(q),
    );
    final list = base.where((s) => matches(s, filter, false)).toList();
    return stack([
      flow([
        for (final e in cat.scopes.entries)
          FilterChip(
            label: Text(
              '${e.key}  ${base.where((s) => s['hits']?[e.key] != null).length}',
            ),
            tooltip: e.value,
            selected: scopes.contains(e.key),
            onSelected: (b) => update(() {
              if (b) {
                scopes.add(e.key);
              } else {
                scopes.remove(e.key);
              }
            }),
          ),
      ]),
      flow([
        FilterChip(
          label: const Text('满足任一'),
          selected: filter['any'] == true,
          onSelected: (b) => update(() => filter['any'] = b),
        ),
        FilterChip(
          label: const Text('仅持有'),
          selected: owned,
          onSelected: (b) => update(() => owned = b),
        ),
        Text('${list.length} 骑', style: strong),
      ]),
      line('名称、别名或编号', q, (v) => update(() => q = v.trim().toLowerCase())),
      chooseField('职阶', job, {
        '': '全部',
        for (final s in cat.servants)
          if (classOf(s) != '') classOf(s): classOf(s),
      }, (v) => update(() => job = v)),
      SizedBox(
        height: 295,
        child: ListView.builder(
          itemCount: list.length,
          itemBuilder: (_, i) {
            final s = list[i], hits = s['hits'] as Json? ?? {};
            return ListTile(
              leading: Portrait(m.workspace.api, s['id']),
              title: Text(s['name']),
              subtitle: Text(
                [
                  for (final e in hits.entries)
                    '${e.key}${e.value.isEmpty ? '' : ' (${e.value.join('/')})'}',
                ].join(' · '),
                style: caption,
              ),
              onTap: () => catalogInfo(ctx, m, s, false),
            );
          },
        ),
      ),
    ]);
  }, width: 800);
}

Future<void> previewCards(
  BuildContext context,
  WorkshopModel m,
  List<Actor?> actors,
  List<Json> cards,
  Choices choices,
  int at,
) async {
  var region = m.preferences['cardRegion'] ?? 'JP';
  final cache = <String, Future<Json>>{};
  await sheet<void>(
    context,
    '指令卡与宝具预览',
    (ctx, update) => stack([
      chooseField('资源语言', region, const {
        'JP': '日服',
        'CN': '国服',
      }, (v) => update(() => m.preferences['cardRegion'] = region = v)),
      Text('首次载入卡面可能联网获取公开素材。', style: caption),
      flow([
        for (final c in cards)
          Builder(
            builder: (_) {
              final i = c['svt'], color = cardColor(c);
              if (i is! int ||
                  i < 0 ||
                  i >= 3 ||
                  actors[i]?.id == null ||
                  color < 0) {
                return Text(cardLabels[color] ?? '自动');
              }
              final actor = actors[i]!, s = actor.member;
              final turn = turns(choices.scope).indexWhere((t) => t.end == at);
              int? td = s['tdId'] ?? m.catalog!.byId[actor.id]?['tdId'];
              for (final e in choices.events.where(
                (e) => e.index < at && e.group['field'] == 'tdTypeChanges',
              )) {
                final from = turns(choices.scope)
                    .indexWhere((t) => t.end >= e.index);
                if (turn - from >= (e.group['durationTurns'] ?? 1)) continue;
                if (!(e.group['servantIds'] as List).contains('${actor.id}')) {
                  continue;
                }
                td =
                    rows(e.group['options'])
                        .where((o) => o['value'] == e.value)
                        .firstOrNull?['npId'] ??
                    td;
              }
              final args = {
                'type': color == 0 ? 'np' : 'face',
                'query': {
                  'region': region,
                  'svtId': actor.id,
                  if (color == 0)
                    'tdId': td
                  else
                    'color': const {1: 'arts', 2: 'buster', 3: 'quick'}[color],
                  for (final k in ['limitCount', 'transformVal'])
                    if (s[k] != null) k: s[k],
                },
              };
              return SizedBox(
                width: 185,
                child: FutureBuilder<Json>(
                  future: cache.putIfAbsent(
                    jsonEncode(args),
                    () => m.tool('card', args),
                  ),
                  builder: (_, snap) => snap.hasData
                      ? Image.memory(base64Decode(snap.data!['bytes']))
                      : snap.hasError
                      ? Text(
                          '${m.catalog!.member(s)} · ${cardLabels[color]} 卡面不可用',
                        )
                      : const LinearProgressIndicator(),
                ),
              );
            },
          ),
      ]),
      if (cards.isEmpty) const Text('本回合自动补牌，尚未指定卡片。'),
    ]),
  );
}

Widget variants(Json member, Json s, StateSetter update, VoidCallback refresh) {
  final forms = rows(s['forms']);
  return group('形态、技能版本与宝具', [
    if (forms.isNotEmpty)
      chooseField<String>(
        '从者形态',
        forms.where((f) => f['tdId'] == member['tdId']).firstOrNull?['key'] ??
            s['defaultFormKey'] ??
            '',
        {for (final f in forms) f['key']: '${f['label']}   COST ${f['cost']}'},
        (v) => update(() {
          final f = copyJson(forms.firstWhere((e) => e['key'] == v));
          for (final k in ['limitCount', 'tdId', 'skillIds']) {
            member[k] = f[k];
          }
          refresh();
        }),
      )
    else
      digits(
        '灵基阶段',
        member['limitCount'],
        (v) => optional(member, 'limitCount', v),
      ),
    for (int i = 0; i < 3; i++)
      chooseField<int>(
        '技能 ${i + 1}',
        (member['skillIds'] as List?)?.elementAtOrNull(i) ?? 0,
        {
          0: '默认版本',
          for (final v in rows(s['skillVariants']))
            if (v['num'] == i + 1) v['id']: '${v['name']} · #${v['id']}',
        },
        (v) => update(() {
          final list = member['skillIds'] ??= <dynamic>[];
          while (list.length < 3) {
            list.add(0);
          }
          list[i] = v;
          if (list.every((n) => n == 0)) member.remove('skillIds');
        }),
      ),
    chooseField<int>('宝具版本', member['tdId'] ?? 0, {
      0: '默认版本',
      for (final v in rows(s['npVariants']))
        v['id']: '${v['name']} · #${v['id']}',
    }, (v) => update(() => optional(member, 'tdId', v == 0 ? null : v))),
  ]);
}
