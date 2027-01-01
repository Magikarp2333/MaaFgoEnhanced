import 'package:material_ui/material_ui.dart';

import 'configure.dart';
import 'current_quest.dart';
import 'jobs.dart';
import 'project_fields.dart';
import 'project_schema.dart';
import 'session.dart';
import 'tasks.dart';
import 'widgets.dart';
import 'workshop/fields.dart' show sheet;
import 'workshop/panels.dart' show stack;

/// Only the presentation is fixed. Read availability, options and their
/// dependencies from the current instance, just like the sequence editor.
const _current = '芥雏子学姐连续代打';
const _runs = {_current: '当前关卡', '日常战斗': '自由本', '迦勒底之门': '日常本'};
const _guarded = {Task.strengthen: '挑战强化本', Task.story: '自动推主线（beta）'};
const _countKey = {Task.strengthen: '强化-挑战次数上限', Task.story: '主线-推进上限'};
const _daily = {
  '强化从者': Icons.person_add_alt_1_outlined,
  '技能升级': Icons.bolt_rounded,
  '被动升级': Icons.auto_awesome_outlined,
  '搓丸子': Icons.layers_outlined,
  '整理礼物盒': Icons.inventory_2_outlined,
  '种树': Icons.spa_outlined,
  '素材兑换': Icons.shopping_bag_outlined,
  '免费友情10连': Icons.people_outline_rounded,
  '常驻每日1抽': Icons.card_giftcard_outlined,
  '自动抽护符': Icons.confirmation_number_outlined,
  '每日1石': Icons.diamond_outlined,
};

class TaskHub extends StatefulWidget {
  const TaskHub(
    this.workspace, {
    required this.daily,
    required this.disabled,
    required this.preview,
    required this.previewProject,
    required this.resources,
    required this.planQuest,
    super.key,
  });
  final Workspace workspace;
  final bool daily, disabled;
  final VoidCallback preview, resources;
  final PreviewJob previewProject;
  final ValueChanged<Json> planQuest;

  @override
  State<TaskHub> createState() => _TaskHubState();
}

class _TaskHubState extends State<TaskHub> {
  Workspace get w => widget.workspace;
  late final catalog = ProjectCatalog(w);
  final available = <String, Json>{};
  bool loading = true;
  String? error;
  ProjectForm? form;
  bool restored = false;
  String? get name => form?.name;
  bool get jp => w.device['layer'] == 'jp';
  bool get ordinary =>
      !widget.daily &&
      (form == null ? w.draft.task == Task.battle : _runs.containsKey(name));
  Iterable<String> get modes => _runs.keys.where(available.containsKey);

  @override
  void initState() {
    super.initState();
    load();
  }

