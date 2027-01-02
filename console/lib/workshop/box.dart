import 'dart:convert';
import 'dart:io';

import 'package:path/path.dart' as p;

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../session.dart';
import '../tasks.dart' show FarmSuggestion, farmBondHint;
import '../collection.dart';
import '../widgets.dart';
import 'box_skills.dart';
import 'desktop.dart';
import 'fields.dart';
import 'growth.dart';
import 'model.dart';
import 'panels.dart';

Future<Json> boxCall(WorkshopModel m, String route, [Json body = const {}]) =>
    m.tool('box', {'route': route, 'body': body});

Future<Json?> correct(
  BuildContext context,
  WorkshopModel m,
  Json box,
  String kind,
  Json row,
) {
  final fields = box['fields'][kind] as List, values = row['values'] as Json;
  final edits = <String, dynamic>{};
  final reset = <String>{};
  final invalid = <String>{};
  return panel<Json>(
    context,
    '修正练度 · ${row['name']}',
    (ctx, update, run) => stack([
      Text('只覆盖本地记录。清除手动值后会恢复原识别结果。', style: caption),
      if (fields.contains('skillLvs') || fields.contains('appendLvs'))
        Text('技能等级 0–10，0 表示未解锁。可在任一格粘贴整组，用斜杠、逗号或空格分隔。', style: caption),
      for (final key in fields)
        if (key == 'skillLvs' || key == 'appendLvs')
          BoxSkills(
            m.catalog,
            row,
            key,
            (change) => update(() {
              if (change.valid) {
                invalid.remove(key);
              } else {
                invalid.add(key);
              }
              if (change.restore) {
                reset.add(key);
              } else {
                reset.remove(key);
              }
              optional(edits, key, change.levels);
            }),
            key: ValueKey(key),
          )
        else
          Row(
            children: [
              Expanded(
                child: reset.contains(key)
                    ? Text('${labels[key]} · 将恢复自动识别')
                    : key == 'limitBreak'
                    ? chooseField(
                        '满破',
                        edits[key] ?? values[key] ?? 'unknown',
                        const {'unknown': '未知', true: '已满破', false: '未满破'},
                        (v) => update(() {
                          if (v == 'unknown') {
                            edits.remove(key);
                          } else {
                            edits[key] = v;
                          }
                        }),
                      )
                    : digits(
                        labels[key] ?? key,
                        values[key],
                        (n) => edits[key] = n,
                        key: ValueKey(key),
                      ),
              ),
              if ((row['manual'] as List).contains(key) || reset.contains(key))
                TextButton(
                  onPressed: () => update(() {
                    edits.remove(key);
                    if (!reset.remove(key)) reset.add(key);
                  }),
                  child: Text(reset.contains(key) ? '撤销' : '恢复识别'),
                ),
            ],
          ),
      group('识别依据与强化状态', [
        reportView({
          for (final k in [
            'observed',
            'skillIds',
            'tdId',
            'cnAssumed',
            'manual',
            'missing',
          ])
            k: row[k],
        }),
      ]),
      footer(
        ctx,
        '保存修正',
        invalid.isNotEmpty
            ? null
            : () => run(() async {
                final patch = <String, dynamic>{
                  ...edits,
                  for (final k in reset) k: null,
                };
                if (patch.isEmpty) throw const FormatException('尚未修改');
                final next = await boxCall(m, 'edit', {
                  'kind': kind,
                  'id': row['id'],
                  'revision': box['revision'],
                  'fields': patch,
                });
                if (ctx.mounted) Navigator.pop(ctx, next);
              }),
      ),
    ]),
    width: 510,
  );
}

