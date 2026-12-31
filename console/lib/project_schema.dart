import 'dart:convert';

import 'run_target.dart';
import 'session.dart';
import 'tasks.dart';

const projectEditor = '打开编队与战斗编辑器';
const editorOption = '编队编辑器操作';
const maxProjectSteps = 100;

String projectLabel(Json item) {
  final name = item['name'] as String;
  final label = (item['label'] as String? ?? '')
      .replaceFirst(RegExp(r'^[^\p{L}\p{N}]+', unicode: true), '')
      .trim();
  return label.isEmpty ? name : label;
}

String projectNote(dynamic text) => (text as String? ?? '')
    .replaceAll(RegExp(r'<[^>]*>'), ' ')
    .replaceAllMapped(RegExp(r'\[([^\]]+)\]\([^)]+\)'), (m) => m[1]!)
    .replaceAll(RegExp(r'[*\x60]'), '')
    .replaceAll(RegExp(r'\s+'), ' ')
    .trim();

List<String> _strings(dynamic value) => (value as List? ?? []).cast<String>();

/// No confirmation, plan id or instance is ever stored in a draft.
Json projectRequest(List<Json> steps, List<Json> catalog) {
  if (steps.isEmpty || steps.length > maxProjectSteps) {
    throw const FormatException('一个组合可安排 1 到 100 步');
  }
  final available = {
    for (final task in catalog)
      if (task['available'] != false) task['name'],
  };
  final tasks = <Json>[];
  for (final step in steps) {
    final name = step['name'], options = step['options'];
    if (options is! Json) throw const FormatException('任务配置格式不正确');
    if (!available.contains(name)) {
      throw FormatException('「$name」不适用于当前实例，请先移除');
    }
    if (name == projectEditor && options[editorOption] != 'stop') {
      throw const FormatException('请从侧栏直接进入编队工坊');
    }
    tasks.add(copyJson({'name': name, 'options': options}));
  }
  return {
    'kind': 'project',
    'options': {'tasks': tasks},
  };
}

class ProjectCatalog {
  ProjectCatalog(this.workspace);
  final Workspace workspace;

  // The native endpoint caps page size at 50 and has a fixed number of
  // in-flight requests. Walk pages in order, including scan_select files.
  Future<Json> inspect({String? task, String? option}) async {
    final result = <Json>[];
    Json? first;
    for (int page = 1; ; page++) {
      final reply = await workspace.call('inspect_mxu_task', {
        'instance_id': 'native',
        'task': ?task,
        'option': ?option,
        'page_size': 50,
        'page': page,
      });
      if (reply['mode'] != 'native' ||
          (reply.containsKey('instance') &&
              reply['instance'] != workspace.alias)) {
        throw const FormatException('无法核对当前实例的任务目录');
      }
      first ??= reply;
      final batch = rows(reply['items']);
      if (reply['total'] != first['total'] ||
          reply['page'] != page ||
          batch.isEmpty && result.length < reply['total']) {
        throw const FormatException('任务目录已变化，请刷新后重试');
      }
      result.addAll(batch);
      if (result.length >= reply['total']) break;
    }
    return {...first, 'items': result};
  }

  Future<List<Json>> tasks() async => rows((await inspect())['items']);
}

class ProjectField {
  const ProjectField(this.spec, this.level, this.cases, this.inputs);
  final Json spec;
  final int level;
  final List<Json> cases, inputs;
  String get key => spec['name'];
  String get type => spec['type'] ?? 'select';
  bool get builtin => spec.containsKey('fields');
  bool get readOnly => key == 'connect_method' || key == 'manual_port';
  bool get enabled => spec['available'] != false;
  bool get checkbox => type == 'checkbox';
  bool get skillMode => key == '从者技能强化模式' || key == '从者追加技能强化模式';
  bool get needsTarget => key == '强化从者-全从者列表' || key.startsWith('强化从者-从者-');
  String get label =>
      builtin ? projectNote(spec['description']) : projectLabel(spec);
  bool permitted(Json row) =>
      spec['allowed'] == null ||
      (spec['allowed'] as List).contains(row['name']);
  dynamic get initial {
    final value = spec['default'];
    if (checkbox) return value ?? const <String>[];
    if (!builtin && type == 'switch' && value is bool) {
      return value ? 'Yes' : 'No';
    }
    if (type == 'select' && value is int) return '$value';
    return value;
  }

  List<Json> selected(dynamic value) {
    final names = checkbox ? _strings(value).toSet() : {value};
    return cases.where((e) => names.contains(e['name'])).toList();
  }

  factory ProjectField.builtIn(Json spec) {
    final fields = _strings(spec['fields']);
    return ProjectField(spec, 0, rows(spec['cases']), [
      if (spec['type'] == 'input')
        for (final name in fields)
          {
            'name': name,
            'label':
                const {
                  'title': '通知标题',
                  'body': '通知内容',
                  'sleep_time': '等待秒数',
                  'startup_delay': '延迟秒数',
                  'target_time': '本地时间',
                }[name] ??
                name,
            if (spec['default'] is int) 'pipeline_type': 'int',
          },
    ]);
  }

