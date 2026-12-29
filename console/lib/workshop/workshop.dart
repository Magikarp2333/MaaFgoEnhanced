import 'dart:async';
import 'dart:convert';

import 'box.dart';
import 'catalog.dart';
import 'panels.dart';
import 'settings.dart';
import 'teams.dart';
import 'transfer.dart';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../library.dart';
import '../session.dart';
import '../tasks.dart';
import '../widgets.dart';
import 'fields.dart';
import 'model.dart';
import 'party.dart';
import 'tools.dart';
import 'tactics.dart';
import 'turns.dart';

class Workshop extends StatefulWidget {
  const Workshop(
    this.model, {
    required this.onUse,
    this.onPrepared,
    required this.lock,
    super.key,
  });
  final WorkshopModel model;
  final VoidCallback onUse;
  final ValueChanged<Json>? onPrepared;
  final ValueChanged<bool> lock;
  @override
  State<Workshop> createState() => _WorkshopState();
}

class _WorkshopState extends State<Workshop> {
  WorkshopModel get m => widget.model;
  Workspace get w => m.workspace;
  late Future<Catalog> ready;
  final scroll = ScrollController();
  bool busy = false;
  Json? prepared;
  Timer? autosave;
  void scheduleDraft() {
    autosave?.cancel();
    if (!m.native || !m.atRisk || m.preferences['autoDraft'] == false) return;
    autosave = Timer(const Duration(seconds: 2), () async {
      if (!mounted || !m.atRisk) return;
      if (busy) {
        scheduleDraft();
        return;
      }
      try {
        await m.saveDraft();
        if (mounted) setState(() {});
      } catch (e) {
        if (mounted) toast(context, '自动存草稿失败 · ${message(e)}');
      }
    });
  }

  @override
  void initState() {
    super.initState();
    ready = m.loadCatalog();
    final target = m;
    if (target.native) {
      target
          .loadPreferences()
          .then((_) {
            if (mounted && target == m) {
              darkMode.value = target.preferences['dark'] ?? false;
              refresh();
            }
          })
          .catchError((Object e) {
            if (mounted) toast(context, '偏好读取失败，已保留默认设置');
          });
    }
  }

  @override
  void dispose() {
    autosave?.cancel();
    scroll.dispose();
    super.dispose();
  }

  void refresh() {
    if (mounted) {
      setState(() {});
      scheduleDraft();
    }
  }

  void edit(void Function(Json) change) {
    if (!mounted) return;
    try {
      m.edit(change);
      refresh();
    } catch (e) {
      toast(context, message(e));
    }
  }

  Future<void> run(Future<void> Function() fn) async {
    if (busy) return;
    widget.lock(true);
    setState(() => busy = true);
    try {
      await fn();
    } catch (e) {
      if (mounted) toast(context, message(e));
    } finally {
      if (mounted) {
        widget.lock(false);
        setState(() => busy = false);
        scheduleDraft();
        if (prepared != null) {
          final request = prepared!;
          prepared = null;
          widget.onPrepared?.call(request);
        }
      }
    }
  }

  void section(int n) {
    if (scroll.hasClients) scroll.jumpTo(0);
    setState(() => m.section = n);
  }

  Future<bool> replace() async =>
      !m.atRisk ||
      await ask(
        context,
        '放弃未保存的编辑？',
        '「${m.title}」有尚未保存的改动。可先取消，保存草稿后再切换。',
        '放弃并继续',
      );

  Future<void> rename() async {
    final value = await prompt(
      context,
      '方案名称',
      m.title,
      note: '修改编队名称不会重命名已有的文件。',
    );
    if (value != null && mounted) {
      edit((d) {
        d['team'] ??= {
          'onFieldSvts': [null, null, null],
          'backupSvts': [null, null, null],
        };
        d['team']['name'] = value;
      });
    }
  }

  Future<void> open([Json? selection]) async {
    final item = selection ?? await pickProject(context, w);
    if (item == null || !mounted || !await replace()) return;
    await m.open(item['name']);
    if (mounted) section(0);
  }