Future<void> snapshot(BuildContext context, WorkshopModel m) async {
  final json = await boxCall(m, 'snapshot');
  final data = json['details'];
  if (!context.mounted) return;
  if (data == null) return reportDialog(context, '账号快照', '当前账号还没有完整快照。');
  var category = 'items', q = '';
  const names = {
    'items': '道具',
    'coins': '从者硬币',
    'clears': '关卡通关',
    'storage': '保管室',
    'copies': '同名从者',
  };
  await sheet<void>(context, '账号快照 · ${json['tag'] ?? ''}', (ctx, update) {
    final source = data[category];
    final items = source is Map
        ? source
        : source is List
        ? source.asMap()
        : {};
    final result = items.entries
        .where((e) => '${e.key} ${e.value}'.toLowerCase().contains(q))
        .toList();
    return stack([
      group('快照概要', [
        reportView({
          for (final k in (data as Json).keys)
            if (!names.containsKey(k)) k: data[k],
        }),
      ]),
      chooseField('分类', category, names, (v) => update(() => category = v)),
      line('名称或编号', q, (v) => update(() => q = v.trim().toLowerCase())),
      Text('共 ${result.length} 项', style: caption),
      SizedBox(
        height: 310,
        child: ListView.builder(
          itemCount: result.length,
          itemBuilder: (_, i) {
            final e = result[i];
            if (e.value is Map) {
              return group(
                '${e.value['name'] ?? names[category]} · #${e.value['id'] ?? i + 1}',
                [reportView(e.value)],
                key: ValueKey((category, e.key)),
              );
            }
            return ListTile(
              title: Text('${names[category]}  #${e.key}'),
              trailing: Text('${e.value}'),
            );
          },
        ),
      ),
    ]);
  });
}

Future<bool> boxImport(BuildContext context, WorkshopModel m, Json box) async {
  final settings = box['dataImport'],
      scopes = {
        for (final e in rows(settings['scopes']))
          e['key'] as String: e['label'] as String,
      };
  String mode = 'snapshot-preview', scope = scopes.keys.firstOrNull ?? '';
  Json? preview;
  const channel = OptionalMethodChannel('maafgo/box-drop');
  final canDrop =
      (Platform.isWindows || Platform.isMacOS) &&
      m.workspace.api is LocalSession;
  if (canDrop) await channel.invokeMethod<void>('listen');
  try {
    if (!context.mounted) return false;
    return await panel<bool>(context, '导入 BOX', (ctx, update, run) {
          Future<void> read(bool paste, [File? dropped]) async {
            preview = null;
            final bytes = paste
                ? utf8.encode(
                    (await Clipboard.getData(Clipboard.kTextPlain))?.text ?? '',
                  )
                : dropped != null
                ? await dropped.readAsBytes()
                : await readFile(ctx, m, 'capture', mb: 64);
            if (bytes == null) return;
            if (bytes.isEmpty || bytes.length > 64 * 1024 * 1024) {
              throw const FormatException('请选择非空的 JSON、TXT 或 Gzip 文件，最大 64 MB');
            }
            if (mode == 'inventory') {
              if (!ctx.mounted ||
                  !await ask(
                    ctx,
                    '更新羁绊库存？',
                    '将校验账号并备份原库存，仅更新本地持有与羁绊数据。',
                    '备份并导入',
                  )) {
                return;
              }
              final r = await m.tool('inventory', {
                'bytes': base64Encode(bytes),
              });
              if (ctx.mounted) await reportDialog(ctx, '库存导入完成', r['imported']);
              if (ctx.mounted) Navigator.pop(ctx, true);
              return;
            }
            preview = await m.tool('box', {
              'route': mode,
              'bytes': base64Encode(bytes),
            });
          }

          if (canDrop) {
            channel.setMethodCallHandler((call) async {
              if (!ctx.mounted ||
                  ModalRoute.of(ctx)?.isCurrent != true ||
                  call.method != 'file') {
                return;
              }
              await run(() async {
                final path = call.arguments;
                if (path is! String ||
                    !validBoxDrop(path, macOS: Platform.isMacOS)) {
                  throw const FormatException('请一次拖入一个本地 JSON、TXT 或 Gzip 文件');
                }
                if (!await ask(ctx, '读取拖入的文件？', p.basename(path), '读取') ||
                    !ctx.mounted) {
                  return;
                }
                final file = File(path);
                if (await file.length() > 64 * 1024 * 1024) {
                  throw const FormatException('文件超过 64 MB');
                }
                await read(false, file);
              });
            });
          }
          return CallbackShortcuts(
            bindings: {
              workshopShortcut(LogicalKeyboardKey.keyV): () =>
                  run(() => read(true)),
            },
            child: Focus(
              autofocus: true,
              child: stack([
                Text(
                  canDrop
                      ? '将本地文件拖到此处，或按 ${usesCommand ? '⌘' : 'Ctrl+'}V 粘贴 JSON。原始登录数据不会显示在工坊中。'
                      : '只读取你选择的本地文件或明确粘贴的 JSON。原始登录数据不会显示在工坊中。',
                  style: caption,
                ),
                chooseField(
                  '导入方式',
                  mode,
                  const {
                    'snapshot-preview': '导入完整账号快照',
                    'import-preview': '补充 BOX 练度',
                    'inventory': '仅更新持有与羁绊库存',
                  },
                  (v) => update(() {
                    mode = v;
                    preview = null;
                  }),
                ),
                if (mode == 'snapshot-preview')
                  Text(
                    '确认导入后，将按登录抓包重建持有清单，保留手动修正。要保留原清单，请选「补充 BOX 练度」。',
                    style: caption,
                  ),
                flow([
                  action(
                    '选择文件',
                    () => run(() => read(false)),
                    icon: Icons.folder_open,
                  ),
                  action(
                    '粘贴 JSON',
                    () => run(() => read(true)),
                    icon: Icons.content_paste,
                  ),
                ]),
                if (preview != null) ...[
                  Text('导入预览', style: strong),
                  reportView({...preview!}..remove('previewId')),
                  FilledButton(
                    onPressed: () => run(() async {
                      final result = await boxCall(m, 'import-confirm', {
                        'previewId': preview!['previewId'],
                      });
                      if (ctx.mounted) await reportDialog(ctx, '导入完成', result);
                      if (ctx.mounted) Navigator.pop(ctx, true);
                    }),
                    child: const Text('确认导入当前实例'),
                  ),
                ],
                if (scopes.isNotEmpty)
                  group('从模拟器扫描', [
                    chooseField(
                      '扫描范围',
                      scope,
                      scopes,
                      (v) => update(() => scope = v),
                    ),
                    action(
                      '复制 Maa 任务配置',
                      () => run(() async {
                        final result = await boxCall(m, 'import-plan', {
                          'scope': scope,
                        });
                        if (ctx.mounted) await copyText(ctx, result['text']);
                      }),
                    ),
                    if (settings['last'] != null) reportView(settings['last']),
                  ]),
              ]),
            ),
          );
        }) ??
        false;
  } finally {
    if (canDrop) {
      channel.setMethodCallHandler(null);
      await channel.invokeMethod<void>('stop');
    }
  }
}