  String? validate(dynamic value, {required bool explicit}) {
    if (!enabled) return '当前区服不支持该条件，请调整上级选项';
    if (readOnly) return null;
    if (needsTarget && !explicit) return '请明确选择要强化的从者';
    if (skillMode && !explicit) return '请明确选择强化模式，避免默认升满全部技能';
    if (checkbox && _strings(value).length > 1000) return '最多可选择 1000 个候选';
    if (type == 'switch' && builtin) return value is bool ? null : '请选择开关状态';
    if (type == 'scan_select' && (value == null || value == '')) return null;
    if (type == 'input') {
      for (final input in inputs) {
        final name = input['name'];
        final raw = inputs.length == 1 ? value : (value as Json? ?? {})[name];
        final text = raw?.toString() ?? '';
        if (text.length > 8192 || text.contains('\x00')) return '输入内容过长或包含无效字符';
        if (name == 'chaldea_import_source' && text.trim().isEmpty) {
          return '请选择已保存的本机方案';
        }
        if (input['pipeline_type'] == 'int') {
          final n = int.tryParse(text.isEmpty ? '0' : text);
          if (n == null || n < -2147483648 || n > 2147483647) return '请输入整数';
        }
        if (name == 'native_strategy_overrides') {
          try {
            if (jsonDecode(text) is! Json) return '策略微调需填写 JSON 对象';
          } on FormatException {
            return '策略微调需填写 JSON 对象';
          }
        }
        if (input['verify'] is String) {
          RegExp? pattern;
          try {
            pattern = RegExp(input['verify']);
          } on FormatException {
            // Python-only regular expressions remain subject to the server check.
          }
          if (pattern != null &&
              pattern.matchAsPrefix(text)?.end != text.length) {
            return projectNote(input['pattern_msg']).isEmpty
                ? '请核对「${projectLabel(input)}」的格式'
                : projectNote(input['pattern_msg']);
          }
        }
      }
      return null;
    }
    if (!const {'checkbox', 'select', 'switch', 'scan_select'}.contains(type)) {
      return '当前版本不支持 $type 类型，请更新本机服务和控制台';
    }
    final chosen = selected(value);
    if (chosen.length != (checkbox ? _strings(value).length : 1)) {
      return '请从可用选项中选择';
    }
    if (chosen.any((e) => !permitted(e))) return '缺少本机授权，请选择已允许的操作';
    return null;
  }
}

/// Render only the selected branches. A large job may expose >1,000 fields in
/// total but fewer than 20 are active. The branch graph comes from cases,
/// not the truncated summary of parent links in the option index.
class ProjectForm {
  ProjectForm(this.catalog, this.task, {Json? initial, this.batchRuns = false})
    : values = copyJson(initial ?? {});
  final bool batchRuns;
  final ProjectCatalog catalog;
  final Json task;
  final Json values;
  final _cache = <String, Json>{};
  List<ProjectField> fields = [];
  String get name => task['name'];
  List<String>? _roots;

  Future<List<String>> _loadRoots() async {
    final fallback = _strings(task['options']);
    final api = catalog.workspace.api;
    if (api is! WorkshopGateway) return fallback;
    try {
      final metadata = await (api as WorkshopGateway).workshop(
        catalog.workspace.device,
        'projectMetadata',
        {'task': name},
      );
      if (metadata['task'] == name &&
          metadata['roots'] is List &&
          metadata['fields'] is Json) {
        final roots = List<String>.from(metadata['roots']);
        _cache.addAll((metadata['fields'] as Json).cast<String, Json>());
        return roots;
      }
    } on Exception {
      // Older agents still provide the paged native inspector. Never persist
      // a failed or stale task snapshot beyond the current edit dialog.
      _cache.clear();
    }
    return fallback;
  }

  RunTarget? get runTarget => batchRuns && values.containsKey('原生自动战斗次数')
      ? RunTarget('${values['原生自动战斗次数']}')
      : null;

  dynamic value(ProjectField field) {
    if (!values.containsKey(field.key)) return field.initial;
    if (batchRuns && field.key == '原生自动战斗次数') return runTarget!.batch;
    return values[field.key];
  }

  Future<void> resolve() async {
    final next = <ProjectField>[];
    final seen = <String>{};
    Future<void> follow(String key, int level) async {
      if (!seen.add(key)) return;
      final page = _cache[key] ??= await catalog.inspect(
        task: name,
        option: key,
      );
      final spec = page['option'] as Json;
      final input = spec['type'] == 'input';
      final field = ProjectField(
        spec,
        level,
        input ? [] : rows(page['items']),
        input ? rows(page['items']) : [],
      );
      next.add(field);
      if (!field.enabled) return;
      for (final row in field.selected(value(field))) {
        for (final child in _strings(row['option'])) {
          await follow(child, level + 1);
        }
      }
    }

    if (task['builtin'] == true) {
      final page = _cache[name] ??= await catalog.inspect(task: name);
      final all = rows(page['items']).map(ProjectField.builtIn).toList();
      final self = all
          .where((f) => _strings(f.spec['fields']).contains('self'))
          .firstOrNull;
      for (final field in all) {
        if (self != null &&
            value(self) == true &&
            _strings(field.spec['fields']).contains('program')) {
          continue;
        }
        next.add(field);
      }
    } else {
      final roots = _roots ??= await _loadRoots();
      for (final key in roots) {
        await follow(key, 0);
      }
    }
    fields = next;
  }

  Map<String, String> issues() {
    final result = <String, String>{};
    for (final field in fields) {
      final issue = field.validate(
        value(field),
        explicit: values.containsKey(field.key),
      );
      if (issue != null) result[field.key] = issue;
    }
    return result;
  }

  Json save() {
    final errors = issues();
    if (errors.isNotEmpty) throw FormatException(errors.values.first);
    final active = <String, dynamic>{};
    for (final field in fields) {
      if (!field.readOnly && values.containsKey(field.key)) {
        active[field.key] = value(field);
      }
    }
    return copyJson({'name': name, 'options': active});
  }
}
