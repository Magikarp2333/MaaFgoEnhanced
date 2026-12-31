import 'dart:convert';

import 'package:material_ui/material_ui.dart';

import 'project_schema.dart';
import 'session.dart';
import 'run_counter.dart';
import 'run_target.dart';
import 'tasks.dart';
import 'widgets.dart';
import 'workshop/fields.dart' show footer, toggle;

Future<Json?> editProjectStep(
  BuildContext context,
  ProjectCatalog catalog,
  Json task, {
  Json? step,
}) async {
  final w = catalog.workspace;
  final scope = w.draftScope;
  final Object key = step ?? task['name'];
  final Json initial = step?['options'] ?? {};
  final pending = w.stepInputs[key];
  final form = ProjectForm(catalog, task, initial: pending ?? initial);
  var cancelled = false;
  final result = await showDialog<Json>(
    context: context,
    builder: (_) => _ProjectEditor(
      form,
      editing: step != null,
      restored: pending != null,
      onCancel: () => cancelled = true,
    ),
  );
  if (scope != w.draftScope) return null;
  if (cancelled ||
      result != null ||
      jsonEncode(form.values) == jsonEncode(initial)) {
    w.stepInputs.remove(key);
  } else {
    w.stepInputs[key] = form.values;
  }
  return result;
}

/// Long lists (servants, craft essences, file scans) are searched locally
/// after loading all advertised pages, so matching never stops at item 50.
Future<List<String>?> _choose(
  BuildContext context,
  String title,
  List<Json> choices,
  List<String> current, {
  bool multiple = false,
  bool optional = false,
}) {
  final selected = current.toSet();
  String query = '';
  return showDialog<List<String>>(
    context: context,
    builder: (dialog) => StatefulBuilder(
      builder: (ctx, update) {
        final shown = choices
            .where(
              (row) => '${projectLabel(row)} ${row['name']}'
                  .toLowerCase()
                  .contains(query),
            )
            .toList();
        return Dialog(
          backgroundColor: surface,
          insetPadding: const EdgeInsets.symmetric(
            horizontal: 12,
            vertical: 24,
          ),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 520, maxHeight: 660),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(18, 10, 18, 16),
              child: Column(
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          title,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: heading,
                        ),
                      ),
                      const CloseButton(),
                    ],
                  ),
                  const SizedBox(height: 8),
                  FilterField(
                    '搜索名称或编号',
                    (v) => update(() => query = v.trim().toLowerCase()),
                  ),
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          multiple
                              ? '已选 ${selected.length} 项 · 共 ${shown.length} 项'
                              : '共 ${shown.length} 项',
                          style: caption,
                        ),
                      ),
                      if (optional || multiple)
                        TextButton(
                          onPressed: () {
                            if (multiple) {
                              update(selected.clear);
                            } else {
                              Navigator.pop(ctx, <String>[]);
                            }
                          },
                          child: Text(multiple ? '清空' : '不指定'),
                        ),
                    ],
                  ),
                  Expanded(
                    child: shown.isEmpty
                        ? const Blank('未找到匹配项')
                        : ListView.builder(
                            key: ValueKey(query),
                            itemCount: shown.length,
                            itemBuilder: (_, i) {
                              final row = shown[i],
                                  key = row['name'] as String,
                                  active = selected.contains(key);
                              final detail = projectNote(row['description']);
                              return ListTile(
                                contentPadding: const EdgeInsets.symmetric(
                                  horizontal: 6,
                                ),
                                title: Text(projectLabel(row), style: strong),
                                subtitle: detail.isEmpty
                                    ? null
                                    : Text(
                                        detail,
                                        style: caption,
                                        maxLines: 3,
                                        overflow: TextOverflow.ellipsis,
                                      ),
                                selected: active,
                                selectedTileColor: foam,
                                trailing: Icon(
                                  multiple
                                      ? (active
                                            ? Icons.check_box_outlined
                                            : Icons.check_box_outline_blank)
                                      : (active
                                            ? Icons.check_circle_outline
                                            : Icons.chevron_right),
                                  color: active ? sea : muted,
                                ),
                                onTap: () {
                                  if (multiple) {
                                    update(() {
                                      if (!selected.remove(key)) {
                                        selected.add(key);
                                      }
                                    });
                                  } else {
                                    Navigator.pop(ctx, [key]);
                                  }
                                },
                              );
                            },
                          ),
                  ),
                  if (multiple)
                    footer(
                      ctx,
                      '应用选择',
                      () => Navigator.pop(ctx, selected.toList()),
                    ),
                ],
              ),
            ),
          ),
        );
      },
    ),
  );
}

