import 'dart:convert';

import 'package:material_ui/material_ui.dart';

import 'library.dart';
import 'schema_form.dart';
import 'session.dart';
import 'tasks.dart';
import 'widgets.dart';
import 'workshop/fields.dart';
import 'workshop/model.dart';
import 'workshop/panels.dart';

typedef PreviewJob = Future<void> Function(Json request);
const _quickKeys = {
  'battle': {'count', 'automatic', 'useCurrentTeam'},
  'inventory': {'importScope'},
  'weekly': {'count', 'maxAP', 'rotation'},
  'farm_rotate': {'count', 'questId', 'maxAP', 'rotation'},
  'story': {'count', 'bondHandling'},
  'strengthening': {'count', 'bondHandling'},
};
const jobIcons = {
  'battle': Icons.repeat_rounded,
  'formation': Icons.groups_outlined,
  'inventory': Icons.document_scanner_outlined,
  'story': Icons.auto_stories_outlined,
  'strengthening': Icons.auto_awesome_outlined,
  'farm_rotate': Icons.favorite_border,
  'weekly': Icons.calendar_month_outlined,
  'tower': Icons.apartment_rounded,
  'ooku': Icons.route_outlined,
  'chocolate': Icons.redeem_outlined,
  'mine': Icons.construction_rounded,
  'project': Icons.playlist_add_check_rounded,
};

class JobDirectory {
  JobDirectory(this.workspace);
  final Workspace workspace;
  Json get props =>
      workspace.directory['preview_job']?['inputSchema']?['properties'] ?? {};
  Json get options => props['options'] ?? {};
  Json get definitions => options['properties'] ?? {};
  Json get forms => options['x-job-forms'] ?? {};
  Json get jobs =>
      workspace.runtime['native']?['jobs'] ?? workspace.device['jobs'] ?? {};
  Json definition(String kind) => forms[kind] ?? {};
  bool get cn => workspace.device['layer'] == 'cn';
  String label(String kind) =>
      definition(kind)['title'] ??
      Task.values.where((t) => t.kind == kind).firstOrNull?.label ??
      kind;
  String description(String kind) =>
      (jobs[kind] ?? definition(kind)['description'] ?? kind)
          .toString()
          .replaceAll('validation.steps', '执行步骤');
  List<String> get kinds => {
    ...List<String>.from(props['kind']?['enum'] ?? []),
    ...jobs.keys,
  }.where((k) => cn || definition(k)['cn'] != true).toList();

  /// A backend can add a scoped field to x-job-forms, or publish an
  /// unscoped option. Unscoped fields stay optional until explicitly chosen.
  Json schema(
    String kind, {
    bool quick = false,
    String? scanMode,
    bool oneClick = false,
    Json values = const {},
  }) {
    final meta = definition(kind);
    final grouped = {
      for (final row in forms.values) ...List<String>.from(row['fields'] ?? []),
    };
    final scoped = List<String>.from(meta['fields'] ?? []);
    final names = <String>{
      ...scoped,
      for (final k in definitions.keys)
        if (!grouped.contains(k)) k,
    }..removeAll(['tasks', 'confirmRisks', 'limits']);
    if (quick) names.removeAll(_quickKeys[kind] ?? {});
    if (kind == 'inventory') {
      if (scanMode != 'stage') {
        names.removeAll(['boxStage', 'pageLimit', 'detailLimit']);
      }
      if (scanMode != 'library') names.removeAll(['scope', 'bondOnly']);
      if (scanMode != 'import') names.remove('importScope');
    }
    if (kind == 'inventory' &&
        scanMode == 'library' &&
        values['scope'] == 'servants') {
      names.remove('bondOnly');
    }
    if (kind == 'inventory' && scanMode == 'stage') {
      final stage = values['boxStage'] ?? 'bind';
      if (!const {'details', 'full', 'repair', 'resume'}.contains(stage)) {
        names.remove('detailLimit');
      }
      if (const {
        'levels',
        'equips',
        'details',
        'full',
        'repair',
        'resume',
        'bind',
        'bind_legacy',
      }.contains(stage)) {
        names.remove('pageLimit');
      }
    }
    if (kind == 'weekly' && values['weeklyStrategy'] != 'laplace') {
      names.remove('jpEnemyHashes');
    }
    if (kind == 'mine') {
      names.remove('oneClick');
      if (oneClick) names.removeAll(['items', 'bonuses', 'probe', 'resets']);
    }
    if (!cn) names.removeAll(['spectrumAlpha', 'maxStormPods']);
    const defaults = <String, dynamic>{
      'limit': 1,
      'count': 1,
      'maxAP': 40,
      'stopOnBondMax': true,
      'rotation': 'reserve',
      'bondHandling': 'check',
      'autoEquip': true,
      'substituteSupport': false,
      'importScope': 'main',
      'boxStage': 'bind',
      'scope': 'both',
      'side': 'female',
      'skip': false,
      'ten': false,
      'offline': false,
      'weeklyStrategy': 'native',
    };
    final required = List<String>.from(meta['required'] ?? [])
        .where(names.contains)
        .toList();
    final fields = <String, dynamic>{};
    for (final key in names) {
      final base = definitions[key] as Json?;
      if (base == null) continue;
      final withDefault = scoped.contains(key) && defaults.containsKey(key);
      fields[key] = <String, dynamic>{
        ...base,
        if (withDefault && !base.containsKey('default'))
          'default': defaults[key],
      };
      if (withDefault && !required.contains(key)) {
        required.add(key);
      }
    }
    return {
      'type': 'object',
      'properties': fields,
      'required': required,
      'additionalProperties': false,
    };
  }
}

