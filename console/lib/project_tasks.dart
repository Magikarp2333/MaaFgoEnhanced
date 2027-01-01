import 'package:material_ui/material_ui.dart';

import 'jobs.dart';
import 'project_fields.dart';
import 'project_review.dart';
import 'project_schema.dart';
import 'session.dart';
import 'tasks.dart';
import 'widgets.dart';
import 'workshop/fields.dart' show ask;

class ProjectTasks extends StatefulWidget {
  const ProjectTasks(
    this.workspace, {
    required this.preview,
    this.openWorkshop,
    super.key,
  });
  final Workspace workspace;
  final Future<void> Function(Json request) preview;
  final VoidCallback? openWorkshop;

  @override
  State<ProjectTasks> createState() => _ProjectTasksState();
}

// Categories only affect browsing. The instance supplies all accepted names,
// dependencies, choices and defaults, including new tasks without a category.
String _category(Json item) {
  if (item['builtin'] == true) return '定时与系统';
  if (item['group'] is String && item['group'] != '') return item['group'];
  final name = item['name'] as String;
  if (RegExp('抽|友情|护符|每日1石').hasMatch(name)) return '召唤';
  if (RegExp('升级|强化从者|礼物盒|兑换|丸子|种树').hasMatch(name)) return '日常养成';
  if (RegExp('编队|补齐|礼装库|导入|扫描|配置转').hasMatch(name)) return '编队与资料';
  if (RegExp('活动|终章|戴冠|试炼').hasMatch(name)) return '活动';
  if (RegExp(
    '战斗|强化本|主线|幕间|free|迦勒底之门|代打',
    caseSensitive: false,
  ).hasMatch(name)) {
    return '战斗';
  }
  return '基础与其他';
}

IconData _icon(Json item) => switch (_category(item)) {
  '定时与系统' => Icons.schedule_rounded,
  '召唤' => Icons.auto_awesome_outlined,
  '日常养成' => Icons.inventory_2_outlined,
  '编队与资料' => Icons.groups_outlined,
  '活动' => Icons.celebration_outlined,
  '战斗' => Icons.sports_esports_outlined,
  _ => Icons.widgets_outlined,
};

String _title(Json task) =>
    task['name'] == projectEditor ? '编队工坊' : projectLabel(task);

class _ProjectTasksState extends State<ProjectTasks> {
  List<Json> get draft => widget.workspace.projectDraft;
  late ProjectCatalog catalog;
  List<Json> tasks = [];
  bool queueMode = false, busy = false;
  String category = '';
  final search = TextEditingController();
  String? error;
  int generation = 0;
  final queueScroll = ScrollController();

  @override
  void initState() {
    super.initState();
    load();
  }

  @override
  void didUpdateWidget(ProjectTasks old) {
    super.didUpdateWidget(old);
    if (widget.workspace != old.workspace) {
      tasks = [];
      search.clear();
      category = '';
      queueMode = false;
      load();
    }
  }

  @override
  void dispose() {
    search.dispose();
    queueScroll.dispose();
    super.dispose();
  }

