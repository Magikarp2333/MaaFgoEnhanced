import 'dart:math';

import 'run_target.dart';
import 'session.dart';

enum Task {
  battle('同关周回', '从同关周回入口开始'),
  weekly('御主周常', '从国服终端首页开始'),
  rotate('满绊轮换', '从国服终端首页开始'),
  story('推进主线', '从主线地图或队伍页开始'),
  strengthen('强化关卡', '从强化列表、助战或队伍页开始'),
  scan('扫描 BOX', '从国服终端首页开始'),
  formation('自动编队', '从游戏编队页开始'),
  autoFarm('全自动周回', '选好关卡后，请回到国服终端首页再启动。');

  const Task(this.label, this.hint);
  final String label, hint;
  String get kind => switch (this) {
    Task.rotate || Task.autoFarm => 'farm_rotate',
    Task.strengthen => 'strengthening',
    Task.scan => 'inventory',
    _ => name,
  };
  bool get usesProject => this == battle || this == formation;
  bool get hasCount => this != scan && this != formation;
  bool get hasBudget => this == weekly || this == rotate || this == autoFarm;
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

String runKind(Json row) {
  if (row['kind'] == 'farm_rotate') {
    final strategy = row['autoStrategy'] ?? row['options']?['autoStrategy'];
    if (farmStrategies.containsKey(strategy)) return Task.autoFarm.label;
    if (row['ticketId'] != null && row['options'] == null) return '同关自动周回';
  }
  return kindName(row['kind']);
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
const farmStrategies = {'native': '通用挂机', 'speed': '效率优先', 'bond': '羁绊优先'};
const farmBondHint = '满足通关条件后，在 COST 上限内优先为自有从者配备羁绊加成礼装。';

typedef FarmSuggestion = ({Json stage, int count, Object scope});

/// A selection belongs to this instance only. Typing a new ID discards
/// everything inferred from the old card, including its storm pod allowance.
class AutoFarmDraft {
  String _strategy = 'native', quest = '', pods = '0';
  String _preferredStrategy = 'native';
  String cost = '', trials = '24', phaseText = '';
  String? enemyHash;
  String get strategy => _strategy;
  set strategy(String value) {
    if (value != _strategy) enemyHash = null;
    _preferredStrategy = _strategy = value;
  }

  Json? stage;
  bool recognize = true;
  int approvalRevision = 0;
  int? get phase => stage?['phase'] ?? int.tryParse(phaseText, radix: 10);

  void clearApprovals() {
    approvalRevision++;
    pods = '0';
    enemyHash = null;
  }

  void select(Json? value, {String? typed}) {
    stage = value;
    _strategy = _preferredStrategy;
    quest = typed ?? value?['questId']?.toString() ?? '';
    phaseText = '';
    clearApprovals();
  }

  bool get grand => stage?['kind'] == 'grand' || stage?['grandClass'] != null;
  bool get ordeal => stage?['warId'] == 401;
  bool get daily => stage?['kind'] == 'daily' || stage?['daily'] != null;
  bool supports(String mode) => mode == 'native' ? !grand : !daily && !ordeal;

  void chooseStage(Json? value) {
    select(value);
    // A stage-specific fallback must not replace the user's last choice.
    if (!supports(strategy)) _strategy = grand ? 'bond' : 'native';
  }

  bool get canUsePods =>
      stage == null || ordeal || grand && stage?['stormPods'] != 0;
  int get podLimit => int.tryParse(pods, radix: 10) ?? -1;
  String? get issue {
    if ((int.tryParse(quest, radix: 10) ?? 0) < 1) return '请先选择关卡或输入关卡 ID。';
    if (stage?['kind'] == 'event') {
      return '此活动本无法自动导航。请在游戏内进入助战页，再用「普通周回 → 当前关卡」接手。无限池请选用配好活动加成礼装的方案。';
    }
    if (!farmStrategies.containsKey(strategy)) return '请选择周回策略。';
    if (grand && strategy == 'native') return '冠位本请选择效率优先或羁绊优先。';
    if (daily && strategy != 'native') return '日常本请选择通用挂机。';
    if (ordeal && strategy != 'native') return '白纸化地球请选择通用挂机。';
    if (ordeal && (podLimit < 0 || podLimit > 9)) {
      return '白纸化地球仅使用库存风暴罐，上限应在 0 到 9 之间。';
    }
    if (canUsePods && (podLimit < 0 || podLimit > 999)) {
      return '风暴罐上限应在 0 到 999 之间。';
    }
    final limit = int.tryParse(cost, radix: 10) ?? 0;
    if (cost.isNotEmpty && (limit < 1 || limit > 300)) {
      return 'COST 上限应在 1 到 300 之间，留空自动计算。';
    }
    if (phaseText.isNotEmpty && (phase == null || phase! < 1 || phase! > 999)) {
      return '关卡小节应在 1 到 999 之间。';
    }
    if (strategy != 'native') {
      final n = int.tryParse(trials, radix: 10) ?? 0;
      if (n < 1 || n > 100) return '试算上限应在 1 到 100 之间。';
    }
    return null;
  }
}

Json safeLimits() => {
  'refills': <String, int>{},
  'flameLimits': <String, int>{},
  'seals': 0,
  'disableRecovery': true,
};

enum BattleResources { regular, naturalOnly, applesOnly }

// Verified teams remain locked unless the project list explicitly allows
// ordinary apples. Never infer a permission from a filename or a saved draft.
BattleResources battleResources(Json? item) => item?['naturalApOnly'] != true
    ? BattleResources.regular
    : item?['appleRefills'] == true
    ? BattleResources.applesOnly
    : BattleResources.naturalOnly;

const ordinaryApples = ['gold', 'silver', 'blue', 'copper'];

Json applePolicy(Json policy) => {
  for (final field in ['refills', 'refillReserves'])
    if (field == 'refills' || policy[field] != null)
      field: <String, dynamic>{
        for (final entry in (policy[field] as Json? ?? {}).entries)
          if (ordinaryApples.contains(entry.key)) entry.key: entry.value,
      },
};

class _TaskOptions {
  String countText = '1';
  String? budget;
  String bond = 'check', rotation = 'reserve';
  bool automatic = false;
  bool useCurrent = false;
}

/// One explicit shop authorization. Kept out of all saved task options.
class StormPodExchange {
  StormPodExchange._(this.binding);

  static const capacity = 9;
  static const price = 10;
  static const maxExchange = 40;
  static bool requested(Json plan) =>
      plan.containsKey('stormPodExchange') ||
      plan['policy']?['stormPodExchange'] != null ||
      plan['options']?['stormPodExchange'] != null;
  final Object binding;
  String text = '30';
  int get quantity => RegExp(r'^[0-9]+$').hasMatch(text)
      ? int.tryParse(text, radix: 10) ?? 0
      : 0;
  bool get valid => quantity >= 1 && quantity <= maxExchange;
  int get runs => capacity + quantity;
  int get cost => price * quantity;
}

class Draft {
  Draft({this.onSwitch});
  final void Function()? onSwitch;
  Task _task = Task.battle;
  String? _project;
  Task get task => _task;
  set task(Task value) {
    if (value != _task) onSwitch?.call();
    if (value != _task && _task == Task.autoFarm) autoFarm.clearApprovals();
    _task = value;
  }

  String? get project => _project;
  set project(String? value) {
    if (value != _project) onSwitch?.call();
    _project = value;
  }

  String quest = '', scope = 'main';
  Json? rotationStage;
  final autoFarm = AutoFarmDraft();
  Json? get selectedStage => switch (task) {
    Task.autoFarm => autoFarm.stage,
    Task.rotate when rotationStage?['questId'].toString() == quest =>
      rotationStage,
    _ => null,
  };

  int? get requiredAP {
    final price = selectedStage?['ap'];
    return price is int && price > 0 && target.valid ? price * count : null;
  }

  String? get budgetIssue {
    if (autoBudget && requiredAP == null) return null;
    final cap = int.tryParse(budget, radix: 10);
    if (cap == null || cap < 1 || cap > 99999) {
      return '自然 AP 上限应在 1 到 99999 之间。';
    }
    final total = requiredAP;
    if (total != null && total > cap) return '还差 ${total - cap} AP，请减少场数或调整上限。';
    return null;
  }

  // Reopening a task should restore its own settings, never the previous
  // task's large run count or the formation mode of a different project.
  final _options = <(Task, String?), _TaskOptions>{};
  (Task, String?) get _key => (task, task.usesProject ? project : null);
  _TaskOptions get _current => _options.putIfAbsent(_key, _TaskOptions.new);
  RunTarget get target =>
      RunTarget(_current.countText, allowBatches: task == Task.battle);
  set countText(String value) => _current.countText = value;
  int get count => target.batch;
  set count(int value) => countText = '$value';
  bool get autoBudget => _current.budget == null;
  void resetBudget() => _current.budget = null;
  String get budget => _current.budget ?? requiredAP?.toString() ?? '';
  set budget(String value) => _current.budget = value;
  String get bond => _current.bond;
  set bond(String value) => _current.bond = value;
  String get rotation => _current.rotation;
  set rotation(String value) => _current.rotation = value;
  bool get automatic => _current.automatic;
  set automatic(bool value) => _current.automatic = value;
  bool get useCurrent => _current.useCurrent;
  set useCurrent(bool value) => _current.useCurrent = value;

  void chooseProject(String name) {
    // The user can set a count before opening the picker for the first time.
    final pending = project == null ? _options.remove(_key) : null;
    project = name;
    if (pending != null) _options.putIfAbsent(_key, () => pending);
  }

  void forgetProject(String name) {
    _options.removeWhere((key, _) => key.$2 == name);
  }

  Json request(Json? selection, {int? exchangeRuns}) {
    if (task.usesProject &&
        (selection == null ||
            selection['hash'] == null ||
            selection['error'] != null)) {
      throw const FormatException('请先选择可用方案');
    }
    if (task.hasCount && exchangeRuns == null && !target.valid) {
      throw FormatException(
        task == Task.battle ? '请输入正整数场次' : '场次上限应在 1 到 999 之间',
      );
    }
    final ap = int.tryParse(budget) ?? 0;
    final id = int.tryParse(quest) ?? 0;
    if (task.hasBudget && budgetIssue != null) {
      throw FormatException(budgetIssue!);
    }
    if (task == Task.rotate && id < 1) {
      throw const FormatException('请输入要周回的关卡 ID');
    }
    if (task == Task.autoFarm && autoFarm.issue != null) {
      throw FormatException(autoFarm.issue!);
    }
    return {
      'kind': task.kind,
      if (task.usesProject) ...{
        'name': selection!['name'],
        'hash': selection['hash'],
      },
      'options': <String, dynamic>{
        if (task.hasCount) 'count': exchangeRuns ?? count,
        if (task.guarded) 'bondHandling': bond,
        if (task.hasBudget) ...{
          if (!autoBudget || requiredAP != null) 'maxAP': ap,
          'rotation': rotation,
        },
        if (task == Task.rotate) 'questId': id,
        if (task == Task.rotate && selectedStage != null)
          'phase': selectedStage!['phase'],
        if (task == Task.autoFarm) ...{
          'questId': int.parse(autoFarm.quest, radix: 10),
          'autoStrategy': autoFarm.strategy,
          if (autoFarm.phase case final int phase when phase > 0)
            'phase': phase,
          if (autoFarm.cost.isNotEmpty) 'costLimit': int.parse(autoFarm.cost),
          if (autoFarm.strategy != 'native') ...{
            if (autoFarm.trials != '24')
              'maxTrials': int.parse(autoFarm.trials),
            if (autoFarm.enemyHash != null)
              'jpEnemyHashes': {
                '${int.parse(autoFarm.quest)}': autoFarm.enemyHash,
              },
          },
          if (autoFarm.canUsePods && autoFarm.podLimit > 0)
            'maxStormPods': autoFarm.podLimit,
        },
        if (task == Task.scan) 'importScope': scope,
        if (task == Task.battle) ...{
          'automatic':
              selection?['grandStage'] != null || automatic && !useCurrent,
          'stopOnBondMax': true,
          'useCurrentTeam': selection?['grandStage'] == null && useCurrent,
          'limits': safeLimits(),
        },
      },
    };
  }
}

String nameFor(String alias) =>
    alias.replaceFirstMapped(RegExp(r'^mumu(\d+)$'), (m) => 'MuMu-${m[1]}');
String region(Json d) => d['layer'] == 'jp' ? '日服' : '国服';
String titleOf(Json item) => (item['name'] ?? item['project'] ?? runKind(item))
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
  late Draft draft = Draft(onSwitch: clearExchange);
  final projectDraft = <Json>[];
  final forms = <String, Json>{};
  // Session-only edits. None of these maps is merged into quickRequest.
  final transientForms = <String, Json>{};
  final taskInputs = <String, Json>{};
  // Numeric goals only. Never carry over approvals, quest choices or a
  // previous run's plan ID when offering the next batch.
  final _batches =
      <Object, ({String? run, String? ticket, BigInt remainder})>{};
  Object get battleKey => (selected?['name'], selected?['hash']);

  void rememberBatch(Object key, RunTarget? goal, Json receipt) {
    _batches.remove(key);
    if (goal == null || !goal.valid || !goal.exceedsBatch) return;
    if (receipt['runId'] == null && receipt['ticketId'] == null) return;
    _batches[key] = (
      run: receipt['runId'] as String?,
      ticket: receipt['ticketId'] as String?,
      remainder: goal.remaining,
    );
  }

  void forgetBatch(Object key) => _batches.remove(key);

  BigInt? completedRemainder(Object key) {
    final batch = _batches[key];
    if (batch == null || batch.run == null) return null;
    final run = history.where((r) => r['runId'] == batch.run).firstOrNull;
    if (run == null ||
        run['status'] != 'completed' ||
        run['completed'] != RunTarget.batchSize) {
      return null;
    }
    return batch.remainder;
  }

  // A string denotes a new step; an existing step is keyed by the step
  // object itself. Reordering and duplicating a step cannot move its edits.
  final stepInputs = <Object, Json>{};
  Object? battleEntry;
  String? dailyEntry;

  Object get draftScope => (
    device['instance'],
    device['layer'],
    device['device'],
    device['window'],
    inventory['account']?['tag'],
  );

  void resetInputs() {
    clearExchange();
    draft = Draft(onSwitch: clearExchange);
    battleEntry = null;
    dailyEntry = null;
    taskInputs.clear();
    _batches.clear();
    stepInputs.clear();
    transientForms.clear();
    projectDraft.clear();
    forms.clear();
    fusion.clear();
    clearLimits();
  }

  bool applyFarmSuggestion(FarmSuggestion suggestion) {
    if (suggestion.scope != draftScope ||
        device['layer'] != 'cn' ||
        suggestion.count < 1 ||
        suggestion.count > RunTarget.batchSize) {
      return false;
    }
    clearLimits();
    clearExchange();
    battleEntry = Task.autoFarm;
    draft
      ..task = Task.autoFarm
      ..count = suggestion.count
      ..resetBudget()
      ..rotation = 'reserve';
    draft.autoFarm
      ..recognize = false
      ..strategy = 'native'
      ..chooseStage(suggestion.stage);
    return true;
  }

  Json get jobProperties =>
      directory['preview_job']?['inputSchema']?['properties'] ?? {};
  Json get jobDefinitions => jobProperties['options']?['properties'] ?? {};

  StormPodExchange? _exchange;
  bool get canExchange {
    final item = selected;
    return draft.task == Task.battle &&
        device['layer'] == 'cn' &&
        item?['name'] is String &&
        item?['hash'] is String &&
        item?['error'] == null &&
        item?['grandStage']?['stormPods'] == 1 &&
        jobDefinitions['stormPodExchange'] is Json;
  }

  void _checkExchangeBinding() {
    if (_exchange != null &&
        (!canExchange || _exchange!.binding != (draftScope, battleKey))) {
      clearExchange();
    }
  }

  StormPodExchange? get exchange {
    _checkExchangeBinding();
    return _exchange;
  }

  void clearExchange() => _exchange = null;
  void enableExchange() {
    if (canExchange) _exchange = StormPodExchange._((draftScope, battleKey));
  }

  bool matchesExchange(Json preview) {
    final current = exchange;
    final policy = preview['policy'];
    return current != null &&
        current.valid &&
        preview['kind'] == 'battle' &&
        (preview['layer'] ?? 'cn') == 'cn' &&
        preview['recoveryFrom'] == null &&
        (preview['name'], preview['hash']) == battleKey &&
        preview['count'] == current.runs &&
        policy?['maxStormPods'] == current.runs &&
        (preview['options']?['stormPodExchange'] ?? current.quantity) ==
            current.quantity &&
        policy?['stormPodExchange'] == current.quantity &&
        policy?['maxManaPrisms'] == current.cost;
  }

  Json? _allowance;
  Json? limitsFor(Json? item) {
    final binding = _allowance;
    if (binding == null ||
        item == null ||
        binding['scope'] != draftScope ||
        binding['mode'] != battleResources(item) ||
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
    final mode = battleResources(item);
    if (mode == BattleResources.naturalOnly) {
      throw const FormatException('此验证方案仅用自然 AP');
    }
    if (mode == BattleResources.applesOnly) {
      final refills = applePolicy(limits)['refills'] as Json;
      if (!refills.values.any((v) => v is int && v > 0)) {
        clearLimits();
        return;
      }
      limits = {...safeLimits(), 'refills': refills};
    }
    _allowance = {
      'name': item['name'],
      'hash': item['hash'],
      'mode': mode,
      'scope': draftScope,
      'limits': limits,
    };
  }

  String formKey(String kind, {bool quick = false, Json? project}) {
    final key = quick ? 'quick-$kind' : 'job-$kind';
    if (kind != 'battle' && kind != 'formation') return key;
    final item = project ?? (quick ? selected : null);
    return '$key:${item?['name']}:${item?['hash']}';
  }

  Json quickRequest() {
    if (draft.task == Task.autoFarm) {
      if (device['layer'] != 'cn') throw const FormatException('全自动周回仅支持国服。');
      // Never merge a saved farm_rotate form, battle file or refill budget.
      return draft.request(null);
    }
    final current = exchange;
    if (current != null && !current.valid) {
      throw const FormatException(
        '风暴罐兑换上限应在 1 到 ${StormPodExchange.maxExchange} 之间',
      );
    }
    final req = draft.request(selected, exchangeRuns: current?.runs);
    final options = req['options'] as Json;
    options.addAll(forms[formKey(draft.task.kind, quick: true)] ?? {});
    options.remove('autoStrategy');
    options.remove('stormPodExchange');
    if (draft.task == Task.battle) {
      options['limits'] = limitsFor(selected) ?? safeLimits();
      if (current != null) {
        options['stormPodExchange'] = current.quantity;
        options['count'] = options['maxStormPods'] = current.runs;
      }
      if (selected?['grandStage'] != null) {
        options['stopOnBondMax'] = true;
        options.remove('spectrumAlpha');
      }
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
      final before = draftScope;
      inventory = await call('inventory');
      if (draftScope != before) resetInputs();
    });
    warning = warnings.isEmpty ? null : warnings.join('\n');
    loaded = true;
  }

  String? libraryWarning;
  Future<void> loadProjects() async {
    final list = await call('projects');
    final updated = rows(list['battles']).toList()
      ..sort(
        (a, b) => (b['modifiedAt'] ?? '').toString().compareTo(
          (a['modifiedAt'] ?? '').toString(),
        ),
      );
    final versions = {for (final item in updated) item['name']: item['hash']};
    for (final previous in projects) {
      final name = previous['name'];
      if (name is String && versions[name] != previous['hash']) {
        forgetBatch((name, previous['hash']));
        draft.forgetProject(name);
        if (limitsFor(previous) != null) clearLimits();
      }
    }
    projects = updated;
    _checkExchangeBinding();
    libraryWarning = list['warning'];
  }

  Future<void> loadHistory() async {
    final log = await call('job_history', {'limit': 100});
    history = rows(log['runs']);
    if (_batches.isEmpty) return;
    final tickets = rows(log['tickets']);
    _batches.updateAll((key, batch) {
      if (batch.run != null) return batch;
      final ticket = tickets
          .where((t) => t['ticketId'] == batch.ticket)
          .firstOrNull;
      return (
        run: ticket?['runId'] as String?,
        ticket: batch.ticket,
        remainder: batch.remainder,
      );
    });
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
    final exchanging = StormPodExchange.requested(preview);
    if (queue && exchanging) {
      throw const FormatException('自动清空风暴罐仅支持立即启动，不能排队。');
    }
    if (exchanging && !matchesExchange(preview)) {
      throw const FormatException('风暴罐兑换授权已变化，请重新预检');
    }
    clearExchange();
    if (kind == 'farm_rotate') draft.autoFarm.clearApprovals();
    if (!exchanging &&
        (kind == 'battle' || kind == 'farm_rotate') &&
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