  Future<void> drafts() async {
    final list = rows(
      (await (m.native ? m.tool('drafts') : w.call('drafts')))['drafts'],
    );
    if (!mounted) return;
    final id = await sheet<String>(
      context,
      '恢复草稿',
      (ctx, update) => Column(
        children: [
          if (list.isEmpty) const Blank('还没有保存的草稿'),
          for (final d in list)
            ListTile(
              enabled: d['error'] == null,
              title: Text(d['title'] ?? '草稿不可读'),
              subtitle: Text(
                '${d['sourceName'] ?? '新建'}  ·  ${d['savedAt'] ?? ''}',
              ),
              trailing: d['hash'] == null
                  ? const Icon(Icons.restore_rounded)
                  : IconButton(
                      tooltip: '删除草稿',
                      icon: const Icon(Icons.delete_outline),
                      onPressed: () async {
                        if (!await ask(
                          ctx,
                          '备份并删除草稿？',
                          '${d['title']} · ${d['savedAt']}',
                          '删除',
                        )) {
                          return;
                        }
                        try {
                          await m.tool('deleteDraft', {
                            'id': d['id'],
                            'hash': d['hash'],
                            'confirm': true,
                          });
                          if (m.draftId == d['id']) m.detachDraft();
                          if (ctx.mounted) update(() => list.remove(d));
                        } catch (e) {
                          if (ctx.mounted) {
                            await reportDialog(ctx, '删除失败', message(e));
                          }
                        }
                      },
                    ),
              onTap: () => Navigator.pop(ctx, d['id']),
            ),
        ],
      ),
    );
    if (id == null || !mounted || !await replace()) return;
    await m.restore(id);
    if (mounted) section(0);
  }

  Future<void> save({bool asNew = false}) async {
    final report = await m.validate();
    if (!mounted) return;
    section(2);
    if (report['valid'] != true) {
      toast(context, '请先修正检查结果中的错误');
      return;
    }
    final overwrite =
        !asNew && !m.generated && m.source != null && m.hash != null;
    final warnings = rows(report['issues']).length;
    final hint = warnings == 0 ? '校验通过。' : '有 $warnings 条提醒，请核对后保存。';
    String? name = m.source;
    if (overwrite) {
      if (!await ask(
        context,
        '更新原方案？',
        '$hint\n将更新 ${w.name} 中的 $name，自动备份旧文件。内容变化后需要重新核对原有资源额度。',
        '确认更新',
      )) {
        return;
      }
    } else {
      name = await prompt(
        context,
        '另存为新方案',
        m.title == '未命名方案' ? '' : m.title,
        note: '$hint\n输入文件名即可。同名文件不会被覆盖。',
        label: '另存为',
      );
      if (name == null) return;
    }
    await m.save(name!, overwrite: overwrite);
    if (mounted) toast(context, '已保存 ${m.source}');
  }

  Future<void> importPlan(String format) async {
    final chaldea = format == 'chaldea';
    final raw = await prompt(
      context,
      chaldea
          ? '导入 Chaldea 分享'
          : format == 'bbc'
          ? '导入 BBC 配置'
          : '导入方案 JSON',
      '',
      multiline: !chaldea,
      note: chaldea
          ? '输入分享 ID、官方分享链接或编码。读取分享可能联网。'
          : '粘贴完整的作业 JSON。请勿粘贴游戏登录数据。',
      label: '读取',
    );
    if (raw == null || !mounted || !await replace()) return;
    final value = chaldea
        ? (await (m.native
              ? m.tool('importSource', {'source': raw})
              : w.call('import_chaldea', {'source': raw})))['data']
        : format == 'bbc'
        ? (await w.call('import_bbc', {'config': jsonDecode(raw)}))['data']
        : jsonDecode(raw);
    if (value is! Json ||
        !(value.containsKey('team') ||
            value.containsKey('actions') ||
            value.containsKey('maaAdvancedStrategy'))) {
      throw const FormatException('这不是可读取的编队方案。');
    }
    if (m.native) {
      if (!mounted ||
          await reviewPlan(
                context,
                m,
                value,
                notes: value['_conversionWarnings'],
              ) ==
              null) {
        return;
      }
    }
    m.reset(value, imported: true);
    if (!chaldea) m.original = utf8.encode(raw);
    if (format == 'bbc') m.bbc = jsonDecode(raw);
    if (mounted) section(0);
  }

