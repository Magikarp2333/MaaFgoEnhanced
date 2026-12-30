import 'dart:math';

import 'session.dart';

enum Task {
  battle('同关周回', '从同关周回入口开始'),
  weekly('御主周常', '从国服终端首页开始'),
  rotate('满绊轮换', '从国服终端首页开始'),
  story('推进主线', '从主线地图或队伍页开始'),
  strengthen('强化关卡', '从强化列表、助战或队伍页开始'),
  scan('扫描 BOX', '从国服终端首页开始'),
  formation('自动编队', '从游戏编队页开始');

  const Task(this.label, this.hint);
  final String label, hint;
  String get kind => switch (this) {
    Task.rotate => 'farm_rotate',
    Task.strengthen => 'strengthening',
    Task.scan => 'inventory',
    _ => name,
  };
  bool get usesProject => this == battle || this == formation;
  bool get hasCount => this != scan && this != formation;
  bool get hasBudget => this == weekly || this == rotate;
  bool get guarded => this == story || this == strengthen;
}

String kindName(dynamic kind) {
  for (final t in Task.values) {
    if (kind == t.kind) return t.label;
  }
  return const {
        'project': '组合任务',
        'mine': '挖矿',
        'ooku': '大奥',
        'tower': '爬塔',
        'chocolate': '巧克力兑换',
      }[kind] ??
      '原生任务';
}

const scopes = {
  'main': '完整导入一轮',
  'resume': '继续上次导入',
  'bind': '核验并切换账号',
  'bind_legacy': '首次绑定并接续本机旧库',
  'levels': '从者等级与再临',
  'stats': '宝具等级与芙芙',
  'skills': '主动技能',
  'append': '追加技能',
  'equips': '概念礼装',
  'mystic': '御主礼装',
};
const bonds = {
  'check': '满绊时停止',
  'reserve': '只换后排，前排满绊时停止',
  'box': '从 BOX 选择替补',
};
const rotations = {'reserve': '优先调整后排', 'replan': '重新搜索队伍'};

class Draft {
  Task task = Task.battle;
  String? project;
  int count = 1;
  String budget = '40',
      quest = '',
      bond = 'check',
      rotation = 'reserve',
      scope = 'main';
  bool automatic = false;
  bool useCurrent = false;

  Json request(Json? selection) {
    if (task.usesProject &&
        (selection == null ||
            selection['hash'] == null ||
            selection['error'] != null)) {
      throw const FormatException('请先选择可用方案');
    }
    if (task.hasCount && (count < 1 || count > 999)) {
      throw const FormatException('场次上限应在 1 到 999 之间');
    }
    final ap = int.tryParse(budget) ?? 0;
    final id = int.tryParse(quest) ?? 0;
    if (task.hasBudget && (ap < 1 || ap > 99999)) {
      throw const FormatException('自然 AP 上限应在 1 到 99999 之间');
    }
    if (task == Task.rotate && id < 1) {
      throw const FormatException('请输入要周回的关卡 ID');
    }
    return {
      'kind': task.kind,
      if (task.usesProject) ...{
        'name': selection!['name'],
        'hash': selection['hash'],
      },
      'options': <String, dynamic>{
        if (task.hasCount) 'count': count,
        if (task.guarded) 'bondHandling': bond,
        if (task.hasBudget) ...{'maxAP': ap, 'rotation': rotation},
        if (task == Task.rotate) 'questId': id,
        if (task == Task.scan) 'importScope': scope,
        if (task == Task.battle) ...{
          'automatic': automatic && !useCurrent,
          'stopOnBondMax': true,
          'useCurrentTeam': useCurrent,
          'limits': {
            'refills': <String, int>{},
            'flameLimits': <String, int>{},
            'seals': 0,
            'disableRecovery': true,
          },
        },
      },
    };
  }
}

String nameFor(String alias) =>
    alias.replaceFirstMapped(RegExp(r'^mumu(\d+)$'), (m) => 'MuMu-${m[1]}');
String region(Json d) => d['layer'] == 'jp' ? '日服' : '国服';
String titleOf(Json item) =>
    (item['name'] ?? item['project'] ?? kindName(item['kind']))
        .toString()
        .replaceFirst(RegExp(r'\.json$', caseSensitive: false), '');
String message(Object e) => e.toString().replaceFirst(
  RegExp(r'^(FormatException|Bad state|Exception|TimeoutException): '),
  '',
);
String labelOf(String? s) =>
    const {
      'idle': '空闲',
      'starting': '启动中',
      'queued': '排队中',
      'running': '运行中',
      'stopping': '停止中',
      'stopped': '已停止',
      'completed': '已完成',
      'failed': '失败',
      'rejected': '被拒绝',
      'external_busy': '外部占用',
      'lock_unavailable': '无法核实',
      'unreachable': '离线',
      'cancelled': '已取消',
      'expired': '已过期',
      'unconfirmed': '待核对',
    }[s] ??
    '待核对';
bool running(Json data) =>
    const {'starting', 'running', 'stopping'}.contains(data['status']) ||
    data['cleanupPending'] == true;