/// The task center uses the same branch resolution and validation as a
/// sequence step. A standalone preview never writes to the sequence draft.
Widget quickProjectFields(
  ProjectForm form,
  Future<void> Function(Json)? preview,
  ValueChanged<String> onEdit,
) => _ProjectEditor(
  form,
  editing: false,
  inline: true,
  preview: preview,
  onEdit: onEdit,
  key: ObjectKey(form),
);

class _ProjectEditor extends StatefulWidget {
  const _ProjectEditor(
    this.form, {
    required this.editing,
    this.inline = false,
    this.preview,
    this.onEdit,
    this.restored = false,
    this.onCancel,
    super.key,
  });
  final bool inline;
  final Future<void> Function(Json)? preview;
  final ProjectForm form;
  final bool editing;
  final bool restored;
  final VoidCallback? onCancel;
  final ValueChanged<String>? onEdit;
  @override
  State<_ProjectEditor> createState() => _ProjectEditorState();
}

class _ProjectEditorState extends State<_ProjectEditor> {
  ProjectForm get form => widget.form;
  Workspace get workspace => form.catalog.workspace;
  bool busy = true, expanded = false;
  String? problem;
  String query = '';
  final search = TextEditingController();
  final scroll = ScrollController();
  Map<String, String> errors = {};
  int revision = 0;

  @override
  void initState() {
    super.initState();
    load();
  }

  @override
  void dispose() {
    scroll.dispose();
    search.dispose();
    super.dispose();
  }

  Future<void> load() async {
    try {
      await form.resolve();
      problem = null;
    } catch (e) {
      problem = message(e);
    }
    if (mounted) setState(() => busy = false);
  }

  void set(ProjectField f, dynamic value) {
    setState(() {
      if (value == null) {
        form.values.remove(f.key);
      } else {
        form.values[f.key] = value;
      }
      if (widget.inline && f.key == '吃苹果') {
        form.values['消耗完后吃其他苹果'] = 'No';
        form.values['铜苹果一次拉满'] = 'No';
      }
      if (widget.inline &&
          value == 'Yes' &&
          (f.key == '原生自动战斗使用Chaldea队伍' || f.key == '幕间与强化-使用Chaldea队伍')) {
        form.values['吃苹果'] = 'none';
      }
      widget.onEdit?.call(f.key);
      errors = {};
      busy = true;
    });
    load();
  }

  void save() {
    final issues = form.issues();
    if (issues.isNotEmpty) {
      setState(() {
        errors = issues;
        expanded = true;
        query = '';
        search.clear();
      });
      return;
    }
    if (widget.inline) {
      widget.preview?.call(form.save());
    } else {
      Navigator.pop(context, form.save());
    }
  }

  Widget pick(String label, String value, VoidCallback? onTap) {
    return InkWell(
      borderRadius: small,
      onTap: onTap,
      child: InputDecorator(
        decoration: InputDecoration(
          labelText: label,
          suffixIcon: const Icon(Icons.expand_more),
          enabled: onTap != null,
        ),
        child: Text(
          value,
          style: strong,
          maxLines: 2,
          overflow: TextOverflow.ellipsis,
        ),
      ),
    );
  }

