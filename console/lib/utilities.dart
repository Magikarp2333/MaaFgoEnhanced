import 'package:flutter/foundation.dart' show mapEquals;
import 'package:material_ui/material_ui.dart';

import 'components.dart';
import 'library.dart';
import 'schema_form.dart';
import 'session.dart';
import 'tasks.dart';
import 'widgets.dart';
import 'workshop/fields.dart';
import 'workshop/model.dart';
import 'workshop/panels.dart';
import 'workshop/settings.dart';
import 'workshop/transfer.dart';

/// The editor and task center own operations that require a checked plan or
/// file version. They never appear as unrestricted RPC buttons.
const dedicatedRoutes = <String, String>{
  'preview_job': '任务中心',
  'start_job': '任务中心',
  'start': '任务中心',
  'status': '战斗监控',
  'stop': '任务中心',
  'pause': '任务中心',
  'resume': '任务中心',
  'instances': '任务中心',
  'enqueue_job': '任务中心',
  'cancel_queued': '调度队列',
  'queue_status': '调度队列',
  'projects': '方案库',
  'read_project': '方案库',
  'favorite': '方案库',
  'update_project': '编队工坊',
  'create_project': '编队工坊',
  'validate': '编队工坊',
  'drafts': '编队工坊',
  'save_draft': '编队工坊',
  'read_draft': '编队工坊',
  'export_bbc': '编队工坊',
  'import_bbc': '编队工坊',
  'import_chaldea': '编队工坊',
  'inventory': '个人 BOX',
  'autofill': '编队工坊',
  'bond_forecast': '编队工坊',
  'farm_weekly': '编队工坊',
  'farm_quest': '编队工坊',
  'farm_search': '编队工坊',
  'farm_cancel': '编队工坊',
  'farm_prepare': '编队工坊',
  'farm_status': '编队工坊',
  'job_history': '运行记录',
  'preview_recovery': '运行记录',
  'battle_state': '战斗监控',
  'capture_battle': '战斗监控',
  'estimate_damage': '战斗监控',
  'start_run': '预检授权队列',
};
const queryTools = {
  'search': '搜索图鉴与关卡',
  'get_servant': '从者资料',
  'get_equip': '概念礼装资料',
  'get_quest': '关卡与敌人',
  'get_team': '读取分享队伍',
  'search_teams': '队伍匹配',
  'lookup_bond': '羁绊礼装适用范围',
  'catalog': '离线图鉴',
  'lookup_fgo': 'FGO 资料索引',
  'training': '已登记练度',
  'bond_settings': '羁绊与库存状态',
  'status_templates': '状态模板目录',
  'inspect_tactics': '检查方案与额度',
};
const workshopTools = {
  'workshop_state': '会话草稿',
  'write_plan': '增量编排',
  'optimize_bond': '优化草稿羁绊',
  'compile_workshop': '编译并导入工坊',
  'reset_workshop': '清空会话草稿',
  'record_training': '登记从者练度',
};
const mxuTools = {
  'get_context': '授权标签与最近运行',
  'inspect_mxu_task': '查看任务目录',
  'plan_mxu_tasks': '生成 MXU 队列',
  'preview_run': '预检授权队列',
  'get_run': '查询 MXU 运行',
  'stop_run': '取消或停止 MXU 运行',
};
const helpTools = {
  'enhancement_guide': '增强功能指南',
  'search_maafgo_guide': '搜索项目指南',
  'capabilities': '当前实例能力',
};
const utilityNames = {
  ...queryTools,
  ...workshopTools,
  ...mxuTools,
  ...helpTools,
};
const toolLabels = {
  ...utilityNames,
  'preview_job': '检查任务',
  'start_job': '启动已检查任务',
  'start': '同关周回（兼容入口）',
  'status': '当前进度',
  'stop': '停止任务',
  'pause': '暂停',
  'resume': '继续',
  'instances': '查看实例',
  'enqueue_job': '确认排队',
  'cancel_queued': '取消排队',
  'queue_status': '调度状态',
  'projects': '方案列表',
  'read_project': '读取方案',
  'favorite': '收藏方案',
  'update_project': '更新方案',
  'create_project': '另存为',
  'validate': '检查方案',
  'drafts': '草稿列表',
  'save_draft': '保存草稿',
  'read_draft': '恢复草稿',
  'export_bbc': '导出 BBC',
  'import_bbc': '导入 BBC',
  'import_chaldea': '导入 Chaldea',
  'inventory': '库存浏览',
  'autofill': '羁绊补位',
  'bond_forecast': '羁绊预估',
  'farm_weekly': '周常路线',
  'farm_quest': '关卡核对',
  'farm_search': '自动配队',
  'farm_cancel': '取消搜索',
  'farm_prepare': '另存验证队伍',
  'farm_status': '试算进度',
  'job_history': '运行历史',
  'preview_recovery': '中断恢复',
  'battle_state': '战斗快照',
  'capture_battle': '单帧识别',
  'estimate_damage': '伤害预估',
  'start_run': '申请运行已预检的队列',
};