bool pending(Json data) => data['ticket']?['status'] == 'queued';
String stateOf(Json data) {
  if (data['externalBusy'] == true) return '外部占用';
  if (data['lockUnavailable'] == true) return '无法核实';
  if (data['cleanupPending'] == true) return '清理中';
  if (pending(data)) return '排队中';
  if (const {'completed', 'failed', 'stopped'}.contains(data['status'])) {
    return '空闲';
  }
  return labelOf(data['status']);
}

String requestId() {
  final rng = Random.secure();
  return List.generate(
    16,
    (_) => rng.nextInt(256).toRadixString(16).padLeft(2, '0'),
  ).join();
}

class Workspace {
  Workspace(this.api, this.multi, this.device);
  final Gateway api;
  final bool multi;
  Json device;
  final draft = Draft();
  final projectDraft = <Json>[];
  final forms = <String, Json>{};
  Json? _allowance;
  Json? limitsFor(Json? item) {
    final binding = _allowance;
    if (binding == null ||
        item == null ||
        item['name'] != binding['name'] ||
        item['hash'] != binding['hash']) {
      return null;
    }
    return binding['limits'] as Json;
  }

  void clearLimits() => _allowance = null;
  void setLimits(Json item, Json limits) {
    if (item['hash'] == null || item['name'] == null) {
      throw const FormatException('请重新选择方案');
    }
    _allowance = {'name': item['name'], 'hash': item['hash'], 'limits': limits};
  }

  String formKey(String kind, {bool quick = false, Json? project}) {
    final key = quick ? 'quick-$kind' : 'job-$kind';
    if (kind != 'battle' && kind != 'formation') return key;
    final item = project ?? (quick ? selected : null);
    return '$key:${item?['name']}:${item?['hash']}';
  }

  Json quickRequest() {
    final req = draft.request(selected);
    final options = req['options'] as Json;
    options.addAll(forms[formKey(draft.task.kind, quick: true)] ?? {});
    if (draft.task == Task.battle && limitsFor(selected) != null) {
      options['limits'] = limitsFor(selected);
    }
    return req;
  }

  final fusion = <String, dynamic>{};
  Json runtime = {};
  Map<String, Json> directory = {};
  Future<Map<String, Json>> toolSchemas() async {
    final client = api;
    if (directory.isEmpty && client is ToolDirectory) {
      directory = await (client as ToolDirectory).toolSchemas();
    }
    return directory;
  }

  Future<void> discover() async {
    await toolSchemas();
    if (api is ToolDirectory && runtime.isEmpty) {
      final result = await call('capabilities');
      runtime = result;
    }
  }

  Json inventory = {}, progress = {};
  List<Json> projects = [], history = [];
  String? warning;
  bool loaded = false;
  String get alias => device['instance'];
  String get name => nameFor(alias);
  Json? get selected =>
      projects.where((p) => p['name'] == draft.project).firstOrNull;
  Future<Json> call(String name, [Json args = const {}]) {
    final client = api;
    if (client is LocalSession &&
        (name == 'get_quest' ||
            name == 'estimate_damage' ||
            name == 'search' && args['kind'] == 'quest')) {
      return client.workshop(device, 'publicLookup', {
        'tool': name,
        'args': args,
      });
    }
    return api.call(name, {...args, if (multi) 'instance': alias});
  }

  Future<void> load() async {
    final warnings = <String>[];
    Future<void> read(String key, Future<void> Function() load) async {
      try {
        await load();
      } catch (e) {
        warnings.add('$key读取失败，${message(e)}');
      }
    }

    await read('任务目录', discover);
    await read('运行记录', loadHistory);
    await read('方案库', loadProjects);
    if (libraryWarning != null) warnings.add(libraryWarning!);
    await read('BOX', () async {
      inventory = await call('inventory');
    });
    warning = warnings.isEmpty ? null : warnings.join('\n');
    loaded = true;
  }

  String? libraryWarning;
  Future<void> loadProjects() async {
    final list = await call('projects');
    projects = rows(list['battles']).toList()
      ..sort(
        (a, b) => (b['modifiedAt'] ?? '').toString().compareTo(
          (a['modifiedAt'] ?? '').toString(),
        ),
      );
    libraryWarning = list['warning'];
  }

  Future<void> loadHistory() async {
    history = rows((await call('job_history', {'limit': 100}))['runs']);
  }

  String? lastRequestId;
  Future<Json> submit(Json preview, bool queue) async {
    if (preview['canStart'] != true ||
        preview['planId'] is! String ||
        (preview['planId'] as String).trim().isEmpty ||
        preview['blockers'] is! List ||
        (preview['blockers'] as List).isNotEmpty ||
        (multi && preview['instance'] != alias) ||
        (queue && !multi)) {
      throw const FormatException('请为当前实例重新预检');
    }
    // A storm pod limit only applies to this batch, including queued jobs.
    final kind = preview['kind'];
    if ((kind == 'battle' || kind == 'farm_rotate') &&
        preview['policy']?['maxStormPods'] != null) {
      for (final quick in [false, true]) {
        forms[formKey(kind, quick: quick, project: preview)]?.remove(
          'maxStormPods',
        );
      }
    }
    lastRequestId = requestId();
    return call(queue ? 'enqueue_job' : 'start_job', {
      'planId': preview['planId'],
      'request_id': lastRequestId,
    });
  }
}