  Widget input(ProjectField field, Json item) {
    final key = field.key,
        name = item['name'] as String,
        group = field.inputs.length > 1;
    final current = form.value(field);
    final value = group ? (current as Json? ?? {})[name] : current;
    void edit(String v) {
      form.values[key] = group
          ? <String, dynamic>{...?(form.value(field) as Json?), name: v}
          : v;
      widget.onEdit?.call(key);
      if (errors.containsKey(key)) setState(() => errors.remove(key));
    }

    final label = projectLabel(item);
    if (name == 'chaldea_import_source') {
      return pick(
        '本机编队方案',
        value == null || value == '' ? '选择已保存方案' : '$value',
        () async {
          final projects = [
            for (final p in workspace.projects)
              if (p['hash'] != null && p['error'] == null)
                <String, dynamic>{
                  'name': p['name'],
                  'label': p['name'],
                  'description': p['title'],
                },
          ];
          if (projects.isEmpty) {
            toast(context, '方案库中没有可用的本机方案，请先在工坊保存');
            return;
          }
          final choice = await _choose(
            context,
            label,
            projects,
            ifNonempty(value),
          );
          if (mounted && choice != null) setState(() => edit(choice.single));
        },
      );
    }
    return TextFormField(
      key: ValueKey((key, name, revision)),
      initialValue: value?.toString() ?? '',
      enabled: !field.readOnly,
      keyboardType: item['pipeline_type'] == 'int'
          ? const TextInputType.numberWithOptions(signed: true)
          : null,
      minLines: name == 'native_strategy_overrides' || name == 'body' ? 2 : 1,
      maxLines: name == 'native_strategy_overrides' || name == 'body' ? 6 : 1,
      decoration: InputDecoration(
        labelText: label,
        helperText: field.readOnly ? '使用本实例的设备地址' : item['pattern_msg'],
        helperMaxLines: 3,
      ),
      onChanged: edit,
    );
  }

  List<String> ifNonempty(dynamic value) =>
      value == null || value == '' ? [] : ['$value'];

