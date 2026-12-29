import 'package:material_ui/material_ui.dart';

import 'project_schema.dart';
import 'session.dart';
import 'tasks.dart';
import 'widgets.dart';
import 'workshop/fields.dart' show footer, toggle;

Future<Json?> editProjectStep(
  BuildContext context,
  ProjectCatalog catalog,
  Json task, {
  Json? initial,
}) => showDialog<Json>(
  context: context,
  builder: (_) => _ProjectEditor(
    ProjectForm(catalog, task, initial: initial),
    editing: initial != null,
  ),
);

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

class _ProjectEditor extends StatefulWidget {
  const _ProjectEditor(this.form, {required this.editing});
  final ProjectForm form;
  final bool editing;
  @override
  State<_ProjectEditor> createState() => _ProjectEditorState();
}

class _ProjectEditorState extends State<_ProjectEditor> {
  ProjectForm get form => widget.form;
  Workspace get workspace => form.catalog.workspace;
  bool busy = true;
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
        query = '';
        search.clear();
      });
      return;
    }
    Navigator.pop(context, form.save());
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
    return Container(
      key: ValueKey((revision, f.key)),
      padding: EdgeInsets.only(left: f.level == 0 ? 0 : 12, top: 7, bottom: 8),
      decoration: f.level == 0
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

  @override
  Widget build(BuildContext context) {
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
                    onPressed: () => Navigator.pop(context),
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