Future<bool> boxManager(
  BuildContext context,
  WorkshopModel m, {
  ValueChanged<FarmSuggestion>? onFarm,
}) async {
  var box = await boxCall(m, '');
  if (!context.mounted) return false;
  await m.loadCatalog();
  if (!context.mounted) return false;
  var changed = false;
  String kind = 'servants';
  await panel<void>(context, 'BOX 管理 · ${m.workspace.name}', (
    ctx,
    update,
    run,
  ) {
    Future<void> refresh() async {
      final before = box['revision'];
      box = await boxCall(m, '');
      if (before == null || before != box['revision']) changed = true;
      await m.reloadCatalog();
    }

    return stack([
      flow([
        Text(box['account']?['label'] ?? '当前实例', style: strong),
        if (m.native && m.workspace.device['layer'] == 'cn')
          ...growthActions(
            ctx,
            m,
            () => run(refresh),
            onFarm: onFarm == null
                ? null
                : (s) {
                    if (ModalRoute.isCurrentOf(ctx) == true) {
                      Navigator.pop(ctx);
                      onFarm(s);
                    }
                  },
          ),
        action(
          '导入数据',
          () => run(() async {
            if (await boxImport(ctx, m, box)) {
              changed = true;
              await refresh();
            }
          }),
          icon: Icons.file_download_outlined,
        ),
        action('账号快照', () => run(() => snapshot(ctx, m))),
        action('刷新', () => run(refresh), icon: Icons.refresh),
      ]),
      if ((box['warnings'] as List? ?? []).isNotEmpty)
        reportView(box['warnings']),
      group('覆盖率与最近一次扫描', [
        reportView({
          'coverage': box['coverage'],
          'run': box['run'],
          'last': box['last'],
          'quests': box['quests'],
        }),
      ]),
      flow([
        for (final k in ['servants', 'equips', 'mysticCodes'])
          ChoiceChip(
            label: Text('${labels[k]}  ${rows(box[k]).length}'),
            selected: k == kind,
            onSelected: (_) => update(() => kind = k),
          ),
      ]),
      SizedBox(
        height: 470,
        child: CollectionBrowser(
          key: ValueKey(kind),
          model: m,
          mode: CollectionMode.corrections,
          records: rows(box[kind]),
          kind: switch (kind) {
            'equips' => EntryKind.equip,
            'servants' => EntryKind.servant,
            _ => EntryKind.master,
          },
          rowBuilder: (_, row) {
            final values = row['values'] as Json;
            return ListTile(
              contentPadding: EdgeInsets.zero,
              leading: kind == 'mysticCodes'
                  ? mysticImage(m.catalog?.byMaster[row['id']])
                  : Portrait(
                      m.workspace.api,
                      row['id'],
                      equip: kind == 'equips',
                    ),
              title: Text(
                [
                  row['name'],
                  if (row['rarity'] != null) '★ ${row['rarity']}',
                  if (kind == 'servants') classOf(row),
                  if (kind == 'equips') row['filters']?['kindLabel'],
                ].whereType<String>().join('  ·  '),
                style: strong,
              ),
              subtitle: Text(
                [
                  for (final e in values.entries)
                    '${labels[e.key] ?? e.key} ${e.value is List
                        ? e.value.join('/')
                        : e.value == true
                        ? '是'
                        : e.value == false
                        ? '否'
                        : e.value ?? '—'}',
                ].join('   '),
                style: caption,
              ),
              trailing: const Icon(Icons.edit_outlined, size: 18),
              onTap: () => run(() async {
                final value = await correct(ctx, m, box, kind, row);
                if (value != null) {
                  box = value;
                  changed = true;
                  await m.reloadCatalog();
                }
              }),
            );
          },
        ),
      ),
    ]);
  }, width: 830);
  return changed;
}