  Widget choice(ProjectField f) {
    final value = form.value(f);
    final options = f.cases.where(f.permitted).toList();
    final label = f.label;
    if (f.type == 'switch' &&
        (f.builtin ||
            options.length == 2 &&
                options.every((e) => ['Yes', 'No'].contains(e['name'])))) {
      return toggle(
        label,
        value == true || value == 'Yes',
        (v) => set(
          f,
          f.builtin
              ? v
              : v
              ? 'Yes'
              : 'No',
        ),
      );
    }
    if (options.isEmpty) {
      return Text(
        f.builtin
            ? '当前实例没有可用的许可或程序预设。请核对 config/MCP/host.json。'
            : '本实例没有可选文件或候选项',
        style: caption,
      );
    }
    if (f.checkbox && options.length <= 9) {
      return Wrap(
        spacing: 6,
        runSpacing: 4,
        children: [
          for (final row in options)
            FilterChip(
              label: Text(projectLabel(row)),
              selected: (value as List).contains(row['name']),
              onSelected: (yes) {
                final list = List<String>.from(value);
                if (yes) {
                  list.add(row['name']);
                } else {
                  list.remove(row['name']);
                }
                set(f, list);
              },
            ),
        ],
      );
    }
    final needsTarget = f.needsTarget && !form.values.containsKey(f.key);
    final current =
        needsTarget || f.skillMode && !form.values.containsKey(f.key)
        ? <String>[]
        : f.checkbox
        ? List<String>.from(value)
        : ifNonempty(value);
    final names = options
        .where((r) => current.contains(r['name']))
        .map(projectLabel)
        .toList();
    if (!f.checkbox && f.type != 'scan_select' && options.length <= 12) {
      return DropdownButtonFormField<String>(
        key: ValueKey((f.key, revision, value)),
        isExpanded: true,
        initialValue: names.isEmpty ? null : current.first,
        hint: Text(
          needsTarget
              ? '请选择要强化的从者'
              : f.skillMode
              ? '请选择强化模式'
              : '请选择',
          style: caption,
        ),
        items: [
          for (final row in options)
            DropdownMenuItem<String>(
              value: row['name'],
              child: Text(
                projectLabel(row),
                style: strong,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
            ),
        ],
        onChanged: f.readOnly
            ? null
            : (v) {
                if (v != null) set(f, v);
              },
      );
    }
    final text = names.isEmpty
        ? (f.type == 'scan_select' ? '不指定文件' : '选择${f.checkbox ? '（可多选）' : ''}')
        : names.length <= 2
        ? names.join('、')
        : '${names.first} 等 ${names.length} 项';
    return pick(
      f.checkbox ? '已选 ${names.length} 项' : '共 ${options.length} 项',
      text,
      () async {
        final result = await _choose(
          context,
          label,
          options,
          current,
          multiple: f.checkbox,
          optional: f.type == 'scan_select',
        );
        if (!mounted || result == null) return;
        set(f, f.checkbox ? result : result.firstOrNull ?? '');
      },
    );
  }

  Widget render(ProjectField f) {
    final selected = f.selected(form.value(f));
    final descriptions = selected
        .map((r) => projectNote(r['description']))
        .where((v) => v.isNotEmpty)
        .toSet();
    final singleSwitch =
        f.type == 'switch' &&
        (f.builtin ||
            f.cases.length == 2 &&
                f.cases.every((r) => ['Yes', 'No'].contains(r['name'])));
    final nested = f.level > 0 && !widget.inline;
    return Container(
      key: ValueKey((revision, f.key)),
      padding: EdgeInsets.only(
        left: nested ? 12 : 0,
        top: widget.inline ? 3 : 7,
        bottom: widget.inline ? 4 : 8,
      ),
      decoration: !nested
          ? null
          : BoxDecoration(
              border: Border(left: BorderSide(color: edge, width: 2)),
            ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 8,
        children: [
          if (!singleSwitch) Text(f.label, style: strong),
          if (!f.enabled)
            Text('此选项不适用于当前实例', style: caption.copyWith(color: amber))
          else if (f.type == 'input')
            for (final item in f.inputs) input(f, item)
          else
            choice(f),
          if (f.skillMode)
            Text(
              '请先在游戏内手动选择从者。升至 10 级可能消耗传承结晶，解锁追加技能还会消耗从者硬币。',
              style: caption.copyWith(color: amber),
            ),
          if (descriptions.isNotEmpty && !f.needsTarget)
            Text(
              descriptions.join('  ·  '),
              maxLines: 4,
              overflow: TextOverflow.ellipsis,
              style: caption,
            ),
          if (errors[f.key] != null)
            Text(errors[f.key]!, style: caption.copyWith(color: bad)),
        ],
      ),
    );
  }

  Widget refill(ProjectField field) {
    if (form.fields.any((f) => f.key == 'Chaldea导入手动输入')) {
      return Text('使用编队文件时只用自然 AP。按方案补体请到「普通周回 → 已存方案」设置。', style: caption);
    }
    final choices = {
      for (final row in field.cases.where(field.permitted))
        row['name']: projectLabel(row),
    };
    final current = form.value(field);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      spacing: 9,
      children: [
        Text('AP 不足时使用', style: strong),
        Wrap(
          spacing: 6,
          runSpacing: 6,
          children: [
            for (final key in [
              'none',
              'gold',
              'silver',
              'copper',
              'blue',
              'limited',
              'custom',
            ])
              if (choices.containsKey(key))
                Tile(
                  tap: () => set(field, key),
                  border: true,
                  selected: current == key,
                  padding: 9,
                  child: Text(
                    key == 'none'
                        ? '不用苹果'
                        : key == 'custom'
                        ? '自定义顺序'
                        : choices[key]!,
                    style: strong.copyWith(color: current == key ? sea : ink),
                  ),
                ),
          ],
        ),
        Text(
          current == 'none'
              ? '体力不足时停止。'
              : current == 'limited'
              ? '在本项内累计，每次只用 1 个。填 0 或未列入优先级的苹果不会使用。'
              : current == 'custom'
              ? '依次尝试下方选定的苹果，直到达到场次上限或无法补充体力。'
              : form.values['消耗完后吃其他苹果'] == 'Yes'
              ? '所选苹果耗尽后会改用其他苹果。'
              : '只用${choices[current]}，用完即停。此处限制场次，不限制苹果个数。',
          style: caption,
        ),
      ],
    );
  }