Json safeLimits() => {
  'refills': <String, int>{},
  'flameLimits': <String, int>{},
  'seals': 0,
  'disableRecovery': true,
};

Json jobRequest(Workspace w, String kind, Json options, {Json? project}) {
  final dir = JobDirectory(w);
  if (!dir.kinds.contains(kind)) throw const FormatException('当前实例没有此任务');
  if (dir.definition(kind)['project'] == 'required' && project == null) {
    throw const FormatException('请先选择方案');
  }
  if (project != null &&
      (project['hash'] == null || project['error'] != null)) {
    throw const FormatException('请重新选择可用方案');
  }
  final opts = copyJson(options);
  if (kind == 'battle') {
    opts['limits'] = w.limitsFor(project) ?? safeLimits();
    opts['stopOnBondMax'] ??= true;
    if (opts['useCurrentTeam'] == true && opts['automatic'] == true) {
      throw const FormatException('沿用当前队伍时请关闭自动编队');
    }
  }
  return {
    'kind': kind,
    if (project != null) ...{'name': project['name'], 'hash': project['hash']},
    'options': opts,
  };
}

Future<Json?> configureJob(
  BuildContext context,
  Workspace w,
  String kind, {
  bool quick = false,
}) async {
  final dir = JobDirectory(w), meta = dir.definition(kind);
  final key = w.formKey(kind, quick: quick, project: w.selected);
  final stored = w.forms[key] ?? <String, dynamic>{};
  String scan = stored.containsKey('boxStage')
      ? 'stage'
      : stored.containsKey('scope') || !dir.cn
      ? 'library'
      : 'import';
  bool oneClick = stored['oneClick'] == true;
  Json? project = meta['project'] == 'required' ? w.selected : null;
  int revision = 0;
  Json schema([Json values = const {}]) => dir.schema(
    kind,
    quick: quick,
    scanMode: scan,
    oneClick: oneClick,
    values: values,
  );
  Json fields = schema(stored);
  Json data = {...initialValues(fields), ...copyJson(stored)}
    ..removeWhere((k, _) => !fields['properties'].containsKey(k));
  if (!quick && kind == 'battle') {
    data['automatic'] ??= false;
    data['useCurrentTeam'] ??= false;
  }
  void reset({bool retain = false}) {
    fields = retain ? schema(data) : schema();
    final props = fields['properties'] as Json;
    data = {
      ...initialValues(fields),
      if (retain)
        for (final e in data.entries)
          if (props.containsKey(e.key)) e.key: e.value,
    };
    if (!quick && kind == 'battle') {
      data['automatic'] ??= false;
      data['useCurrentTeam'] ??= false;
    }
    revision++;
  }

  String? problem;
  return sheet<Json>(
    context,
    quick ? '${dir.label(kind)} · 更多参数' : dir.label(kind),
    (ctx, update) => stack([
      if (dir.jobs[kind] is String) Text(dir.description(kind), style: caption),
      if (!quick && meta['project'] != null)
        flow([
          action(
            project == null
                ? meta['project'] == 'required'
                      ? '选择方案'
                      : '选用方案（可选）'
                : titleOf(project!),
            () async {
              final p = await pickProject(ctx, w);
              if (p != null && ctx.mounted) {
                update(() {
                  if (meta['project'] == 'required' &&
                      (project?['name'] != p['name'] ||
                          project?['hash'] != p['hash'])) {
                    reset();
                    data.addAll(
                      copyJson(w.forms[w.formKey(kind, project: p)] ?? {}),
                    );
                  }
                  project = p;
                });
              }
            },
            icon: Icons.folder_open_rounded,
          ),
          if (project != null && meta['project'] == 'optional')
            action('取消选用', () => update(() => project = null)),
        ]),
      if (kind == 'battle')
        Text(
          w.limitsFor(quick ? w.selected : project) == null
              ? '默认仅用自然 AP。可在「资源管理」为当前方案单独指定本次额度。'
              : '已指定资源额度，请在预检中核对实际上限。',
          style: TextStyle(color: amber),
        ),
      if (kind == 'inventory' && !quick)
        chooseField(
          '扫描模式',
          scan,
          {
            if (dir.cn) ...{'import': '国服终端数据导入', 'stage': '指定页面练度扫描'},
            'library': '构建持有库',
          },
          (v) => update(() {
            scan = v;
            reset();
          }),
        ),
      if (kind == 'mine') ...[
        toggle(
          '一键领取',
          oneClick,
          (b) => update(() {
            oneClick = b;
            reset(retain: true);
          }),
        ),
        if (!oneClick)
          Text('填写素材或加成的本地模板名，多个用逗号分隔。预检会列出缺少的图片。', style: caption),
      ],
      if (kind == 'farm_rotate') Text('不指定关卡小节时，自动使用可重复挑战的小节。', style: caption),
      if (fields['properties']['maxStormPods'] != null)
        Text('冠位关卡如需强制消耗风暴罐，请填写本次上限。默认 0，自动使用风暴罐和茶壶保持关闭。', style: caption),
      if (kind == 'chocolate')
        Text('十连模式下一批会兑换十次，请核对批数。', style: TextStyle(color: amber)),
      if (kind == 'inventory' && scan == 'stage')
        Text('分页和详情上限仅在对应阶段有效，0 表示不限制。', style: caption),
      SchemaFields(
        fields,
        data,
        () => update(() {
          if (kind == 'inventory' || kind == 'weekly') {
            fields = schema(data);
            data.removeWhere((k, _) => !fields['properties'].containsKey(k));
          }
          problem = null;
        }),
        key: ValueKey(revision),
      ),
      if (quick && (fields['properties'] as Json).isEmpty)
        Text('该任务当前没有其他任务参数。融合识别可在系统设置中调整。', style: caption),
      if (problem != null) Text(problem!, style: TextStyle(color: bad)),
      footer(
        ctx,
        quick ? '应用参数' : '预检任务',
        () {
          try {
            checkInput(fields, data);
            final options = {...data, if (kind == 'mine') 'oneClick': oneClick};
            if (options['maxStormPods'] == 0) options.remove('maxStormPods');
            if (kind == 'mine' &&
                !oneClick &&
                (options['items'] as List? ?? []).isEmpty &&
                (options['bonuses'] as List? ?? []).isEmpty) {
              throw const FormatException('请指定素材或加成图标，或选择一键领取');
            }
            final result = quick
                ? options
                : jobRequest(w, kind, options, project: project);
            w.forms[w.formKey(kind, quick: quick, project: project)] = copyJson(
              options,
            );
            Navigator.pop(ctx, result);
          } catch (e) {
            update(() => problem = message(e));
          }
        },
        extra: TextButton(
          onPressed: () => update(() {
            problem = null;
            oneClick = false;
            reset();
          }),
          child: const Text('恢复默认'),
        ),
      ),
    ]),
    width: 610,
  );
}