Future<Json?> weekly(BuildContext context, WorkshopModel m) {
  String day = '', ids = '';
  var war = 0, dirty = true;
  Json? plan;
  final left = <String, int?>{};
  return panel<Json>(
    context,
    '周常路线 · 国服',
    (ctx, update, run) => stack([
      line('日期  YYYY-MM-DD，默认今天', day, (v) {
        day = v.trim();
        update(() => dirty = true);
      }),
      line('候选关卡 ID，用逗号分隔，可留空', ids, (v) {
        ids = v;
        update(() => dirty = true);
      }),
      flow([
        digits(
          '最大 War ID',
          null,
          (v) => update(() {
            war = v ?? 0;
            dirty = true;
          }),
          length: 4,
        ),
        action(
          '计算路线',
          () => run(() async {
            if (left.containsValue(null)) {
              throw const FormatException('请填写剩余数量，已完成填 0');
            }
            plan = await boxCall(m, 'weekly', {
              if (day != '') 'date': day,
              'maxWarId': war,
              if (ids.trim() != '') 'questIds': numbers(ids),
              'remaining': left,
            });
            dirty = false;
          }),
        ),
        if (plan != null)
          action(
            '重置进度',
            () => update(() {
              left.clear();
              plan = null;
              dirty = true;
            }),
          ),
      ]),
      if (plan != null) ...[
        Text(
          '${plan!['date']}   ·   ${plan!['totalRuns']} 场   ·   ${plan!['totalAP']} AP',
          style: heading,
        ),
        group('进度来源', [reportView(plan!['progress'])]),
        for (final g in rows(plan!['goals']))
          Row(
            children: [
              Expanded(child: Text('${g['description']}  /  ${g['count']}')),
              digits(
                '剩余',
                left[g['id']] ?? g['remaining'],
                (v) => update(() {
                  left[g['id']] = v;
                  dirty = true;
                }),
                key: ValueKey((plan, g['id'])),
                width: 78,
              ),
            ],
          ),
        if (dirty)
          Text('进度有变化，请重新计算后选用。', style: caption)
        else
          for (final s in rows(plan!['route']))
            group('${s['name']}   × ${s['runs']}', [
              reportView(s),
              action('带入自动配队', () => Navigator.pop(ctx, s)),
            ], note: '${s['war']}  ·  ${s['ap']} AP'),
      ],
    ]),
  );
}