  Widget quickField(ProjectField f) {
    if (!f.enabled) return render(f);
    if (f.key == '吃苹果' && f.cases.any((r) => r['name'] == 'none')) {
      return refill(f);
    }
    if (f.key == '原生自动战斗次数') {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          RunCounter(
            label: '周回次数',
            remainder: workspace.completedRemainder(form.name),
            target:
                form.runTarget ??
                RunTarget('${form.value(f)}', allowBatches: form.batchRuns),
            onChanged: (n) => setState(() {
              workspace.forgetBatch(form.name);
              form.values[f.key] = n;
              widget.onEdit?.call(f.key);
              errors.remove(f.key);
            }),
          ),
          if (errors[f.key] != null)
            Text(errors[f.key]!, style: TextStyle(color: bad)),
        ],
      );
    }
    return render(f);
  }

  Widget inlineFields() {
    final fields = form.fields;
    final farm = fields.any((f) => f.key == '原生自动战斗次数');
    final targets = <ProjectField>[],
        primary = <ProjectField>[],
        other = <ProjectField>[];
    final chapter = fields.where((f) => f.key == 'chapter').firstOrNull;
    for (final f in fields) {
      final k = f.key;
      if (const {'battle_mode', '主线-战斗方式', 'Free-战斗方式'}.contains(k) &&
          form.value(f) == 'native') {
        continue;
      }
      if (farm &&
          (k == 'chapter' ||
              k.startsWith('chaldea_gate_') ||
              chapter != null && k == form.value(chapter))) {
        targets.add(f);
      } else if (k == '吃苹果' ||
          k == '本次苹果使用上限' ||
          k == '消耗完后吃其他苹果' ||
          k.startsWith('苹果优先级') ||
          k == '铜苹果一次拉满' ||
          k == '原生自动战斗次数' ||
          k == '关前满绊处理' ||
          k == '原生自动战斗跳过剧情' && !farm ||
          k == '主线-推进上限' ||
          k == 'Free-战斗上限' ||
          k.endsWith('挑战次数上限')) {
        primary.add(f);
      } else {
        other.add(f);
      }
    }
    final battle = fields.any((f) => f.key == '吃苹果');
    final notice = switch (form.name) {
      '日常战斗' => '从游戏主页开始，按章节和关卡自动导航。',
      '迦勒底之门' => '从游戏主页进入迦勒底之门，请核对当天开放的副本。',
      '芥雏子学姐连续代打' => '活动本也能刷。请先进入助战、编队或战斗画面。周回以游戏中实际进入的副本为准。',
      '自动幕间副本' => '从幕间列表或已选小关开始。每个小关计一次，包含纯剧情关。',
      '强化从者' => '请核对目标从者和等级，强化会消耗经验卡、QP 和突破材料。',
      _ => projectNote(form.task['description']),
    };
    final showMore = battle && other.isNotEmpty;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 12,
      children: [
        if (notice.isNotEmpty) Text(notice, style: caption),
        if (busy) const LinearProgressIndicator(minHeight: 2),
        if (problem != null) ...[
          Text(problem!, style: TextStyle(color: bad)),
          TextButton(
            onPressed: busy
                ? null
                : () {
                    setState(() => busy = true);
                    load();
                  },
            child: const Text('重试'),
          ),
        ] else if (!busy || fields.isNotEmpty)
          AbsorbPointer(
            absorbing: busy,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              spacing: 12,
              children: [
                if (targets.isNotEmpty)
                  LayoutBuilder(
                    builder: (_, box) {
                      final n = box.maxWidth < 396 ? 1 : targets.length;
                      return Wrap(
                        spacing: 10,
                        children: [
                          for (final f in targets)
                            SizedBox(
                              width: (box.maxWidth - (n - 1) * 10) / n,
                              child: quickField(f),
                            ),
                        ],
                      );
                    },
                  ),
                for (final f in battle ? primary : fields) quickField(f),
                if (form.values['吃苹果'] == 'custom' &&
                    form.values['铜苹果一次拉满'] == 'Yes')
                  Text(
                    '每次使用游戏允许的最多数量，最后一场也会补满。',
                    style: TextStyle(color: amber),
                  ),
                if (showMore)
                  Tile(
                    tap: () => setState(() => expanded = !expanded),
                    padding: 8,
                    child: Row(
                      children: [
                        Icon(Icons.tune_rounded, color: sea, size: 18),
                        space,
                        Expanded(child: Text('编队与战斗设置', style: strong)),
                        Icon(expanded ? Icons.expand_less : Icons.expand_more),
                      ],
                    ),
                  ),
                if (showMore && expanded)
                  for (final f in other) render(f),
              ],
            ),
          ),

        FilledButton.icon(
          onPressed:
              busy ||
                  problem != null ||
                  widget.preview == null ||
                  form.runTarget?.valid == false
              ? null
              : save,
          icon: const Icon(Icons.fact_check_outlined, size: 20),
          label: Text(form.runTarget?.previewLabel ?? '预检任务'),
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    if (widget.inline) return inlineFields();
    final task = form.task, editor = form.name == projectEditor;
    final note = editor
        ? '启动将进入当前窗口内的编队工坊。停止旧版服务只适用于先前打开的网页编辑器。'
        : projectNote(task['description']);
    final list = form.fields
        .where(
          (f) => '${f.label} ${f.key} ${f.inputs.map(projectLabel).join(' ')}'
              .toLowerCase()
              .contains(query),
        )
        .toList();
    final browse = editor && form.values[editorOption] != 'stop';
    final firstError = form.fields
        .where((f) => errors.containsKey(f.key))
        .firstOrNull;
    return Dialog(
      backgroundColor: surface,
      insetPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 18),
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 604, maxHeight: 755),
        child: Padding(
          padding: const EdgeInsets.fromLTRB(18, 12, 18, 16),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      editor ? '编队工坊' : projectLabel(task),
                      style: heading,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  const CloseButton(),
                ],
              ),
              if (widget.restored)
                Text('已恢复暂存，保存前不影响组合。点「取消」放弃修改。', style: caption),
              if (form.fields.length >= 8 || query != '')
                Padding(
                  padding: const EdgeInsets.only(bottom: 8),
                  child: TextField(
                    controller: search,
                    decoration: InputDecoration(
                      hintText: '查找当前生效的参数',
                      prefixIcon: const Icon(Icons.search_rounded),
                      suffixIcon: query == ''
                          ? null
                          : IconButton(
                              tooltip: '清除筛选',
                              onPressed: () => setState(() {
                                query = '';
                                search.clear();
                              }),
                              icon: const Icon(Icons.close),
                            ),
                    ),
                    onChanged: (v) =>
                        setState(() => query = v.trim().toLowerCase()),
                  ),
                ),
              if (busy)
                const LinearProgressIndicator(minHeight: 2)
              else
                const Divider(height: 2),
              Flexible(
                child: AbsorbPointer(
                  absorbing: busy,
                  child: SingleChildScrollView(
                    controller: scroll,
                    child: Padding(
                      padding: const EdgeInsets.symmetric(vertical: 10),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        spacing: 8,
                        children: [
                          if (note.isNotEmpty && query == '')
                            Text(note, style: caption),
                          if (problem != null) ...[
                            Text(problem!, style: TextStyle(color: bad)),
                            TextButton(
                              onPressed: () {
                                setState(() => busy = true);
                                load();
                              },
                              child: const Text('重试'),
                            ),
                          ] else if (!busy && list.isEmpty)
                            Text(
                              query == '' ? '此任务无需额外配置。' : '未找到匹配的参数，请检查上级开关。',
                              style: caption,
                            )
                          else
                            for (final f in list) render(f),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
              const Divider(height: 14),
              if (firstError != null)
                InkWell(
                  onTap: () => setState(() {
                    search.text = firstError.key;
                    query = firstError.key.toLowerCase();
                  }),
                  child: Text(
                    '${firstError.label} · ${errors[firstError.key]}',
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(color: bad),
                  ),
                ),
              Wrap(
                alignment: WrapAlignment.end,
                spacing: 5,
                runSpacing: 4,
                children: [
                  if (form.fields.isNotEmpty)
                    TextButton(
                      onPressed: busy
                          ? null
                          : () {
                              setState(() {
                                form.values.clear();
                                search.clear();
                                query = '';
                                errors = {};
                                busy = true;
                                revision++;
                              });
                              load();
                            },
                      child: const Text('恢复默认'),
                    ),
                  TextButton(
                    onPressed: () {
                      widget.onCancel?.call();
                      Navigator.pop(context);
                    },
                    child: const Text('取消'),
                  ),
                  FilledButton(
                    onPressed: busy || problem != null ? null : save,
                    child: Text(
                      browse
                          ? '进入工坊'
                          : widget.editing
                          ? '保存更改'
                          : '加入组合',
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}
