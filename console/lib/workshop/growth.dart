import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../session.dart';
import '../stage_picker.dart';
import '../tasks.dart';
import '../widgets.dart';
import 'fields.dart';
import 'model.dart';
import 'panels.dart';

List<Widget> growthActions(
  BuildContext context,
  WorkshopModel m,
  Future<void> Function() refresh, {
  ValueChanged<FarmSuggestion>? onFarm,
}) {
  Future<void> open(bool importFirst) async {
    try {
      final imported = importFirst ? await _importBox(context, m) : null;
      if (!context.mounted || importFirst && imported == null) return;
      final selected = await showDialog<FarmSuggestion>(
        context: context,
        builder: (_) => _Planner(m, imported, canDraft: onFarm != null),
      );
      if (context.mounted) await refresh();
      if (context.mounted &&
          selected != null &&
          selected.scope == m.workspace.draftScope) {
        onFarm?.call(selected);
      }
    } catch (e) {
      if (context.mounted) toast(context, message(e));
    }
  }

  return [
    FilledButton.icon(
      onPressed: () => open(false),
      icon: const Icon(Icons.insights_rounded, size: 18),
      label: const Text('养成规划'),
    ),
    action(
      '导入 Chaldea BOX',
      () => open(true),
      icon: Icons.file_download_outlined,
    ),
  ];
}

Future<Json?> _importBox(BuildContext context, WorkshopModel m) {
  Json? preview;
  int? selected;
  bool apply = false;
  return panel<Json>(context, '导入 Chaldea BOX', (ctx, update, run) {
    Future<void> read(String kind) async {
      preview = null;
      selected = null;
      apply = false;
      final data = kind == 'paste'
          ? utf8.encode(
              (await Clipboard.getData(Clipboard.kTextPlain))?.text ?? '',
            )
          : await readFile(ctx, m, kind, mb: 64);
      if (data == null || !ctx.mounted) return;
      if (data.isEmpty || data.length > 64 * 1024 * 1024) {
        throw const FormatException('请选择非空的 Chaldea 备份，最大 64 MiB。');
      }
      preview = await m.tool('growth', {
        'action': 'preview',
        'bytes': base64Encode(data),
      });
      final cn = rows(preview!['users']).where((e) => e['region'] == 'CN');
      if (cn.length == 1) selected = cn.single['index'];
    }

    final users = rows(preview?['users']).where((e) => e['region'] == 'CN');
    final user = users.where((e) => e['index'] == selected).firstOrNull;
    final warnings = [
      for (final warning in user?['warnings'] ?? [])
        Text(warning, style: caption.copyWith(color: amber)),
    ];
    return stack([
      Text(
        '选择 Chaldea 的 userdata.json 或包含它的 ZIP 备份（最大 64 MiB）。仅在本机预览国服账号，确认后新建独立规划档。',
        style: caption,
      ),
      flow([
        action(
          '选择 JSON',
          () => run(() => read('json')),
          icon: Icons.folder_open,
        ),
        action(
          '选择 ZIP',
          () => run(() => read('zip')),
          icon: Icons.folder_zip_outlined,
        ),
        action(
          '粘贴 JSON',
          () => run(() => read('paste')),
          icon: Icons.content_paste,
        ),
      ]),
      if (preview != null && users.isEmpty)
        Text('这份备份没有可导入的国服账号。', style: TextStyle(color: bad)),
      if (users.isNotEmpty)
        chooseField<int>(
          '国服账号',
          selected ?? -1,
          {
            for (final u in users)
              u['index'] as int:
                  '${u['label']} · ${u['servants']} 名从者 · ${u['equips']} 种礼装',
          },
          (v) => update(() {
            selected = v;
            apply = false;
          }),
        ),
      if (user != null) ...[
        _band([
          Text('将导入 ${user['label']} 的规划数据', style: strong),
          Text(
            '从者 ${user['servants']}   ·   礼装 ${user['equips']}   ·   素材 ${user['items']}   ·   方案 ${user['plans']}',
          ),
        ]),
        if (warnings.length > 3)
          group('核对 ${warnings.length} 条导入提示', warnings)
        else
          ...warnings,
        if (preview!['canApply'] == true && user['canApply'] == true)
          CheckboxListTile(
            contentPadding: EdgeInsets.zero,
            title: Text('同时更新自动配队 BOX', style: strong),
            subtitle: Text('勾选后会备份原 BOX，并用当前练度替换此实例的自动配队数据。', style: caption),
            value: apply,
            onChanged: (v) => update(() => apply = v == true),
          )
        else
          Text('此账号仅导入独立规划档，保留当前自动配队 BOX。', style: caption),
        footer(ctx, '确认导入并查看规划', () async {
          if (apply &&
              !await ask(
                ctx,
                '更新自动配队 BOX？',
                '请确认「${user['label']}」与当前实例匹配。将备份原 BOX 并更新配队数据。',
                '备份并更新',
              )) {
            return;
          }
          if (!ctx.mounted) return;
          await run(() async {
            // The service consumes the preview token on the first import attempt.
            final token = preview!['previewId'];
            preview = null;
            final imported = await m.tool('growth', {
              'action': 'import',
              'previewId': token,
              'user': user['index'],
              'applyBox': apply,
            });
            if (ctx.mounted && ModalRoute.isCurrentOf(ctx) == true) {
              Navigator.pop(ctx, imported);
            }
          });
        }),
      ],
    ]);
  }, width: 600);
}

