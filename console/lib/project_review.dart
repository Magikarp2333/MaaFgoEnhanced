import 'dart:convert';

import 'package:material_ui/material_ui.dart';

import 'project_schema.dart';
import 'session.dart';
import 'tasks.dart' show message;
import 'widgets.dart';
import 'workshop/fields.dart' show sheet;

/// Resolve against the current task catalogue. A closed editor may contain
/// invalid text or fields that no longer belong to the selected branch.
class PendingStep {
  PendingStep(
    this.index,
    this.step,
    this.pending,
    ProjectCatalog catalog,
    Json task,
  ) : form = ProjectForm(catalog, task, initial: pending);

  final int index;
  final Json step, pending;
  final ProjectForm form;
  Json? checked;
  String? problem;

  Future<void> check() async {
    try {
      await form.resolve();
      final issues = form.issues();
      if (issues.isNotEmpty) {
        final field = form.fields.firstWhere((f) => issues.containsKey(f.key));
        problem = '${field.label} · ${issues[field.key]}';
        return;
      }
      final value = form.save();
      if (form.name == projectEditor &&
          value['options'][editorOption] != 'stop') {
        problem = '请在编队工坊中打开编辑器。组合只支持停止旧版服务。';
        return;
      }
      checked = value;
    } catch (e) {
      problem = message(e);
    }
  }

  List<String> changes() {
    final Json saved = step['options'];
    final Json next = checked?['options'] ?? pending;
    final fields = {for (final f in form.fields) f.key: f};
    final result = <String>[];
    for (final key in {...saved.keys, ...next.keys}) {
      final field = fields[key];
      final label = field?.label ?? key;
      if (jsonEncode(saved[key]) == jsonEncode(next[key])) continue;
      String describe(Json values) {
        if (!values.containsKey(key)) {
          if (field == null && checked != null) return '不再生效';
          return '默认';
        }
        final value = values[key];
        if (value is Json) {
          final labels = {
            for (final input in field?.inputs ?? <Json>[])
              input['name']: projectLabel(input),
          };
          return value.entries
              .map((e) => '${labels[e.key] ?? e.key} ${e.value}')
              .join('、');
        }
        if (field?.type == 'switch') {
          if (value == true || value == 'Yes') return '开启';
          if (value == false || value == 'No') return '关闭';
        }
        if (field != null &&
            field.cases.isNotEmpty &&
            (!field.checkbox ||
                value is List && value.every((e) => e is String))) {
          final labels = field.selected(value).map(projectLabel);
          if (labels.isNotEmpty) return labels.join('、');
        }
        return switch (value) {
          '' => '留空',
          List items => items.isEmpty ? '未选择' : items.join('、'),
          _ => '$value',
        };
      }

      result.add('$label　${describe(saved)} → ${describe(next)}');
    }
    return result.isEmpty ? ['当前生效的参数与已保存值一致。'] : result;
  }
}

typedef StepDecision = ({int? edit, bool apply});

Future<StepDecision?> reviewSteps(
  BuildContext context,
  List<PendingStep> edits, {
  required bool copying,
}) {
  // The inspector limits concurrent calls. Stop loading if this sheet closes.
  Future<void> check(BuildContext ctx) async {
    for (final edit in edits) {
      if (!ctx.mounted) break;
      await edit.check();
    }
  }

  Future<void>? loading;
  return sheet<StepDecision>(
    context,
    '核对未应用的修改',
    (ctx, _) => FutureBuilder<void>(
      future: loading ??= check(ctx),
      builder: (_, snapshot) {
        if (snapshot.connectionState != ConnectionState.done) {
          return const LinearProgressIndicator();
        }
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              copying ? '已保存值 → 暂存值。应用后，原步骤和副本都会使用新值。' : '已保存值 → 暂存值。预检不会启动任务。',
              style: caption,
            ),
            for (final edit in edits) ...[
              const Divider(height: 22),
              Text(
                '第 ${edit.index + 1} 步 · ${projectLabel(edit.form.task)}',
                style: strong,
              ),
              for (final line in edit.changes()) Text(line),
              if (edit.problem != null)
                Text(edit.problem!, style: TextStyle(color: bad)),
              Align(
                alignment: Alignment.centerRight,
                child: TextButton(
                  onPressed: () =>
                      Navigator.pop(ctx, (edit: edit.index, apply: false)),
                  child: const Text('继续修改'),
                ),
              ),
            ],
            Text('选择已保存值会保留原步骤的暂存，稍后仍可修改。', style: caption),
            gap,
            Wrap(
              alignment: WrapAlignment.end,
              spacing: 8,
              runSpacing: 6,
              children: [
                OutlinedButton(
                  onPressed: () => Navigator.pop<StepDecision>(ctx, (
                    edit: null,
                    apply: false,
                  )),
                  child: Text(copying ? '复制已保存值' : '按已保存值预检'),
                ),
                FilledButton(
                  onPressed: edits.every((e) => e.checked != null)
                      ? () => Navigator.pop<StepDecision>(ctx, (
                          edit: null,
                          apply: true,
                        ))
                      : null,
                  child: Text(copying ? '应用暂存并复制' : '应用暂存并预检'),
                ),
              ],
            ),
          ],
        );
      },
    ),
  );
}