class NativeJobs extends StatefulWidget {
  const NativeJobs(this.workspace, this.preview, this.projects, {super.key});
  final Workspace workspace;
  final PreviewJob preview;
  final VoidCallback projects;
  @override
  State<NativeJobs> createState() => _NativeJobsState();
}

class _NativeJobsState extends State<NativeJobs> {
  String q = '';
  @override
  Widget build(BuildContext context) {
    final w = widget.workspace, dir = JobDirectory(w);
    final available = dir.kinds
        .where(
          (k) => '${dir.label(k)} $k ${dir.jobs[k] ?? ''}'
              .toLowerCase()
              .contains(q),
        )
        .toList();
    const events = {'mine', 'tower', 'chocolate', 'ooku'};
    available.sort(
      (a, b) =>
          (events.contains(a) ? 0 : 1).compareTo(events.contains(b) ? 0 : 1),
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        FilterField(
          '搜索活动、任务名称或说明',
          (v) => setState(() => q = v.trim().toLowerCase()),
        ),
        gap,
        Expanded(
          child: available.isEmpty
              ? Blank(dir.kinds.isEmpty ? '未读取到当前实例的任务定义，请刷新。' : '没有匹配的任务')
              : LayoutBuilder(
                  builder: (_, b) {
                    final count = b.maxWidth > 1040
                        ? 3
                        : b.maxWidth > 682
                        ? 2
                        : 1;
                    return GridView.builder(
                      itemCount: available.length,
                      gridDelegate: SliverGridDelegateWithFixedCrossAxisCount(
                        crossAxisCount: count,
                        mainAxisExtent: 142,
                        mainAxisSpacing: 10,
                        crossAxisSpacing: 10,
                      ),
                      itemBuilder: (ctx, i) {
                        final k = available[i];
                        return Tile(
                          color: surface,
                          border: true,
                          padding: 16,
                          tap: () async {
                            if (k == 'project') {
                              widget.projects();
                              return;
                            }
                            final result = await configureJob(context, w, k);
                            if (result != null && mounted) {
                              await widget.preview(result);
                            }
                          },
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                children: [
                                  Icon(
                                    jobIcons[k] ?? Icons.extension_outlined,
                                    color: sea,
                                  ),
                                  space,
                                  Expanded(
                                    child: Text(
                                      dir.label(k),
                                      style: strong,
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                    ),
                                  ),
                                  if (events.contains(k))
                                    Pill('活动', color: amber),
                                  const Icon(Icons.chevron_right_rounded),
                                ],
                              ),
                              const SizedBox(height: 9),
                              Expanded(
                                child: Text(
                                  dir.description(k),
                                  style: caption,
                                  maxLines: 4,
                                  overflow: TextOverflow.ellipsis,
                                ),
                              ),
                            ],
                          ),
                        );
                      },
                    );
                  },
                ),
        ),
      ],
    );
  }
}