  Future<void> menu(String op) async {
    switch (op) {
      case 'theme':
        m.preferences['dark'] = darkMode.value = !darkMode.value;
        await m.persistPreferences();
      case 'autoDraft':
        m.preferences['autoDraft'] = m.preferences['autoDraft'] == false;
        await m.persistPreferences();
      case 'preferences':
        final options = copyJson(m.preferences);
        final ok = await sheet<bool>(
          context,
          '工坊偏好',
          (ctx, update) => stack([
            chooseField('卡面资源', options['cardRegion'] ?? 'JP', const {
              'JP': '日服',
              'CN': '国服',
            }, (v) => update(() => options['cardRegion'] = v)),
            chooseField(
              '活动区服',
              options['eventRegion'] ??
                  w.device['layer'].toString().toUpperCase(),
              const {'JP': '日服', 'CN': '国服'},
              (v) => update(() => options['eventRegion'] = v),
            ),
            chooseField(
              'AI 思考强度',
              options['thinking'] ?? '',
              const {
                '': '跟随 MXU',
                'disabled': '关闭',
                'low': '低',
                'high': '高',
                'max': '最高',
              },
              (v) => update(
                () => optional(options, 'thinking', v == '' ? null : v),
              ),
            ),
            toggle(
              '自动保存草稿',
              options['autoDraft'] != false,
              (v) => update(() => options['autoDraft'] = v),
            ),
            toggle(
              '深色外观',
              options['dark'] == true,
              (v) => update(() => options['dark'] = v),
            ),
            footer(ctx, '保存偏好', () => Navigator.pop(ctx, true)),
          ]),
        );
        if (ok == true) {
          m.preferences
            ..clear()
            ..addAll(options);
          darkMode.value = options['dark'] ?? false;
          await m.persistPreferences();
        }
      case 'summary':
        await sheet<void>(
          context,
          '作战总览',
          (_, _) => planSummary(m, m.document),
          width: 710,
        );
      case 'box':
        await boxManager(context, m);
      case 'lookup':
        await bondLookup(context, m);
      case 'vision':
        await vision(context, m);
      case 'policy':
        await policy(context, m);
      case 'audit':
        final result = await m.tool('audit', {'data': m.document});
        if (mounted) await reportDialog(context, '识别模板检查', result);
      case 'weekly':
        final step = await weekly(context, m);
        if (step == null || !mounted || !await replace() || !mounted) return;
        final saved = await farmTeam(context, m, step: step);
        if (saved != null && mounted) {
          if (saved['name'] == null) {
            prepared = saved;
            return;
          }
          await m.open(saved['name']);
          if (mounted) section(0);
        }
      case 'share':
      case 'offline':
      case 'original':
      case 'saveJson':
      case 'saveBbc':
      case 'install':
        await transfer(context, m, op);
      case 'common':
      case 'ai':
      case 'fileJson':
      case 'fileBbc':
      case 'pasteImage':
      case 'image':
        m.pendingOriginal = null;
        m.pendingBbc = null;
        final doc = await (op == 'common'
            ? commonTeams(context, m)
            : op == 'ai'
            ? aiTeams(context, m)
            : transfer(context, m, op));
        if (doc == null || !mounted || !await replace() || !mounted) return;
        m.reset(doc, imported: true);
        m.original = m.pendingOriginal;
        m.bbc = m.pendingBbc;
        m.pendingBbc = null;
        m.pendingOriginal = null;
        section(0);
      case 'new':
        if (await replace()) {
          m.reset(m.catalog!.defaults['newBattle']);
          if (mounted) section(0);
        }
      case 'open':
        await open();
      case 'saveAs':
        await save(asNew: true);
      case 'draft':
        await m.saveDraft();
        if (mounted) toast(context, '草稿已保存');
      case 'restore':
        await drafts();
      case 'tactics':
        await tactics(context, m, edit);
      case 'strategy':
        await strategy(context, m, edit);
      case 'rotation':
        await rotation(context, m, edit);
      case 'fill':
      case 'forecast':
        await bondPreview(context, m, op == 'fill', edit);
      case 'auto':
        if (!await replace() || !mounted) return;
        final request = await farmTeam(context, m);
        if (request != null && mounted) {
          if (request['name'] == null) {
            prepared = request;
            return;
          }
          await m.open(request['name']);
          if (mounted) section(0);
        }
      case 'raw':
        final text = await prompt(
          context,
          '编辑原始 JSON',
          const JsonEncoder.withIndent('  ').convert(m.document),
          note: '只应用到当前编辑内容。保存前仍会校验完整方案。',
          label: '应用',
          multiline: true,
        );
        if (text != null && mounted) {
          final data = jsonDecode(text);
          if (data is! Json || data.isEmpty) {
            throw const FormatException('方案必须是非空 JSON 对象');
          }
          edit(
            (d) => d
              ..clear()
              ..addAll(data),
          );
        }
      case 'copy':
      case 'export':
        final value = op == 'copy'
            ? m.document
            : (await m.exportBbc())['config'];
        if (value == null) throw const FormatException('没有可导出的内容');
        await Clipboard.setData(
          ClipboardData(
            text: const JsonEncoder.withIndent('  ').convert(value),
          ),
        );
        if (mounted) toast(context, '已复制到剪贴板');
      default:
        await importPlan(op);
    }
  }