Widget _band(List<Widget> children) => Container(
  decoration: BoxDecoration(color: sky, borderRadius: small),
  padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
  child: Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    spacing: 6,
    children: children,
  ),
);

String _number(int n) => n.toString().replaceAllMapped(
  RegExp(r'(\d)(?=(\d{3})+(?!\d))'),
  (m) => '${m[1]},',
);

class _Planner extends StatefulWidget {
  const _Planner(this.model, this.initial, {required this.canDraft});
  final bool canDraft;
  final WorkshopModel model;
  final Json? initial;
  @override
  State<_Planner> createState() => _PlannerState();
}

enum _Tab { servants, items, routes, equips }

enum _Filter { all, owned, planned, missing, needed }

class _PlannerState extends State<_Planner> {
  Json? data;
  bool busy = false;
  String? error;
  _Tab tab = _Tab.servants;
  _Filter filter = _Filter.all;
  String query = '';
  WorkshopModel get m => widget.model;
  Json get state => data!;
  List<Json> get plans => rows(data?['plans']);
  List<Json> get servants => rows(data?['servants']);
  List<Json> get items => rows(data?['items']);
  List<Json> get routes => rows(data?['routes']);
  List<Json> get equips => [
    ...rows(data?['equips']),
    ...rows(data?['mysticCodes']),
  ];

  @override
  void initState() {
    super.initState();
    data = widget.initial;
    if (data == null) load();
  }