Json formForTool(Json tool) {
  final form = copyJson(tool['inputSchema']);
  (form['properties'] as Json?)?.remove('instance');
  (form['required'] as List?)?.remove('instance');
  return form;
}

Future<void> teamSettings(BuildContext context, WorkshopModel book) async {
  final info = await book.tool('teamConnection');
  if (!context.mounted) return;
  String address = info['endpoint'] ?? '',
      model = info['model'] ?? '',
      level = info['thinking'] ?? 'low',
      key = '';
  try {
    await panel<void>(
      context,
      'AI 组队连接',
      (ctx, update, run) => stack([
        Text(
          info['session'] == true
              ? '当前使用本次会话的连接'
              : info['configured'] == true
              ? '当前使用 MXU 配置'
              : '尚未配置模型',
          style: strong,
        ),
        Text(
          '可沿用 MXU 配置，或在这里为当前实例临时指定兼容接口。临时密钥只在本地服务内存中保留，关闭服务后失效。填写连接不会发送对话。',
          style: caption,
        ),
        line('HTTPS 接口地址', address, (v) => address = v.trim()),
        line('模型名称', model, (v) => model = v.trim()),
        TextField(
          obscureText: true,
          enableSuggestions: false,
          autocorrect: false,
          decoration: const InputDecoration(labelText: '本次会话的 API 密钥'),
          onChanged: (v) => key = v,
        ),
        chooseField('思考强度', level, const {
          'disabled': '关闭',
          'low': '低',
          'high': '高',
          'max': '最高',
        }, (v) => update(() => level = v)),
        footer(
          ctx,
          '应用到本次会话',
          () => run(() async {
            if (key.trim().isEmpty) {
              throw const FormatException('请输入本次会话的密钥，现有密钥不会自动用于其他地址');
            }
            await book.tool('teamConnection', {
              'endpoint': address,
              'model': model,
              'key': key,
              'thinking': level,
            });
            if (ctx.mounted) Navigator.pop(ctx);
          }),
          extra: info['session'] != true
              ? null
              : action(
                  '恢复 MXU 设置',
                  () => run(() async {
                    await book.tool('teamConnection', {'clear': true});
                    if (ctx.mounted) Navigator.pop(ctx);
                  }),
                ),
        ),
      ]),
      width: 540,
    );
  } finally {
    key = '';
  }
}

class Utilities extends StatefulWidget {
  const Utilities(
    this.workspace,
    this.book, {
    required this.connections,
    this.updatePanel,
    required this.importPlan,
    required this.navigate,
    super.key,
  });
  final Workspace workspace;
  final WorkshopModel book;
  final VoidCallback? connections;
  final Widget? updatePanel;
  final Future<void> Function(Json) importPlan;
  final ValueChanged<String> navigate;
  @override
  State<Utilities> createState() => _UtilitiesState();
}