  Future<void> load() async {
    setState(() {
      loading = true;
      error = null;
    });
    try {
      final list = await catalog.tasks();
      if (!mounted) return;
      for (final task in list) {
        if (task['available'] != false) available[task['name']] = task;
      }
      if (widget.daily) {
        final initial =
            _daily.containsKey(w.dailyEntry) &&
                available.containsKey(w.dailyEntry)
            ? w.dailyEntry
            : _daily.keys.where(available.containsKey).firstOrNull;
        if (initial != null) form = project(initial);
      } else {
        final entry = w.battleEntry;
        if (entry is String && available.containsKey(entry)) {
          form = project(entry);
        } else if (w.draft.task == Task.battle &&
            entry != Task.battle &&
            w.selected == null &&
            modes.isNotEmpty) {
          form = project(modes.first);
        }
      }
    } catch (e) {
      error = message(e);
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  // Re-resolve the catalog on every visit. Only raw inputs survive the switch,
  // never the prior recognition result, validation or confirmation.
  ProjectForm project(String id) {
    final saved = w.taskInputs[id];
    restored = saved != null;
    final task = w.draft.task;
    return ProjectForm(
      catalog,
      available[id]!,
      batchRuns: !widget.daily && _runs.containsKey(id),
      initial: {
        if (!widget.daily) ...{
          'battle_mode': 'native',
          '主线-战斗方式': 'native',
          'Free-战斗方式': 'native',
          '吃苹果': 'none',
          if (id == _current) '原生自动战斗次数': 1,
          '铜苹果一次拉满': 'No',
          '消耗完后吃其他苹果': 'No',
          '原生自动战斗是否使用茶壶': 'No',
          '原生自动战斗风暴罐保护': 'No',
          '幕间-挑战次数上限': 1,
          '强化-挑战次数上限': 1,
          '主线-推进上限': 1,
          'Free-战斗上限': 1,
          if (!jp && _guarded[task] == id) ...{
            _countKey[task]!: w.draft.count,
            '关前满绊处理': w.draft.bond,
          },
        },
        ...?saved,
      },
    );
  }

  void remember(ProjectForm active, String key) {
    w.taskInputs[active.name] = active.values;
    final draft = w.draft;
    if (jp || _guarded[draft.task] != active.name) return;
    final value = active.values[key];
    if (key == _countKey[draft.task]) {
      draft.count = int.tryParse('$value') ?? 0;
    } else if (key == '关前满绊处理' && bonds.containsKey(value)) {
      draft.bond = value;
    }
  }

  // Drafts store edits only. Resolve active defaults without adding them to
  // the draft, so an untouched priority slot matches the ordinary run form.
  Future<String?> savedRunSummary(Json previous) async {
    final saved = ProjectForm(
      catalog,
      available[_current]!,
      initial: previous,
      batchRuns: true,
    );
    await saved.resolve();
    return repeatSummary({
      'name': _current,
      'options': <String, dynamic>{
        for (final field in saved.fields) field.key: saved.value(field),
      },
    });
  }

  // Moving from the natural-AP-only task is not a normal tab switch.
  // Let the player see the old spending choices before restoring them.
  Future<void> handoff() async {
    if (widget.disabled ||
        w.draft.task != Task.autoFarm ||
        ModalRoute.of(context)?.isCurrent != true) {
      return;
    }
    final source = w, scope = w.draftScope;
    final previous = w.taskInputs[_current];
    final stage = w.draft.autoFarm.stage;
    if (stage?['kind'] != 'event') return;
    bool fresh = true;
    if (previous != null) {
      Future<String?>? summary;
      final choice = await sheet<bool>(
        context,
        '切换到普通周回',
        (ctx, _) => stack([
          Text(stage!['name'], style: strong),
          const Text('普通周回将从游戏里的助战页接手。请核对关卡，选择本次设置。'),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('重新设置 · 1 场 · 仅自然 AP'),
          ),
          const Divider(),
          Text('之前的普通周回暂存', style: caption),
          FutureBuilder<String?>(
            future: summary ??= savedRunSummary(previous),
            builder: (_, result) {
              if (result.connectionState != ConnectionState.done) {
                return const LinearProgressIndicator();
              }
              return stack([
                Text(
                  result.data ?? '暂存设置未能完整解析，请重新核对场数和补体设置。',
                  style: strong.copyWith(color: amber),
                ),
                OutlinedButton(
                  onPressed: () => Navigator.pop(ctx, false),
                  child: const Text('沿用暂存并核对'),
                ),
              ]);
            },
          ),
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('取消'),
          ),
        ]),
      );
      if (!mounted ||
          choice == null ||
          w != source ||
          scope != w.draftScope ||
          stage != w.draft.autoFarm.stage ||
          widget.disabled ||
          w.taskInputs[_current] != previous) {
        return;
      }
      fresh = choice;
    }
    if (fresh) {
      w.taskInputs.remove(_current);
      w.forgetBatch(_current);
    }
    select(_current);
  }

  void select(Object entry) {
    if (entry == (name ?? w.draft.task)) return;
    setState(() {
      w.clearLimits();
      w.clearExchange();
      if (widget.daily) {
        w.dailyEntry = entry as String;
      } else {
        w.battleEntry = entry;
      }
      final draft = w.draft;
      if (entry is Task) {
        draft.task = entry;
        form = null;
      } else {
        if (_runs.containsKey(entry)) draft.task = Task.battle;
        form = project(entry as String);
      }
    });
  }