  // Always submit the version that was displayed when the user edited it.
  // Switching an instance or changing inventory invalidates an old write.
  Future<void> load([Json args = const {'action': 'read'}]) async {
    if (busy) return;
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final next = await m.tool('growth', args);
      if (!mounted) return;
      final changed =
          next['plan'] != data?['plan'] || next['profile'] != data?['profile'];
      data = next;
      if (changed) {
        select(_Tab.servants);
      } else if (tab == _Tab.routes && routes.isEmpty) {
        select(_Tab.items);
      }
    } catch (e) {
      error = message(e);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> save(String action, [Json values = const {}]) => load({
    'action': action,
    'profile': state['profile'],
    'plan': state['plan'],
    'revision': state['revision'],
    ...values,
  });

  void select(_Tab value) {
    tab = value;
    query = '';
    filter = value == _Tab.items && items.any((item) => item['missing'] > 0)
        ? _Filter.missing
        : _Filter.all;
  }

  Future<void> manage(String action) async {
    final plan =
        plans.firstWhere((p) => p['id'] == state['plan'])['name'] as String;
    final profileName =
        rows(state['profiles'])
                .firstWhere((p) => p['id'] == state['profile'])['name']
            as String;
    if (action == 'renameProfile') {
      final name = await prompt(
        context,
        '重命名独立档',
        profileName,
        note: '最多 30 个字符。名称仅在本机显示。',
        label: '保存',
      );
      if (mounted && name != null) await save(action, {'name': name});
    } else if (action == 'createPlan' || action == 'renamePlan') {
      final create = action == 'createPlan';
      final name = await prompt(
        context,
        create ? '新建方案' : '重命名方案',
        create ? '' : plan,
        note: '方案名最多 30 个字符，每个规划档可保存 5 套方案。',
        label: '保存',
      );
      if (!mounted || name == null) return;
      if (name.runes.length > 30) {
        toast(context, '方案名最多 30 个字符。');
        return;
      }
      await save(action, {'name': name});
    } else {
      final profile = action == 'deleteProfile';
      final label = profile ? '删除独立档' : '删除方案';
      if (await ask(
            context,
            '$label？',
            profile
                ? '将删除「$profileName」及其所有规划。原始备份和自动配队 BOX 保持不变。'
                : '将删除「$plan」中的全部养成目标，保留当前练度和库存。',
            label,
          ) &&
          mounted) {
        await save(action);
      }
    }
  }

  Widget controls(double width) {
    final planned = servants.where((e) => e['planned'] == true).length;
    final missing = items.where((e) => e['missing'] > 0).length;
    final qp = items.where((e) => e['id'] == 1).firstOrNull;
    final profile = chooseField<String>('规划档', state['profile'], {
      for (final p in rows(state['profiles']))
        p['id'] as String: p['name'] as String,
    }, (id) => load({'action': 'read', 'profile': id}));
    final plan = Row(
      children: [
        Expanded(
          child: chooseField<String>(
            '方案',
            state['plan'],
            {for (final p in plans) p['id'] as String: p['name'] as String},
            (id) => load({
              'action': 'read',
              'profile': state['profile'],
              'plan': id,
            }),
          ),
        ),
        IconButton(
          tooltip: '新建方案',
          icon: const Icon(Icons.add),
          onPressed: plans.length >= 5 ? null : () => manage('createPlan'),
        ),
        PopupMenuButton<String>(
          tooltip: '管理规划',
          onSelected: manage,
          itemBuilder: (_) => [
            const PopupMenuItem(value: 'renamePlan', child: Text('重命名方案')),
            PopupMenuItem(
              value: 'deletePlan',
              enabled: plans.length > 1,
              child: const Text('删除方案'),
            ),
            if (state['profile'] != 'box') ...[
              const PopupMenuItem(
                value: 'renameProfile',
                child: Text('重命名独立档'),
              ),
              const PopupMenuItem(value: 'deleteProfile', child: Text('删除独立档')),
            ],
          ],
        ),
      ],
    );
    return Column(
      // On a failed profile switch, restore the selector to the visible data.
      key: ValueKey(error != null),
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 10,
      children: [
        if (width >= 500)
          Row(
            children: [
              Expanded(child: profile),
              space,
              Expanded(child: plan),
            ],
          )
        else ...[
          profile,
          plan,
        ],
        if ((state['warnings'] as List? ?? []).isNotEmpty)
          group('核对导入提示', [
            for (final note in state['warnings']) Text(note, style: caption),
          ]),
        flow([
          for (final entry in {
            _Tab.servants: '从者目标 · $planned',
            _Tab.items: '素材缺口 · $missing',
            if (routes.isNotEmpty) _Tab.routes: '刷本建议',
            if (equips.isNotEmpty) _Tab.equips: '已持有礼装 · ${equips.length}',
          }.entries)
            ChoiceChip(
              label: Text(entry.value),
              selected: tab == entry.key,
              onSelected: (selected) {
                if (selected) setState(() => select(entry.key));
              },
            ),
        ]),
        if (tab == _Tab.servants || tab == _Tab.items) ...[
          if (qp != null && qp['need'] > 0)
            Text(
              'QP 需求 ${_number(qp['need'])}    库存 ${_number(qp['have'])}    缺口 ${_number(qp['missing'])}',
              style: caption,
            ),
          if (tab == _Tab.servants)
            Text('点选从者规划再临、技能、圣杯等养成目标。规划不会执行游戏操作。', style: caption)
          else
            Text('点选素材可查看消耗明细、修正规划库存。', style: caption),
        ] else if (tab == _Tab.routes)
          routeSummary(),
      ],
    );
  }

  Widget search(BoxConstraints bounds) {
    final field = FilterField(
      switch (tab) {
        _Tab.servants => '搜索从者名称、图鉴编号或 ID',
        _Tab.equips => '搜索概念礼装或御主礼装',
        _ => '搜索素材名称或 ID',
      },
      (text) => setState(() => query = text.trim().toLowerCase()),
      key: ValueKey((tab, state['profile'], state['plan'])),
    );
    final options = flow([
      for (final entry in {
        _Filter.all: tab == _Tab.servants ? '全部从者' : '全部素材',
        if (tab == _Tab.servants) ...{
          _Filter.owned: '已持有',
          _Filter.planned: '已规划',
        } else ...{
          _Filter.missing: '仅看缺口',
          _Filter.needed: '规划所需',
        },
      }.entries)
        ChoiceChip(
          label: Text(entry.value),
          selected: filter == entry.key,
          onSelected: (_) => setState(() => filter = entry.key),
        ),
    ]);
    final bar = ColoredBox(
      color: surface,
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 10),
        child: tab == _Tab.equips
            ? field
            : bounds.maxWidth >= 650
            ? Row(
                children: [
                  Expanded(child: field),
                  space,
                  options,
                ],
              )
            : stack([field, options]),
      ),
    );
    return bounds.maxHeight >= 400
        ? PinnedHeaderSliver(child: bar)
        : SliverToBoxAdapter(child: bar);
  }

  Future<void> editServant(Json row) async {
    final result = await _editGrowth(context, row);
    if (!mounted || result == null) return;
    if (result['reset'] == true) {
      await save('resetServant', {'id': row['id']});
    } else {
      await save('saveServant', {'id': row['id'], ...result});
    }
  }

  Future<void> editStock(Json row) async {
    int? have = row['have'];
    final sources = rows(row['sources']);
    final count = await sheet<int>(context, row['name'], (ctx, update) {
      final valid = have != null && have! <= 1000000000000;
      return stack([
        _materials(row),
        if (sources.isNotEmpty)
          group('方案消耗明细', [
            for (final s in sources)
              Row(
                children: [
                  Expanded(child: Text(s['name'])),
                  Text(_number(s['need']), style: strong),
                ],
              ),
          ], open: sources.length <= 6),
        digits('规划库存', row['have'], (v) => update(() => have = v), length: 13),
        Text(
          valid ? '此规划档下所有方案共用库存。仅修正本地记录。' : '请输入 0 到 1,000,000,000,000 之间的整数。',
          style: caption.copyWith(color: valid ? muted : bad),
        ),
        footer(ctx, '保存库存', valid ? () => Navigator.pop(ctx, have) : null),
      ]);
    }, width: 430);
    if (mounted && count != null) {
      await save('stock', {'id': row['id'], 'count': count});
    }
  }

  List<Json> get visible {
    if (tab == _Tab.routes) return routes;
    final list = tab == _Tab.servants
        ? servants
        : tab == _Tab.items
        ? items
        : equips;
    return list.where((e) {
      if (query.isNotEmpty &&
          !'${e['name']} ${e['id']} ${e['no'] ?? ''}'.toLowerCase().contains(
            query,
          )) {
        return false;
      }
      return switch (filter) {
        _Filter.all => true,
        _Filter.owned => e['owned'] == true,
        _Filter.planned => e['planned'] == true,
        _Filter.missing => e['missing'] > 0,
        _Filter.needed => e['need'] > 0,
      };
    }).toList();
  }

  Widget servantTile(Json row) {
    final owned = row['owned'] == true;
    final current = _summary(row['current']);
    final target = row['planned'] == true ? _summary(row['target']) : null;
    return Tile(
      tap: () => editServant(row),
      child: Row(
        children: [
          Portrait(m.workspace.api, row['baseId'] ?? row['id'], size: 50),
          space,
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              spacing: 5,
              children: [
                flow([
                  Text(row['name'], style: strong),
                  Text('No.${row['no']}   ★${row['rarity']}', style: caption),
                  if (!owned)
                    Pill('未持有', color: muted)
                  else if (row['lv'] != null)
                    Text(
                      'Lv.${row['lv']} · 宝具 ${row['tdLv'] ?? '—'}',
                      style: caption,
                    ),
                  if (row['planned'] == true) const Pill('已规划'),
                ]),
                Text('当前   $current', style: caption),
                if (target != null) ...[
                  if (current != target)
                    Text('目标   $target', style: caption.copyWith(color: sea)),
                  for (final change in _extraChanges(
                    rows(row['extras']),
                    row['current'],
                    row['target'],
                  ))
                    Text(change, style: caption.copyWith(color: sea)),
                ],
              ],
            ),
          ),
          Icon(Icons.chevron_right, size: 19, color: muted),
        ],
      ),
    );
  }

  Widget itemTile(Json row) => Tile(
    tap: () => editStock(row),
    child: Row(
      children: [
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            spacing: 5,
            children: [
              Text(row['name'], style: strong),
              _materials(row),
            ],
          ),
        ),
        Icon(Icons.edit_outlined, size: 17, color: muted),
      ],
    ),
  );

  Widget routeSummary() {
    int runs = 0, ap = 0;
    for (final route in routes) {
      final int count = route['runs'];
      runs += count;
      ap += count * (route['ap'] as int);
    }
    return _band([
      Text(
        '合计约 ${_number(runs)} 次 · ${_number(ap)} AP',
        style: strong.copyWith(color: sea),
      ),
      Text(
        '按日服掉率估算，日常本以游戏当日开放为准。场次为期望值，缺少掉落数据的素材未计入。规划不会发起战斗。',
        style: caption,
      ),
    ]);
  }

  Future<void> suggest(Json row) async {
    final w = m.workspace;
    final scope = w.draftScope;
    final revision = state['revision'];
    final runs = row['runs'] as int;
    final count = runs.clamp(1, 999);
    Future<List<Json>>? load;
    final stage = await sheet<Json>(
      context,
      '带入全自动周回',
      (ctx, update) => FutureBuilder<List<Json>>(
        future: load ??= readFarmStages(w),
        builder: (_, reply) {
          if (reply.hasError) {
            return stack([
              Text(message(reply.error!)),
              action('重新加载', () => update(() => load = readFarmStages(w))),
            ]);
          }
          if (!reply.hasData) return const LinearProgressIndicator();
          final match = reply.data!
              .where((s) => s['questId'] == row['questId'])
              .singleOrNull;
          if (match == null) {
            return const Text('这条建议不在当前国服导航目录中，请核对开放情况。原任务未更改。');
          }
          return stack([
            Text(match['name'], style: heading),
            Text(stageLine(match), style: caption),
            Text('${w.name} · ${row['itemName']} · 预计 $runs 场'),
            Text('本批 $count 场，预计 ${match['ap'] * count} AP', style: strong),
            if (runs > 999) Text('每批最多 999 场，余下的场次需另行规划。', style: caption),
            const Text(
              '只将关卡和场数带入当前国服实例，替换原全自动周回草稿。使用当前实例的 BOX，须重新设置自然 AP 上限并预检。',
            ),
            footer(ctx, '确认带入草稿', () => Navigator.pop(ctx, match)),
          ]);
        },
      ),
    );
    if (!mounted || stage == null || ModalRoute.isCurrentOf(context) != true) {
      return;
    }
    if (w != m.workspace ||
        scope != w.draftScope ||
        revision != data?['revision']) {
      toast(context, '账号或规划已变化，请重新核对。');
      return;
    }
    Navigator.pop(context, (stage: stage, count: count, scope: scope));
  }

  Widget routeTile(Json row) => Padding(
    padding: const EdgeInsets.all(12),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      spacing: 6,
      children: [
        Text(row['name'], style: strong),
        Text('预计掉落   ${row['itemName']}', style: caption.copyWith(color: sea)),
        Text(
          '关卡 ${row['questId']}   ·   ${row['ap']} AP / 次   ·   约 ${row['runs']} 次',
          style: caption,
        ),
        flow([
          if (widget.canDraft && row['questId'] is int && row['runs'] > 0)
            action(
              '带入全自动周回',
              busy ? null : () => suggest(row),
              icon: Icons.repeat,
            ),
          TextButton(
            onPressed: () => copyText(context, "${row['questId']}"),
            child: const Text('复制关卡 ID'),
          ),
        ]),
      ],
    ),
  );

  Widget equipTile(Json row) {
    final master = !row.containsKey('limitBreak');
    return Padding(
      padding: const EdgeInsets.all(12),
      child: Row(
        children: [
          if (master)
            mysticImage(null, size: 38)
          else
            Portrait(m.workspace.api, row['id'], equip: true),
          space,
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              spacing: 4,
              children: [
                Text(row['name'], style: strong),
                Text(
                  '${master ? '御主礼装' : '概念礼装'} · Lv.${row['lv']}',
                  style: caption,
                ),
              ],
            ),
          ),
          if (row['limitBreak'] == true) const Pill('满破'),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final list = visible;
    final tile = switch (tab) {
      _Tab.servants => servantTile,
      _Tab.items => itemTile,
      _Tab.routes => routeTile,
      _Tab.equips => equipTile,
    };
    return Dialog(
      insetPadding: const EdgeInsets.symmetric(horizontal: 10, vertical: 16),
      backgroundColor: surface,
      child: Container(
        constraints: const BoxConstraints(maxWidth: 960, maxHeight: 800),
        padding: const EdgeInsets.fromLTRB(16, 10, 16, 14),
        child: Column(
          children: [
            Row(
              children: [
                Expanded(child: Text('养成规划', style: heading)),
                IconButton(
                  tooltip: '导入 Chaldea BOX',
                  icon: const Icon(Icons.file_download_outlined),
                  onPressed: busy
                      ? null
                      : () async {
                          final imported = await _importBox(context, m);
                          if (!mounted || imported == null) return;
                          setState(() {
                            data = imported;
                            error = null;
                            select(_Tab.servants);
                          });
                        },
                ),
                const CloseButton(),
              ],
            ),
            if (busy) const LinearProgressIndicator(),
            if (error != null)
              Row(
                children: [
                  Expanded(
                    child: Text(
                      error!,
                      style: caption.copyWith(color: bad),
                      maxLines: 4,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  TextButton(
                    onPressed: () => load(),
                    child: const Text('重新读取'),
                  ),
                ],
              ),
            if (data != null)
              Expanded(
                child: AbsorbPointer(
                  absorbing: busy,
                  child: LayoutBuilder(
                    builder: (_, bounds) => CustomScrollView(
                      key: ValueKey((tab, state['profile'], state['plan'])),
                      slivers: [
                        SliverToBoxAdapter(
                          child: Padding(
                            padding: const EdgeInsets.only(top: 12),
                            child: controls(bounds.maxWidth),
                          ),
                        ),
                        if (tab != _Tab.routes) search(bounds),
                        if (list.isEmpty)
                          SliverToBoxAdapter(
                            child: Blank(
                              filter == _Filter.missing && query.isEmpty
                                  ? '暂无已知素材缺口'
                                  : '没有符合条件的记录',
                            ),
                          )
                        else
                          SliverList.separated(
                            itemCount: list.length,
                            itemBuilder: (_, i) => tile(list[i]),
                            separatorBuilder: (_, _) =>
                                const Divider(height: 1),
                          ),
                      ],
                    ),
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

Widget _materials(Json row) => flow([
  Text('需求 ${_number(row['need'])}', style: caption),
  Text('库存 ${_number(row['have'])}', style: caption),
  Text(
    '缺口 ${_number(row['missing'])}',
    style: strong.copyWith(color: row['missing'] > 0 ? amber : good),
  ),
]);

String _summary(Json record) =>
    '再临 ${record['ascension']} · 技能 ${record['skills'].join('/')} · 追加 ${record['appendSkills'].join('/')}';

Iterable<String> _extraChanges(
  List<Json> extras,
  Json current,
  Json target,
) sync* {
  for (final e in extras) {
    final key = e['key'];
    if (current[key] == target[key]) continue;
    String value(dynamic n) {
      if (e['max'] == 1 && e['min'] == 0) return n == 1 ? '已解锁' : '未解锁';
      return '$n';
    }

    yield '${e['label']}   ${value(current[key])} → ${value(target[key])}';
  }
}

Future<Json?> _editGrowth(BuildContext context, Json row) {
  final current = copyJson(row['current']);
  final target = copyJson(row['target']);
  final extras = rows(row['extras']);
  bool editingCurrent = false;
  final invalid = <String>{};
  return sheet<Json>(context, row['name'], (ctx, update) {
    final draft = editingCurrent ? current : target;

    int at(Json data, String key, int? i) =>
        i == null ? data[key] : data[key][i];
    void write(String key, int value, [int? i]) {
      void put(Json data) {
        if (i == null) {
          data[key] = value;
        } else {
          data[key][i] = value;
        }
      }

      final base = at(current, key, i);
      if (editingCurrent) {
        final old = at(target, key, i);
        put(current);
        if (old < value || old == base) put(target);
      } else if (value >= base) {
        put(target);
      }
    }

    Widget levels(
      String key,
      String label,
      int max, {
      int? index,
      int min = 0,
    }) {
      final first = editingCurrent ? min : at(current, key, index);
      return chooseField<int>(label, at(draft, key, index), {
        for (int v = first; v <= max; v++) v: '$v',
      }, (v) => update(() => write(key, v, index)));
    }

    Widget extraField(Json extra) {
      final String key = extra['key'], label = extra['label'];
      final int max = extra['max'];
      final int min = editingCurrent ? extra['min'] : current[key];
      if (max == 1 && extra['min'] == 0) {
        return SwitchListTile(
          title: Text(label, style: strong),
          dense: true,
          contentPadding: EdgeInsets.zero,
          value: draft[key] == 1,
          onChanged: min == 1
              ? null
              : (v) => update(() => write(key, v ? 1 : 0)),
        );
      }
      if (max - extra['min'] <= 20) {
        return levels(key, label, max, min: extra['min']);
      }
      return digits(
        '$label（$min–$max）',
        draft[key],
        (v) => update(() {
          if (v == null || v < min || v > max) {
            invalid.add(key);
          } else {
            invalid.remove(key);
            write(key, v);
          }
        }),
        key: ValueKey((editingCurrent, key)),
        length: max.toString().length,
      );
    }

    void preset(String key, int value) => update(() {
      for (int i = 0; i < draft[key].length; i++) {
        if (editingCurrent || value >= current[key][i]) write(key, value, i);
      }
    });

    return stack([
      _band([
        Text('当前   ${_summary(current)}', style: caption),
        Text('目标   ${_summary(target)}', style: strong.copyWith(color: sea)),
        for (final change in _extraChanges(extras, current, target))
          Text(change, style: caption),
      ]),
      flow([
        for (final active in [false, true])
          ChoiceChip(
            label: Text(active ? '修正当前' : '设置目标'),
            selected: active == editingCurrent,
            onSelected: invalid.isNotEmpty
                ? null
                : (_) => update(() => editingCurrent = active),
          ),
      ]),
      Text(
        editingCurrent
            ? '当前练度在此档所有方案间共用，仅修正规划数据。'
            : '目标不能低于当前练度。技能 0 表示未解锁或未知，追加技能解锁所需的从者硬币按从者计算。',
        style: caption,
      ),
      flow([
        action('满破', () => update(() => write('ascension', 4))),
        action('技能 9/9/9', () => preset('skills', 9)),
        action('技能 10/10/10', () => preset('skills', 10)),
        action('追加全满', () => preset('appendSkills', 10)),
      ]),
      flow([
        SizedBox(width: 100, child: levels('ascension', '再临', 4)),
        for (int i = 0; i < 3; i++)
          SizedBox(
            width: 90,
            child: levels('skills', '技能 ${i + 1}', 10, index: i),
          ),
      ]),
      flow([
        for (int i = 0; i < 5; i++)
          SizedBox(
            width: 90,
            child: levels('appendSkills', '追加 ${i + 1}', 10, index: i),
          ),
      ]),
      if (extras.isNotEmpty)
        group('圣杯、羁绊、芙芙与灵衣', [
          Text('芙芙按使用张数填写。', style: caption),
          for (final e in extras) extraField(e),
        ], key: ValueKey(editingCurrent)),
      if (invalid.isNotEmpty)
        Text('请检查额外项目的数值范围。', style: caption.copyWith(color: bad)),
      footer(
        ctx,
        '保存规划',
        invalid.isNotEmpty
            ? null
            : () => Navigator.pop(ctx, <String, dynamic>{
                'current': current,
                'target': target,
              }),
        extra: row['planned'] != true
            ? null
            : TextButton(
                onPressed: () async {
                  if (await ask(
                        ctx,
                        '重置目标？',
                        '仅清除本方案中「${row['name']}」的养成目标，保留已保存的当前练度。',
                        '确认重置',
                      ) &&
                      ctx.mounted) {
                    Navigator.pop(ctx, <String, dynamic>{'reset': true});
                  }
                },
                child: const Text('重置目标'),
              ),
      ),
    ]);
  }, width: 610);
}