class QueuePanel extends StatefulWidget {
  const QueuePanel(this.workspace, this.refresh, {super.key});
  final Workspace workspace;
  final Future<void> Function() refresh;
  @override
  State<QueuePanel> createState() => _QueuePanelState();
}

class _QueuePanelState extends State<QueuePanel> {
  late Future<Json> result = load();
  Future<Json> load() => widget.workspace.api.call('queue_status', {});
  void refresh() => setState(() => result = load());
  @override
  Widget build(BuildContext context) => FutureBuilder<Json>(
    future: result,
    builder: (ctx, snapshot) {
      final data = snapshot.data;
      if (snapshot.connectionState == ConnectionState.waiting) {
        return const Center(child: CircularProgressIndicator());
      }
      return ListView(
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  '调度队列   ·   并发上限 ${data?['maxParallel'] ?? '—'}',
                  style: heading,
                ),
              ),
              action('刷新', refresh, icon: Icons.refresh),
            ],
          ),
          if (snapshot.hasError)
            Text(message(snapshot.error!), style: TextStyle(color: bad)),
          if (data != null) ...[
            for (final e in const {
              'active': '执行中',
              'queued': '等待中',
              'recent': '最近结束',
            }.entries) ...[
              gap,
              Text('${e.value}   ${rows(data[e.key]).length}', style: strong),
              for (final t in rows(data[e.key]))
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  title: Text(
                    '${nameFor(t['instance'])}    ${kindName(t['kind'])}',
                  ),
                  subtitle: Text(labelOf(t['status']), style: caption),
                  onTap: () => reportDialog(ctx, '调度详情', t),
                  trailing: e.key == 'queued'
                      ? action('取消排队', () async {
                          if (!await ask(
                                ctx,
                                '取消排队？',
                                '${nameFor(t['instance'])} · ${kindName(t['kind'])}',
                                '确认取消',
                              ) ||
                              !mounted) {
                            return;
                          }
                          try {
                            await widget.workspace.api.call('cancel_queued', {
                              'instance': t['instance'],
                              'ticketId': t['ticketId'],
                            });
                            await widget.refresh();
                          } catch (e) {
                            if (ctx.mounted) toast(ctx, message(e));
                          }
                          if (mounted) refresh();
                        })
                      : null,
                ),
            ],
            if ((data['historyWarnings'] as List? ?? []).isNotEmpty)
              Text(
                '记录写入异常 · ${data['historyWarnings']}',
                style: TextStyle(color: bad),
              ),
          ],
        ],
      );
    },
  );
}

String compactValue(dynamic value) {
  if (value is Json || value is List) return jsonEncode(value);
  return switch (value) {
    true => '是',
    false => '否',
    null => '未指定',
    _ => '$value',
  };
}