  Widget menu(bool compact) {
    final items = <(Object, String, IconData)>[];
    void native(String id, IconData icon) {
      final task = available[id];
      if (task != null) items.add((id, projectLabel(task), icon));
    }

    void quick(Task t, [String? title]) {
      items.add((t, title ?? t.label, taskIcons[t]!.$1));
    }

    if (widget.daily) {
      _daily.forEach(native);
    } else {
      quick(Task.battle, modes.isEmpty ? null : '普通周回');
      if (w.device['layer'] == 'cn') quick(Task.autoFarm);
      if (jp) {
        native(_guarded[Task.strengthen]!, taskIcons[Task.strengthen]!.$1);
      } else {
        quick(
          Task.strengthen,
          available.containsKey(_guarded[Task.strengthen]) ? '自动打强化本' : null,
        );
      }
      native('自动幕间副本', Icons.menu_book_rounded);
      if (jp) {
        native(_guarded[Task.story]!, taskIcons[Task.story]!.$1);
      } else {
        quick(
          Task.story,
          available.containsKey(_guarded[Task.story]) ? '自动推主线' : null,
        );
      }
      native('自动清free本', Icons.explore_outlined);
      if (!jp) {
        quick(Task.weekly);
        quick(Task.rotate);
      }
      quick(Task.formation, '仅编队');
      if (!jp) quick(Task.scan);
    }

    return LayoutBuilder(
      builder: (context, box) {
        final columns = compact ? (box.maxWidth / 135).floor().clamp(2, 4) : 1;
        return Wrap(
          spacing: 6,
          runSpacing: 4,
          children: [
            for (final (id, title, icon) in items)
              SizedBox(
                width: (box.maxWidth - (columns - 1) * 6) / columns,
                child: Builder(
                  builder: (context) {
                    final selected = id == Task.battle
                        ? ordinary
                        : id == (name ?? w.draft.task) ||
                              id is Task &&
                                  name != null &&
                                  _guarded[id] == name;
                    return Tile(
                      selected: selected,
                      padding: compact ? 8 : 12,
                      tap: widget.disabled
                          ? null
                          : () {
                              if (selected) return;
                              if (id == Task.battle &&
                                  modes.isNotEmpty &&
                                  w.selected == null) {
                                select(modes.first);
                              } else {
                                select(id);
                              }
                            },
                      child: Row(
                        children: [
                          if (!compact || box.maxWidth / columns >= 136) ...[
                            Icon(icon, size: 19, color: selected ? sea : muted),
                            const SizedBox(width: 8),
                          ],
                          Expanded(
                            child: Text(
                              title,
                              maxLines: 2,
                              style: strong.copyWith(
                                color: selected ? sea : ink,
                              ),
                            ),
                          ),
                          if (selected && !compact)
                            Icon(
                              Icons.chevron_right_rounded,
                              color: sea,
                              size: 18,
                            ),
                        ],
                      ),
                    );
                  },
                ),
              ),
          ],
        );
      },
    );
  }