Future<Json?> automation(
  BuildContext context,
  Json cfg,
  int quest,
  int phase, {
  Json? grand,
}) async {
  String kind = grand == null ? 'weekly' : 'farm_rotate', rotation = 'reserve';
  int? ap, runs;
  int pods = 0;
  final int count = cfg['count'] ?? 1;
  final int requiredAP = (grand?['ap'] ?? 0) * count;
  final int requiredPods = (grand?['stormPods'] ?? 0) * count;
  Json request() {
    if ((ap != null && ap! <= 0) ||
        (kind == 'weekly' ? (runs ?? 0) < 1 : quest <= 0 || phase <= 0)) {
      throw const FormatException('请填写有效的上限与任务参数');
    }
    if (grand != null &&
        ((ap ?? requiredAP) < requiredAP || pods < requiredPods)) {
      throw FormatException(
        '上限不足。$count 场需要 $requiredAP AP 和 $requiredPods 个风暴罐。',
      );
    }
    final search = Map<String, dynamic>.of(cfg)
      ..remove('grandClass')
      ..remove('grandBondMode');
    final hash = search.remove('jpEnemyHash');
    return {
      'kind': kind,
      'options': <String, dynamic>{
        if (kind == 'weekly') ...{
          'count': runs,
          'weeklyStrategy': 'native',
        } else ...{
          ...search,
          'questId': quest,
          'phase': phase,
          if (hash != null) 'jpEnemyHashes': {'$quest': hash},
          if (requiredPods > 0) 'maxStormPods': pods,
        },
        if (ap != null || requiredAP > 0) 'maxAP': ap ?? requiredAP,
        'rotation': rotation,
        if (cfg['costLimit'] != null) 'costLimit': cfg['costLimit'],
      },
    };
  }

  return panel<Json>(
    context,
    grand == null ? '配置周常与轮换' : '冠位满绊轮换',
    (ctx, update, run) => stack([
      if (grand == null)
        chooseField('任务', kind, const {
          'weekly': '自动周常',
          'farm_rotate': '同关 BOX 轮换',
        }, (v) => update(() => kind = v))
      else ...[
        Text(
          '${grand['questName'] ?? quest} · $count 场，共需 $requiredAP AP 和 $requiredPods 个风暴罐。',
          style: strong,
        ),
        Text(
          '从国服终端首页开始。轮换按本人登记的冠位和三槽礼装重新配队，换人后重新回放。请在任务中心核对账号和预算。',
          style: caption,
        ),
      ],
      Text(farmBondHint, style: caption),
      chooseField('满绊处理', rotation, const {
        'reserve': '保留战斗核心，核心满绊即停',
        'replan': '允许重新选择战斗核心',
      }, (v) => update(() => rotation = v)),
      flow([
        if (kind == 'weekly') digits('场数上限', runs, (v) => runs = v),
        digits('AP 上限（留空自动）', ap, (v) => ap = v, length: 5, width: 166),
        if (requiredPods > 0) digits('风暴罐上限', pods, (v) => pods = v ?? 0),
      ]),
      footer(
        ctx,
        '带入任务中心',
        () => run(() async {
          final data = request();
          Navigator.pop(ctx, data);
        }),
        extra: action(
          '复制参数',
          () => run(() => copyText(ctx, pretty(request()))),
        ),
      ),
    ]),
  );
}