  Future<void> load() async {
    final gen = ++generation;
    catalog = ProjectCatalog(widget.workspace);
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final result = await catalog.tasks();
      if (mounted && gen == generation) {
        setState(() {
          tasks = result;
          if (!tasks.any((e) => _category(e) == category)) category = '';
        });
      }
    } catch (e) {
      if (mounted && gen == generation) setState(() => error = message(e));
    } finally {
      if (mounted && gen == generation) setState(() => busy = false);
    }
  }

  Future<void> edit(Json task, {int? index}) async {
    if (busy || task['available'] == false) return;
    final gen = generation;
    if (index == null &&
        draft.length >= maxProjectSteps &&
        task['name'] != projectEditor) {
      toast(context, '最多可安排 100 步');
      return;
    }
    final step = await editProjectStep(
      context,
      catalog,
      task,
      step: index == null ? null : draft[index],
    );
    if (!mounted || gen != generation) return;
    if (step == null) {
      setState(() {});
      return;
    }
    if (step['name'] == projectEditor &&
        step['options'][editorOption] != 'stop') {
      if (widget.openWorkshop == null) {
        toast(context, '请从侧栏打开编队工坊');
      } else {
        widget.openWorkshop!();
      }
      return;
    }
    if (index == null && draft.length >= maxProjectSteps) {
      toast(context, '最多可安排 100 步');
      return;
    }
    setState(() {
      if (index == null) {
        draft.add(step);
      } else {
        draft[index] = step;
      }
      queueMode = true;
    });
    if (index == null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted && queueScroll.hasClients) {
          queueScroll.jumpTo(queueScroll.position.maxScrollExtent);
        }
      });
    }
  }

  Future<bool> review({int? copying}) async {
    final gen = generation, scope = widget.workspace.draftScope;
    final pending = widget.workspace.stepInputs;
    final byName = {for (final task in tasks) task['name']: task};
    final edits = [
      for (final (i, step) in draft.indexed)
        if ((copying == null || i == copying) && pending.containsKey(step))
          PendingStep(i, step, pending[step]!, catalog, byName[step['name']]!),
    ];
    if (edits.isEmpty) return true;
    final result = await reviewSteps(context, edits, copying: copying != null);
    if (!mounted || result == null) return false;
    if (generation != gen ||
        scope != widget.workspace.draftScope ||
        edits.any(
          (e) =>
              draft.elementAtOrNull(e.index) != e.step ||
              pending[e.step] != e.pending,
        )) {
      toast(context, '实例或步骤已变化，请重新核对组合。');
      return false;
    }
    if (result.edit case final int i) {
      await edit(byName[draft[i]['name']]!, index: i);
      return false;
    }
    if (result.apply) {
      setState(() {
        for (final e in edits) {
          pending.remove(e.step);
          draft[e.index] = e.checked!;
        }
      });
    }
    return true;
  }

  Future<void> duplicate(int index) async {
    if (busy ||
        draft.length >= maxProjectSteps ||
        !await review(copying: index) ||
        !mounted) {
      return;
    }
    setState(() => draft.insert(index + 1, copyJson(draft[index])));
  }

  Future<void> preview() async {
    if (busy || draft.isEmpty || !await review() || !mounted) return;
    final gen = generation;
    setState(() => busy = true);
    try {
      final request = projectRequest(draft, tasks);
      final extra = widget.workspace.forms['quick-project'];
      if (extra != null) {
        request['options'] = <String, dynamic>{...extra, ...request['options']};
      }
      await widget.preview(request);
    } catch (e) {
      if (mounted && gen == generation) toast(context, message(e));
    } finally {
      if (mounted && gen == generation) setState(() => busy = false);
    }
  }

  Future<void> clear() async {
    final gen = generation;
    final accepted = await ask(
      context,
      '清空组合？',
      '将移除 ${widget.workspace.name} 当前草稿中的 ${draft.length} 步。',
      '清空',
    );
    if (accepted && mounted && gen == generation) {
      setState(() {
        for (final step in draft) {
          widget.workspace.stepInputs.remove(step);
        }
        draft.clear();
        queueMode = false;
      });
    }
  }

  Widget library() {
    final query = search.text.trim().toLowerCase();
    final categories = tasks.map(_category).toSet();
    final subset = tasks
        .where(
          (e) =>
              (category == '' || category == _category(e)) &&
              '${e['name']} ${_title(e)} ${_category(e)} ${projectNote(e['description'])}'
                  .toLowerCase()
                  .contains(query),
        )
        .toList();
    return Panel(
      Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Expanded(child: Text('任务库', style: heading)),
              PopupMenuButton<String>(
                tooltip: '按分类筛选',
                onSelected: (v) => setState(() => category = v),
                itemBuilder: (_) => [
                  for (final c in ['', ...categories])
                    CheckedPopupMenuItem(
                      value: c,
                      checked: c == category,
                      child: Text(c == '' ? '全部分类' : c),
                    ),
                ],
                child: Padding(
                  padding: const EdgeInsets.symmetric(vertical: 10),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Text(category == '' ? '全部分类' : category, style: strong),
                      Icon(Icons.expand_more, size: 16, color: muted),
                    ],
                  ),
                ),
              ),
              IconButton(
                tooltip: '刷新任务库',
                onPressed: busy ? null : load,
                icon: const Icon(Icons.refresh_rounded),
              ),
            ],
          ),
          const SizedBox(height: 8),
          FilterField(
            '搜索任务或用途',
            (_) => setState(() {}),
            controller: search,
            onClear: search.text.isEmpty && category.isEmpty
                ? null
                : () => setState(() {
                    search.clear();
                    category = '';
                  }),
            key: ValueKey(widget.workspace),
          ),
          const SizedBox(height: 10),
          Text(
            '${widget.workspace.name}  ·  ${region(widget.workspace.device)}  ·  ${subset.length} 项',
            style: caption,
          ),
          const SizedBox(height: 5),
          if (busy && ModalRoute.of(context)?.isCurrent == true)
            const LinearProgressIndicator(minHeight: 2),
          Expanded(
            child: subset.isEmpty
                ? (busy
                      ? const Center(child: CircularProgressIndicator())
                      : const Blank('没有匹配的任务'))
                : ListView.separated(
                    key: ValueKey((query, category, widget.workspace)),
                    itemCount: subset.length,
                    separatorBuilder: (_, _) => const Divider(height: 1),
                    itemBuilder: (_, i) {
                      final t = subset[i], available = t['available'] != false;
                      final hint = t['name'] == projectEditor
                          ? '进入工坊或停止旧版服务'
                          : projectNote(t['description']);
                      final sub = available
                          ? (hint.isEmpty ? _category(t) : hint)
                          : '当前区服或设备不适用';
                      return Material(
                        type: MaterialType.transparency,
                        key: ValueKey(t['name']),
                        child: ListTile(
                          enabled: available && !busy,
                          contentPadding: const EdgeInsets.symmetric(
                            horizontal: 2,
                          ),
                          leading: Icon(
                            _icon(t),
                            size: 22,
                            color: available ? sea : muted,
                          ),
                          title: Text(
                            _title(t),
                            style: strong.copyWith(
                              color: available ? ink : muted,
                            ),
                            maxLines: 2,
                            overflow: TextOverflow.ellipsis,
                          ),
                          subtitle: Text(
                            widget.workspace.stepInputs.containsKey(t['name'])
                                ? '已暂存 · $sub'
                                : sub,
                            style: caption,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                          ),
                          trailing: Icon(
                            available
                                ? Icons.add_circle_outline_rounded
                                : Icons.block_rounded,
                            size: 20,
                            color: available ? sea : muted,
                          ),
                          onTap: () => edit(t),
                        ),
                      );
                    },
                  ),
          ),
        ],
      ),
      padding: 14,
    );
  }

  Widget queue() {
    final byName = {for (final task in tasks) task['name']: task};
    final pending = draft.where(widget.workspace.stepInputs.containsKey).length;
    final hasUnavailable = draft.any(
      (s) =>
          byName[s['name']] == null || byName[s['name']]?['available'] == false,
    );
    return Panel(
      Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Expanded(child: Text('执行顺序  ·  ${draft.length}', style: heading)),
              if ((JobDirectory(widget.workspace)
                          .schema('project')['properties']
                      as Json)
                  .isNotEmpty)
                IconButton(
                  tooltip: '更多参数',
                  icon: const Icon(Icons.tune_rounded),
                  onPressed: busy
                      ? null
                      : () => configureJob(
                          context,
                          widget.workspace,
                          'project',
                          quick: true,
                        ),
                ),
              TextButton(
                onPressed: draft.isEmpty || busy ? null : clear,
                child: const Text('清空'),
              ),
            ],
          ),
          Text('按顺序执行。拖动手柄排序，点步骤修改参数。', style: caption),
          gap,
          Expanded(
            child: draft.isEmpty
                ? ListView(
                    children: [
                      const Blank(
                        '从任务库添加第一步',
                        icon: Icons.playlist_add_rounded,
                      ),
                      Center(
                        child: Text(
                          '当前草稿随实例保留，退出控制台后清空。',
                          style: caption,
                          textAlign: TextAlign.center,
                        ),
                      ),
                    ],
                  )
                : ReorderableListView.builder(
                    scrollController: queueScroll,
                    buildDefaultDragHandles: false,
                    itemCount: draft.length,
                    onReorderItem: (from, to) {
                      if (!busy) {
                        setState(() => draft.insert(to, draft.removeAt(from)));
                      }
                    },
                    itemBuilder: (_, i) {
                      final step = draft[i], task = byName[step['name']];
                      final allowed =
                          task != null && task['available'] != false;
                      final options = step['options'] as Json;
                      final title = step['name'] == projectEditor
                          ? '停止旧版编辑服务'
                          : task == null
                          ? step['name'] as String
                          : _title(task);
                      final hint = !allowed
                          ? '已不可用，请移除此步骤'
                          : (options['从者技能强化模式'] ?? options['从者追加技能强化模式']) ==
                                'all'
                          ? '强化全部技能到满级'
                          : options.isEmpty
                          ? '使用默认配置'
                          : '${options.length} 项参数  ·  ${options.values.map((v) => v is Map
                                ? v.values.join(' ')
                                : v is List
                                ? '已选 ${v.length} 项'
                                : v).join(' / ')}';
                      return Padding(
                        key: ObjectKey(step),
                        padding: const EdgeInsets.only(bottom: 8),
                        child: Tile(
                          border: true,
                          padding: 7,
                          tap: !allowed || busy
                              ? null
                              : () => edit(task, index: i),
                          child: Row(
                            children: [
                              ReorderableDragStartListener(
                                index: i,
                                enabled: !busy,
                                child: Padding(
                                  padding: const EdgeInsets.symmetric(
                                    horizontal: 4,
                                    vertical: 10,
                                  ),
                                  child: Icon(
                                    Icons.drag_indicator_rounded,
                                    size: 20,
                                    color: muted,
                                  ),
                                ),
                              ),
                              Text(
                                '${i + 1}'.padLeft(2, '0'),
                                style: strong.copyWith(color: sea),
                              ),
                              space,
                              Expanded(
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(
                                      title,
                                      style: strong,
                                      maxLines: 2,
                                      overflow: TextOverflow.ellipsis,
                                    ),
                                    const SizedBox(height: 4),
                                    Text(
                                      widget.workspace.stepInputs.containsKey(
                                            step,
                                          )
                                          ? '修改未应用 · $hint'
                                          : hint,
                                      style: caption.copyWith(
                                        color: !allowed
                                            ? bad
                                            : widget.workspace.stepInputs
                                                  .containsKey(step)
                                            ? amber
                                            : muted,
                                      ),
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                    ),
                                  ],
                                ),
                              ),
                              PopupMenuButton<String>(
                                tooltip: '操作第 ${i + 1} 步',
                                enabled: !busy,
                                itemBuilder: (_) => [
                                  if (allowed)
                                    const PopupMenuItem(
                                      value: 'edit',
                                      child: Text('修改参数'),
                                    ),
                                  if (allowed && draft.length < maxProjectSteps)
                                    const PopupMenuItem(
                                      value: 'copy',
                                      child: Text('复制步骤'),
                                    ),
                                  if (i > 0)
                                    const PopupMenuItem(
                                      value: 'up',
                                      child: Text('上移'),
                                    ),
                                  if (i + 1 < draft.length)
                                    const PopupMenuItem(
                                      value: 'down',
                                      child: Text('下移'),
                                    ),
                                  PopupMenuItem(
                                    value: 'remove',
                                    child: Text(
                                      '移除',
                                      style: TextStyle(color: bad),
                                    ),
                                  ),
                                ],
                                onSelected: (op) {
                                  if (op == 'edit' && task != null) {
                                    edit(task, index: i);
                                    return;
                                  }
                                  if (op == 'copy') {
                                    duplicate(i);
                                    return;
                                  }
                                  setState(() {
                                    switch (op) {
                                      case 'up':
                                        draft.insert(i - 1, draft.removeAt(i));
                                      case 'down':
                                        draft.insert(i + 1, draft.removeAt(i));
                                      case 'remove':
                                        widget.workspace.stepInputs.remove(
                                          draft.removeAt(i),
                                        );
                                    }
                                  });
                                },
                              ),
                            ],
                          ),
                        ),
                      );
                    },
                  ),
          ),
          const Divider(height: 18),
          Text(
            hasUnavailable
                ? '任务目录已变化，请先移除不可用的步骤。'
                : pending > 0
                ? '有 $pending 步修改未应用，预检前将核对差异。'
                : '开始前会列出消耗、权限和每一步的实际参数。',
            style: caption.copyWith(
              color: hasUnavailable || pending > 0 ? amber : muted,
            ),
          ),
          const SizedBox(height: 10),
          FilledButton.icon(
            onPressed: busy || draft.isEmpty || hasUnavailable || error != null
                ? null
                : preview,
            icon: const Icon(Icons.fact_check_outlined),
            label: const Text('预检组合'),
          ),
        ],
      ),
      padding: 14,
    );
  }

  @override
  Widget build(BuildContext context) {
    if (error != null) {
      return Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(error!, style: TextStyle(color: bad)),
            gap,
            OutlinedButton.icon(
              onPressed: load,
              icon: const Icon(Icons.refresh),
              label: const Text('重新读取任务库'),
            ),
          ],
        ),
      );
    }
    return LayoutBuilder(
      builder: (_, box) {
        if (box.maxWidth >= 730) {
          return Row(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Expanded(flex: 5, child: library()),
              const SizedBox(width: 14),
              Expanded(flex: 6, child: queue()),
            ],
          );
        }
        return Column(
          children: [
            Wrap(
              spacing: 8,
              children: [
                ChoiceChip(
                  label: const Text('任务库'),
                  selected: !queueMode,
                  onSelected: (_) => setState(() => queueMode = false),
                ),
                ChoiceChip(
                  label: Text('组合  ${draft.length}'),
                  selected: queueMode,
                  onSelected: (_) => setState(() => queueMode = true),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Expanded(
              child: IndexedStack(
                index: queueMode ? 1 : 0,
                children: [library(), queue()],
              ),
            ),
          ],
        );
      },
    );
  }
}