  Widget settings() {
    final active = form;
    final guarded = _guarded[w.draft.task];
    final canSwitch =
        !jp &&
        guarded != null &&
        available.containsKey(guarded) &&
        (active == null || active.name == guarded);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (ordinary && modes.isNotEmpty) ...[
          Wrap(
            spacing: 5,
            runSpacing: 4,
            children: [
              for (final (Object id, title) in [
                for (final key in modes) (key, _runs[key]!),
                (Task.battle, '已存方案'),
              ])
                Tile(
                  selected: (name ?? Task.battle) == id,
                  tap: widget.disabled ? null : () => select(id),
                  padding: 10,
                  child: Text(
                    title,
                    style: strong.copyWith(
                      color: (name ?? Task.battle) == id ? sea : muted,
                    ),
                  ),
                ),
            ],
          ),
          const Divider(height: 22),
        ] else ...[
          Row(
            children: [
              Expanded(
                child: Text(
                  active == null
                      ? w.draft.task.label
                      : projectLabel(active.task),
                  style: heading,
                ),
              ),
              if (canSwitch)
                TextButton(
                  onPressed: widget.disabled
                      ? null
                      : () => select(active == null ? guarded : w.draft.task),
                  child: Text(active == null ? '详细设置' : '快速设置'),
                ),
            ],
          ),
          const SizedBox(height: 12),
        ],
        if (active?.name == _current && canReadQuest(w)) ...[
          CurrentQuest(
            w,
            key: ValueKey((w, w.device['device'], w.device['window'])),
            ordinary: true,
            enabled: !widget.disabled,
            onPlan: (match) => widget.planQuest({
              ...match,
              'runs': active!.runTarget?.batch ?? 1,
            }),
          ),
          const SizedBox(height: 10),
        ],
        if (active == null &&
            canSwitch &&
            w.taskInputs[guarded]?['关前满绊处理'] == 'off')
          Text(
            '详细设置中的「沿用原有结算设置」仅在详细模式生效。快速模式按下方关前检查执行。',
            style: caption.copyWith(color: amber),
          ),
        if (active == null)
          Configure(
            w,
            widget.disabled ? null : widget.preview,
            onPlanQuest: widget.planQuest,
            onCurrentQuest: available.containsKey(_current) ? handoff : null,
            onResources: widget.resources,
            onGuardedChange: (field, value) {
              final saved = w.taskInputs[guarded];
              if (saved == null) return;
              final key = field == 'count'
                  ? _countKey[w.draft.task]!
                  : '关前满绊处理';
              saved[key] = value;
            },
            key: ValueKey(w.draft.task),
          )
        else ...[
          if (restored)
            Row(
              children: [
                Icon(Icons.history_rounded, size: 16, color: sea),
                space,
                Expanded(child: Text('已恢复本次会话的暂存，请核对后预检。', style: caption)),
                TextButton(
                  onPressed: widget.disabled
                      ? null
                      : () {
                          setState(() {
                            w.taskInputs.remove(active.name);
                            if (_guarded[w.draft.task] == active.name) {
                              w.draft.count = 1;
                              w.draft.bond = 'check';
                            }
                            form = project(active.name);
                          });
                        },
                  child: const Text('清除暂存'),
                ),
              ],
            ),
          quickProjectFields(
            active,
            widget.disabled
                ? null
                : (step) => widget.previewProject(
                    projectRequest([step], [active.task]),
                  ),
            (key) => remember(active, key),
          ),
        ],
        if (active == null || !restored) ...[
          const SizedBox(height: 8),
          Text(
            active == null && w.canExchange
                ? '切换页面时暂存本实例的任务参数，风暴罐兑换授权除外。退出后清除。'
                : '切换页面时自动暂存本实例的任务参数，退出后清除。',
            style: caption,
            textAlign: TextAlign.center,
          ),
        ],
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    if (loading) return const LinearProgressIndicator();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (error != null) ...[
          Row(
            children: [
              Expanded(child: Text('读取任务目录失败，$error', style: caption)),
              TextButton(onPressed: load, child: const Text('重试')),
            ],
          ),
          gap,
        ],
        if (widget.daily && form == null && error == null)
          const Panel(Blank('当前实例没有可用的养成任务')),
        if (!widget.daily || form != null)
          LayoutBuilder(
            builder: (_, box) {
              final compact = box.maxWidth < 700;
              final nav = Panel(menu(compact), padding: 10);
              final detail = Panel(settings(), padding: compact ? 14 : 20);
              return compact
                  ? Column(children: [nav, gap, detail])
                  : Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        SizedBox(width: 202, child: nav),
                        const SizedBox(width: 16),
                        Expanded(child: detail),
                      ],
                    );
            },
          ),
      ],
    );
  }
}