class _UtilitiesState extends State<Utilities> {
  Workspace get w => widget.workspace;
  WorkshopModel get book => widget.book;
  int tab = 0;
  bool busy = false;
  String filter = '';
  String? runId;
  Future<void> run(Future<void> Function() fn) async {
    if (busy) return;
    setState(() => busy = true);
    try {
      await fn();
    } catch (e) {
      if (mounted) await reportDialog(context, '操作未完成', message(e));
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> showResult(String name, Json result) async {
    final v = Map<String, dynamic>.of(result)..remove('instance');
    final data = v['markdown'] ?? v['value'] ?? v;
    final draft = v['import']?['text'];
    final blockedEditor =
        name == 'preview_run' &&
        rows(v['summaries']).any(
          (t) =>
              [
                t['task'],
                t['label'],
                t['name'],
              ].any((s) => s.toString().contains('打开编队与战斗编辑器')) &&
              t['options']?['编队编辑器操作'] != 'stop',
        );
    final review =
        !blockedEditor &&
        name == 'preview_run' &&
        v['canStart'] == true &&
        v['planId'] is String;
    final next = await sheet<String>(
      context,
      toolLabels[name] ?? name,
      (ctx, _) => stack([
        if (v['message'] is String) Text(v['message'], style: strong),
        if (blockedEditor)
          Text('此队列包含旧版编辑器，请直接使用左侧编队工坊。', style: TextStyle(color: amber)),
        if (review) ...[
          Text('请核对标签、执行顺序、默认参数与资源消耗。', style: TextStyle(color: amber)),
          for (final item in rows(v['summaries'])) ...[
            Text(
              item['label'] ?? item['name'] ?? item['task'] ?? '任务',
              style: strong,
            ),
            if (item['riskLabels'] is List)
              Text(
                item['riskLabels'].join(' · '),
                style: TextStyle(color: amber),
              ),
            reportView(item),
          ],
        ],
        if (v['summaries'] is List && review)
          reportView({...v}..remove('summaries'))
        else
          reportView(data),
        if (draft is String) action('复制队列配置', () => copyText(ctx, draft)),
        if (name == 'compile_workshop' && v['data'] is Json)
          action('在工坊中核对', () => Navigator.pop(ctx, 'import')),
        if (review) action('申请运行此预检计划', () => Navigator.pop(ctx, 'run')),
        if (name == 'get_run' && runId != null)
          action('刷新运行状态', () => Navigator.pop(ctx, 'refresh')),
      ]),
      width: 750,
    );
    if (!mounted) return;
    if (next == 'import') {
      await book.loadCatalog();
      if (!mounted) return;
      final plan = await reviewPlan(
        context,
        book,
        v['data'],
        notes: v['warnings'],
      );
      if (plan != null && mounted) await widget.importPlan(plan);
    } else if (next == 'run' && review) {
      if (!await ask(
            context,
            '确认向 MXU 发出运行请求？',
            '将执行刚才预检的任务。可能消耗 AP、道具或其他资源。MXU 若要求本机确认，请在对应标签中核对。',
            '确认申请运行',
          ) ||
          !mounted) {
        return;
      }
      final response = await w.call('start_run', {
        'plan_id': v['planId'],
        'request_id': requestId(),
      });
      runId = response['runId'];
      if (mounted) await showResult('start_run', response);
    } else if (next == 'refresh' && runId != null) {
      final r = await w.call('get_run', {'run_id': runId});
      if (mounted) await showResult('get_run', r);
    }
  }

  Future<void> openTool(String name) async {
    if (name == 'start_run') name = 'preview_run';
    if (dedicatedRoutes.containsKey(name)) {
      widget.navigate(dedicatedRoutes[name]!);
      return;
    }
    final definition = w.directory[name];
    if (definition == null) throw const FormatException('当前服务没有声明此工具，请刷新任务目录。');
    final schema = formForTool(definition);
    final id = 'tool-$name';
    final initial = w.forms[id] ?? initialValues(schema);
    if (name == 'inspect_tactics') {
      final file = await pickProject(
        context,
        w,
        purpose: '战术检查',
        initial: initial,
      );
      if (!mounted || file == null) return;
      initial.addAll({'name': file['name'], 'hash': file['hash']});
    }
    if (name == 'inspect_mxu_task') initial['instance_id'] ??= 'native';
    if (name == 'inspect_mxu_task' && initial['instance_id'] == '') {
      initial['instance_id'] = 'native';
    }
    if (['get_run', 'stop_run'].contains(name) && runId != null) {
      initial['run_id'] = runId;
    }
    final hasArgs = (schema['properties'] as Json).isNotEmpty;
    final writing = definition['annotations']?['readOnlyHint'] != true;
    final args = hasArgs
        ? await schemaDialog(
            context,
            toolLabels[name] ?? name,
            schema,
            initial,
            note: definition['description'],
            submit: name == 'preview_run'
                ? '预检'
                : writing
                ? '下一步'
                : '查询',
          )
        : <String, dynamic>{};
    if (args == null || !mounted) return;
    if (name == 'preview_run' &&
        rows(args['tasks']).any(
          (t) =>
              t['name'] == '打开编队与战斗编辑器' && t['options']?['编队编辑器操作'] != 'stop',
        )) {
      throw const FormatException('打开编辑器请直接使用左侧的编队工坊。');
    }
    if (writing) {
      final ok = await sheet<bool>(
        context,
        '确认${toolLabels[name] ?? name}',
        (ctx, _) => stack([
          Text('${w.name}  ·  ${region(w.device)}', style: strong),
          Text(definition['description'] ?? '请确认以下操作。'),
          if (args.isNotEmpty) reportView(args),
          footer(ctx, '确认操作', () => Navigator.pop(ctx, true)),
        ]),
      );
      if (ok != true || !mounted) return;
    }
    if (!writing && name != 'preview_run') w.forms[id] = copyJson(args);
    final r = await w.call(name, args);
    if (name == 'get_run') runId = args['run_id'];
    if (mounted) await showResult(name, r);
  }

  Future<void> fusion() async {
    final props =
        w.directory['preview_job']?['inputSchema']?['properties']?['fusion']?['properties']
            as Json? ??
        {};
    final defaults = w.runtime['native']?['fusionDefaults'] as Json? ?? {};
    const draftKey = 'fusion';
    final scope = w.draftScope;
    final saved = w.transientForms[draftKey];
    final local = Map<String, dynamic>.of(saved ?? w.fusion);
    local.removeWhere((key, _) => !props.containsKey(key));
    final accepted = await sheet<bool>(
      context,
      '识别融合',
      (ctx, update) => stack([
        Text('应用于当前实例之后预检的原生任务，关闭控制台后恢复后端默认值。', style: caption),
        if (saved != null) Text('已恢复暂存，尚未应用。点「取消」可放弃暂存。', style: caption),
        for (final key in props.keys)
          if (w.device['layer'] == 'cn' || !['cards', 'np'].contains(key))
            chooseField<int>(
              const {'np': '宝具融合', 'cards': '普通卡融合', 'equip': '礼装融合'}[key] ??
                  key,
              local[key] == null
                  ? -1
                  : local[key]
                  ? 1
                  : 0,
              {
                -1:
                    '跟随默认${defaults[key] == null
                        ? ''
                        : defaults[key]
                        ? '（开启）'
                        : '（关闭）'}',
                0: '关闭',
                1: '开启',
              },
              (v) => update(() => optional(local, key, v < 0 ? null : v == 1)),
            ),
        footer(
          ctx,
          '应用',
          () => Navigator.pop(ctx, true),
          onCancel: () => Navigator.pop(ctx, false),
        ),
      ]),
    );
    if (!mounted || scope != w.draftScope) return;
    if (accepted == null && !mapEquals(local, w.fusion)) {
      w.transientForms[draftKey] = local;
    } else {
      w.transientForms.remove(draftKey);
    }
    if (accepted == true) {
      w.fusion
        ..clear()
        ..addAll(local);
    }
  }

  Widget sectionRow(
    String title,
    IconData icon,
    String note,
    VoidCallback? tap,
  ) => ListTile(
    contentPadding: const EdgeInsets.symmetric(vertical: 3, horizontal: 3),
    leading: Icon(icon, color: sea),
    title: Text(title, style: strong),
    subtitle: Text(note, style: caption),
    trailing: const Icon(Icons.chevron_right_rounded),
    onTap: tap,
  );
  Widget settings() => ListView(
    children: [
      if (widget.updatePanel != null) ...[widget.updatePanel!, gap],
      Panel(
        stack([
          Text('连接与运行', style: heading),
          sectionRow(
            '实例与连接设置',
            Icons.devices_rounded,
            widget.connections == null
                ? '任务运行时暂不能修改连接'
                : '管理区服、模拟器、截图和输入方式、并发数',
            widget.connections,
          ),
          if (book.native)
            sectionRow(
              'Chaldea 与 Laplace',
              Icons.download_for_offline_outlined,
              '下载并编译 Chaldea 官方源码，用于自动配队和战斗回放',
              () => showComponents(context, book),
            ),
          sectionRow(
            '识别融合',
            Icons.center_focus_strong_rounded,
            w.transientForms.containsKey('fusion')
                ? '有未应用的暂存'
                : w.fusion.isEmpty
                ? '跟随后端默认设置'
                : '已调整 ${w.fusion.length} 项',
            () => run(fusion),
          ),
          sectionRow(
            'AI 组队连接',
            Icons.auto_awesome_outlined,
            '沿用 MXU 设置或设置临时模型连接',
            () => run(() => teamSettings(context, book)),
          ),
          sectionRow(
            'AI 视觉兜底',
            Icons.visibility_outlined,
            '管理图像传输、置信度与调用上限',
            () => run(() => vision(context, book)),
          ),
        ]),
      ),
      gap,
      Panel(
        stack([
          Text('界面与工坊', style: heading),
          toggle(
            '深色外观',
            darkMode.value,
            (v) => run(() async {
              await book.loadPreferences();
              book.preferences['dark'] = v;
              darkMode.value = v;
              await book.persistPreferences();
            }),
          ),
          toggle(
            '自动保存工坊草稿',
            book.preferences['autoDraft'] != false,
            (v) => run(() async {
              await book.loadPreferences();
              book.preferences['autoDraft'] = v;
              await book.persistPreferences();
            }),
          ),
          flow([
            for (final e in helpTools.entries)
              action(e.value, () => run(() => openTool(e.key))),
          ]),
        ]),
      ),
    ],
  );

  @override
  Widget build(BuildContext context) {
    const tabs = ['通用设置', '资料查询', '工坊工具', 'MXU 联动', '功能索引'];
    final keys = switch (tab) {
      1 => queryTools.keys,
      2 => workshopTools.keys,
      3 => mxuTools.keys,
      _ => w.directory.keys,
    };
    final found = keys
        .where(
          (k) =>
              '${toolLabels[k] ?? k} $k ${w.directory[k]?['description'] ?? ''}'
                  .toLowerCase()
                  .contains(filter),
        )
        .toList();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: Row(
            children: [
              for (final (i, title) in tabs.indexed)
                Padding(
                  padding: const EdgeInsets.only(right: 6),
                  child: ChoiceChip(
                    showCheckmark: false,
                    label: Text(title),
                    selected: i == tab,
                    onSelected: (_) => setState(() {
                      tab = i;
                      filter = '';
                    }),
                  ),
                ),
            ],
          ),
        ),
        gap,
        if (busy && ModalRoute.of(context)?.isCurrent == true)
          const LinearProgressIndicator(),
        if (tab != 0) ...[
          if (tab == 2) Text('这里的会话草稿独立于当前工坊，编译并核对后才会导入。', style: caption),
          if (tab == 3) Text('项目任务可直接在任务中心编排。MXU 标签运行需要桌面配对。', style: caption),
          if (tab == 4)
            Text(
              '本地服务已注册 ${w.directory.length} 项工具，点击进入对应页面或配置参数。',
              style: caption,
            ),
          const SizedBox(height: 8),
          KeyedSubtree(
            key: ValueKey(tab),
            child: FilterField(
              '搜索功能或参数说明',
              (s) => setState(() => filter = s.toLowerCase().trim()),
            ),
          ),
          const SizedBox(height: 8),
        ],
        Expanded(
          child: AbsorbPointer(
            absorbing: busy,
            child: tab == 0
                ? settings()
                : found.isEmpty
                ? const Blank('没有匹配的功能')
                : ListView.separated(
                    key: ValueKey(tab),
                    itemCount: found.length,
                    separatorBuilder: (_, _) => const SizedBox(height: 8),
                    itemBuilder: (_, i) {
                      final k = found[i];
                      return Tile(
                        tap: () => run(() => openTool(k)),
                        color: surface,
                        border: true,
                        child: Row(
                          children: [
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(toolLabels[k] ?? k, style: strong),
                                  const SizedBox(height: 3),
                                  Text(
                                    w.directory[k]?['description'] ?? k,
                                    style: caption,
                                    maxLines: 2,
                                    overflow: TextOverflow.ellipsis,
                                  ),
                                ],
                              ),
                            ),
                            if (dedicatedRoutes.containsKey(k) &&
                                MediaQuery.sizeOf(context).width > 600)
                              Pill(dedicatedRoutes[k]!, color: sea),
                            const Icon(Icons.chevron_right_rounded),
                          ],
                        ),
                      );
                    },
                  ),
          ),
        ),
      ],
    );
  }
}