  Widget checkPage() {
    final report = m.report;
    final issues = rows(report?['issues']);
    return Panel(
      Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  report == null
                      ? '尚未检查'
                      : report['valid'] == true
                      ? '方案校验通过'
                      : '需要修正',
                  style: heading,
                ),
              ),
              TextButton.icon(
                onPressed: () => run(m.validate),
                icon: const Icon(Icons.refresh_rounded),
                label: const Text('重新检查'),
              ),
            ],
          ),
          if (report != null) ...[
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                for (final (k, v) in [
                  ('servants', '从者'),
                  ('turns', '回合'),
                  ('skills', '技能'),
                  ('noblePhantasms', '宝具'),
                  ('orderChanges', '换人'),
                ])
                  Pill('$v  ${report['summary']?[k] ?? 0}', color: sea),
              ],
            ),
            gap,
            if (issues.isEmpty) Text('没有发现结构问题，执行前请核对编队与关卡。', style: caption),
            for (final row in issues)
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: Icon(
                  row['severity'] == 'error'
                      ? Icons.error_outline_rounded
                      : Icons.info_outline_rounded,
                  color: row['severity'] == 'error' ? bad : amber,
                ),
                title: Text(row['message'] ?? '', style: strong),
                subtitle: Text(row['path'] ?? '', style: caption),
                onTap: () {
                  if (row['slot'] is int) {
                    m.slot = (row['slot'] as int).clamp(0, 5);
                  }
                  section(row['actionIndex'] != null ? 1 : 0);
                },
              ),
          ],
          const Divider(height: 30),
          Wrap(
            spacing: 12,
            runSpacing: 6,
            children: [
              OutlinedButton.icon(
                onPressed: () => run(() => menu('draft')),
                icon: const Icon(Icons.note_add_outlined),
                label: const Text('保存草稿'),
              ),
              if (m.source != null && !m.dirty && report?['valid'] == true)
                FilledButton.icon(
                  onPressed: widget.onUse,
                  icon: const Icon(Icons.arrow_forward_rounded),
                  label: const Text('用于周回'),
                ),
            ],
          ),
        ],
      ),
    );
  }

  Widget top() {
    final title = Tile(
      tap: () => run(rename),
      padding: 6,
      child: Row(
        children: [
          Flexible(
            child: Text(
              m.title,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: heading,
            ),
          ),
          space,
          const Icon(Icons.edit_outlined, size: 16),
          space,
          if (m.dirty)
            Pill(m.atRisk ? '未保存' : '已存草稿', color: m.atRisk ? amber : sea),
        ],
      ),
    );
    final actions = Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        IconButton(
          tooltip: '撤销',
          onPressed: m.canUndo
              ? () {
                  m.undo();
                  refresh();
                }
              : null,
          icon: const Icon(Icons.undo_rounded),
        ),
        IconButton(
          tooltip: '重做',
          onPressed: m.canRedo
              ? () {
                  m.undo(redo: true);
                  refresh();
                }
              : null,
          icon: const Icon(Icons.redo_rounded),
        ),
        if (MediaQuery.sizeOf(context).width >= 760) ...[
          TextButton.icon(
            onPressed: () => run(() => menu('new')),
            icon: const Icon(Icons.add_rounded),
            label: const Text('新建'),
          ),
          TextButton.icon(
            onPressed: () => run(open),
            icon: const Icon(Icons.folder_open_rounded),
            label: const Text('打开方案'),
          ),
        ] else
          IconButton(
            tooltip: '打开方案',
            onPressed: () => run(open),
            icon: const Icon(Icons.folder_open_rounded),
          ),
        PopupMenuButton<String>(
          tooltip: '更多操作',
          onSelected: (s) => run(() => menu(s)),
          itemBuilder: (_) => [
            for (final (k, v) in [
              ('new', '新建方案'),
              ('theme', darkMode.value ? '切换浅色外观' : '切换深色外观'),
              ('saveAs', '另存为'),
              ('draft', '保存草稿'),
              ('restore', '恢复草稿'),
              if (m.native)
                (
                  'autoDraft',
                  m.preferences['autoDraft'] == false ? '开启自动草稿' : '关闭自动草稿',
                ),
              if (!m.native) ...[
                ('json', '导入 JSON'),
                ('bbc', '导入 BBC'),
                ('chaldea', '导入 Chaldea 分享'),
              ],
              ('copy', '复制方案 JSON'),
              ('export', '复制 BBC 配置'),
              ('raw', '编辑 JSON'),
            ])
              PopupMenuItem(value: k, child: Text(v)),
          ],
        ),
        const SizedBox(width: 4),
        FilledButton.icon(
          onPressed: () => run(save),
          style: FilledButton.styleFrom(
            minimumSize: const Size(78, 40),
            padding: const EdgeInsets.symmetric(horizontal: 14),
          ),
          label: const Text('保存'),
          icon: const Icon(Icons.save_outlined, size: 17),
        ),
      ],
    );
    return Panel(
      Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          LayoutBuilder(
            builder: (_, b) => b.maxWidth > 565
                ? Row(
                    children: [
                      Expanded(child: title),
                      actions,
                    ],
                  )
                : Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [title, actions],
                  ),
          ),
          const Divider(height: 16),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: [
                for (final (i, label) in ['编队配置', '回合逻辑', '检查方案'].indexed)
                  Tile(
                    tap: () {
                      section(i);
                      if (i == 2) run(m.validate);
                    },
                    selected: m.section == i,
                    padding: 10,
                    child: Row(
                      children: [
                        Icon(
                          [
                            Icons.groups_outlined,
                            Icons.layers_outlined,
                            Icons.fact_check_outlined,
                          ][i],
                          size: 18,
                          color: m.section == i ? sea : muted,
                        ),
                        const SizedBox(width: 6),
                        Text(
                          label,
                          style: strong.copyWith(
                            color: m.section == i ? sea : muted,
                          ),
                        ),
                      ],
                    ),
                  ),
              ],
            ),
          ),
        ],
      ),
      padding: 10,
    );
  }

  @override
  Widget build(BuildContext context) => CallbackShortcuts(
    bindings: {
      if (m.native)
        const SingleActivator(LogicalKeyboardKey.keyV, control: true): () =>
            run(() => menu('pasteImage')),
      const SingleActivator(LogicalKeyboardKey.keyZ, control: true): () {
        if (!busy) {
          m.undo();
          refresh();
        }
      },
      const SingleActivator(
        LogicalKeyboardKey.keyZ,
        control: true,
        shift: true,
      ): () {
        if (!busy) {
          m.undo(redo: true);
          refresh();
        }
      },
      const SingleActivator(LogicalKeyboardKey.keyS, control: true): () =>
          run(save),
      const SingleActivator(
        LogicalKeyboardKey.keyS,
        control: true,
        shift: true,
      ): () =>
          run(() => save(asNew: true)),
      const SingleActivator(LogicalKeyboardKey.keyO, control: true): () =>
          run(open),
    },
    child: Focus(
      autofocus: true,
      child: FutureBuilder<Catalog>(
        future: ready,
        builder: (context, snapshot) {
          if (snapshot.hasError) {
            return Center(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(message(snapshot.error!)),
                  gap,
                  FilledButton(
                    onPressed: () => setState(() => ready = m.loadCatalog()),
                    child: const Text('重试'),
                  ),
                ],
              ),
            );
          }
          if (!snapshot.hasData) {
            return const Center(child: CircularProgressIndicator());
          }
          return Column(
            children: [
              if (busy && ModalRoute.of(context)?.isCurrent == true)
                const LinearProgressIndicator(minHeight: 2),
              Expanded(
                child: AbsorbPointer(
                  absorbing: busy,
                  child: SingleChildScrollView(
                    controller: scroll,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        top(),
                        const SizedBox(height: 8),
                        Wrap(
                          spacing: 6,
                          runSpacing: 4,
                          children: [
                            if (m.native)
                              for (final (icon, title, items) in [
                                (
                                  Icons.ios_share_rounded,
                                  '导入与分享',
                                  {
                                    'image': '导入截图或一图流',
                                    'pasteImage': '粘贴图片',
                                    'offline': '复制离线方案',
                                    if (m.original != null)
                                      'original': '保存导入原文',
                                    'fileJson': '打开 JSON 文件',
                                    'fileBbc': '打开 BBC 文件',
                                    'chaldea': 'Chaldea 分享',
                                    'json': '粘贴 JSON',
                                    'bbc': '粘贴 BBC',
                                    'share': '导出一图流',
                                    'saveJson': '保存 JSON 文件',
                                    'saveBbc': '保存 BBC 文件',
                                  },
                                ),
                                (
                                  Icons.groups_outlined,
                                  '组队助手',
                                  {
                                    'common': '常用队伍',
                                    'ai': 'AI 组队助手',
                                    if (w.device['layer'] == 'cn')
                                      'auto': '自动配队',
                                    if (w.device['layer'] == 'cn') ...{
                                      'box': 'BOX 管理',
                                      'weekly': '周常路线',
                                    },
                                  },
                                ),
                                (
                                  Icons.favorite_border_rounded,
                                  '羁绊规划',
                                  const {
                                    'fill': '羁绊补位',
                                    'forecast': '羁绊预估',
                                    'rotation': '满绊换人',
                                    'lookup': '羁绊户口速查表',
                                  },
                                ),
                                (
                                  Icons.widgets_outlined,
                                  '工坊工具',
                                  const {
                                    'summary': '作战总览',
                                    'audit': '识别模板检查',
                                    'install': '助战礼装扩展',
                                    'vision': 'AI 视觉兜底',
                                    'policy': '本机资源额度',
                                    'preferences': '工坊偏好',
                                  },
                                ),
                              ])
                                PopupMenuButton<String>(
                                  tooltip: title,
                                  onSelected: (op) => run(() => menu(op)),
                                  itemBuilder: (_) => [
                                    for (final e in items.entries)
                                      PopupMenuItem(
                                        value: e.key,
                                        child: Text(e.value),
                                      ),
                                  ],
                                  child: Padding(
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: 8,
                                      vertical: 10,
                                    ),
                                    child: Row(
                                      mainAxisSize: MainAxisSize.min,
                                      children: [
                                        Icon(icon, size: 17, color: sea),
                                        const SizedBox(width: 5),
                                        Text(title, style: strong),
                                        Icon(
                                          Icons.expand_more,
                                          size: 16,
                                          color: muted,
                                        ),
                                      ],
                                    ),
                                  ),
                                ),
                            for (final (icon, k, v) in [
                              if (!m.native) ...[
                                if (w.device['layer'] == 'cn')
                                  (Icons.auto_awesome_outlined, 'auto', '自动配队'),
                                (Icons.favorite_border_rounded, 'fill', '羁绊补位'),
                                (Icons.trending_up_rounded, 'forecast', '羁绊预估'),
                                (Icons.swap_horiz_rounded, 'rotation', '满绊换人'),
                              ],
                              (Icons.tune_rounded, 'strategy', '补牌策略'),
                              (Icons.alt_route_rounded, 'tactics', '动态策略'),
                            ])
                              TextButton.icon(
                                onPressed: () => run(() => menu(k)),
                                icon: Icon(icon, size: 17),
                                label: Text(v),
                              ),
                          ],
                        ),
                        const SizedBox(height: 8),
                        if (m.generated) ...[
                          Text(
                            '此方案来自自动配队或周常调度。修改会影响原有验证结果，仅支持另存。',
                            style: TextStyle(color: amber),
                          ),
                          gap,
                        ],
                        if (m.section == 0)
                          PartyBoard(m, edit, refresh)
                        else if (m.section == 1)
                          TurnBoard(m, edit)
                        else
                          checkPage(),
                        if (m.section == 0 &&
                            m.source == null &&
                            !m.dirty &&
                            w.projects.isNotEmpty) ...[
                          gap,
                          Text('最近修改', style: heading),
                          const SizedBox(height: 8),
                          for (final item
                              in w.projects
                                  .where((e) => e['error'] == null)
                                  .take(3))
                            Tile(
                              tap: () => run(() => open(item)),
                              child: Row(
                                children: [
                                  Faces(w.api, item),
                                  space,
                                  Expanded(
                                    child: Text(
                                      titleOf(item),
                                      style: strong,
                                      overflow: TextOverflow.ellipsis,
                                    ),
                                  ),
                                  const Icon(Icons.chevron_right_rounded),
                                ],
                              ),
                            ),
                        ],
                        gap,
                      ],
                    ),
                  ),
                ),
              ),
            ],
          );
        },
      ),
    ),
  );
}
