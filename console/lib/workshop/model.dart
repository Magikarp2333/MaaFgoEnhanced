import 'dart:convert';

import '../session.dart';
import '../tasks.dart';
import 'choices.dart';

const front = 'onFieldSvts', back = 'backupSvts';
const swapCodes = {20, 210, 440};

/// The original document is authoritative. Projections never serialize over it.
void checkShape(Json doc) {
  void ensure(bool ok, String key) {
    if (!ok) throw FormatException('$key 的格式有误。请检查原始 JSON。');
  }

  void maps(Json obj, List<String> keys) {
    for (final key in keys) {
      ensure(obj[key] == null || obj[key] is Json, key);
    }
  }

  maps(doc, ['team', 'delegate', 'maaAdvancedStrategy', 'maaBondRotation']);
  final team = doc['team'] as Json? ?? {};
  maps(team, ['mysticCode']);
  for (final key in [front, back]) {
    ensure(team[key] == null || team[key] is List, key);
    for (final m in team[key] ?? []) {
      ensure(m == null || m is Json, key);
      if (m == null) continue;
      maps(m, ['equip1', 'equip2', 'equip3', 'classBoardData']);
      for (final key in ['equip1', 'equip2', 'equip3']) {
        final candidates = m[key]?['candidates'];
        ensure(
          candidates == null ||
              candidates is List && candidates.every((c) => c is Json),
          '候选礼装',
        );
      }
      for (final k in ['skillLvs', 'appendLvs', 'skillIds']) {
        ensure(m[k] == null || m[k] is List, k);
      }
      for (final k in ['svtId', 'ceId']) {
        ensure(m[k] == null || m[k] is int, k);
      }
    }
  }
  ensure(doc['actions'] == null || doc['actions'] is List, 'actions');
  for (final a in doc['actions'] ?? []) {
    ensure(a is Json, 'actions');
    maps(a, ['options']);
    if (a['attacks'] != null) {
      ensure(
        a['attacks'] is List && (a['attacks'] as List).every((c) => c is Json),
        'attacks',
      );
    }
  }
  for (final a in doc['actions'] ?? []) {
    if (a['maaExtraTurns'] == null) continue;
    ensure(
      a['type'] == 'attack' && a['maaExtraTurns'] is List,
      'maaExtraTurns',
    );
    for (final node in a['maaExtraTurns']) {
      ensure(node is Json && node['actions'] is List, '额外回合');
      final steps = node['actions'] as List;
      ensure(
        steps.isNotEmpty &&
            steps.every((s) => s is Json && s['maaExtraTurns'] == null) &&
            steps.last['type'] == 'attack' &&
            steps.where((s) => s['type'] == 'attack').length == 1,
        '额外回合的结束攻击',
      );
      checkShape(node);
    }
  }
  final pairs = doc['delegate']?['replaceMemberIndexes'];
  ensure(pairs == null || pairs is List, 'replaceMemberIndexes');
}

class Catalog {
  Catalog(Json raw)
    : special = rows(raw['special']),
      scopes = raw['scopes'] ?? {},
      defaults = raw['defaults'],
      servants = rows(raw['servants']),
      equips = rows(raw['equips']),
      masters = rows(raw['mysticCodes']) {
    for (final s in servants) {
      for (final id in s['aliases'] ?? []) {
        byId[int.tryParse('$id')] = s;
      }
      byId[s['id']] = s;
    }
    for (final e in equips) {
      byCe[e['id']] = e;
    }
    for (final m in masters) {
      byMaster[m['id']] = m;
    }
  }
  final Json defaults, scopes;
  final List<Json> special;
  final List<Json> servants, equips, masters;
  final byId = <int?, Json>{}, byCe = <int, Json>{}, byMaster = <int, Json>{};

  String member(Json? m) {
    if (m == null) return '空位';
    if (isSupport(m) && !identified(m)) return '未指定助战';
    return byId[m['svtId']]?['name'] ?? '从者 #${m['svtId']}';
  }

  String equip(int? id) =>
      byCe[id]?['name'] ?? (id == null ? '未选礼装' : '礼装 #$id');
  ({int value, bool complete}) cost(Json doc) {
    var value = 0, complete = true;
    for (final m in members(doc).whereType<Json>()) {
      if (isSupport(m)) continue;
      final ids = [m['svtId'], ceOf(m)];
      for (final (i, id) in ids.indexed) {
        if (id == null || id == 0) continue;
        final forms = rows(byId[id]?['forms']);
        final form =
            forms
                .where((f) => f['tdId'] == m['tdId'] && m['tdId'] != null)
                .firstOrNull ??
            forms
                .where(
                  (f) =>
                      f['defaultForLimit'] == true &&
                      (f['limitCounts'] as List).contains(m['limitCount']),
                )
                .firstOrNull;
        final cost = (i == 0 ? form ?? byId[id] : byCe[id])?['cost'];
        if (cost is int) {
          value += cost;
        } else {
          complete = false;
        }
      }
    }
    return (value: value, complete: complete);
  }

  Json? skill(Json? m, int? index, {int? master}) {
    if (index == null || index < 0 || index > 2) return null;
    final record = master == null ? byId[m?['svtId']] : byMaster[master];
    if (record == null) return null;
    final sid = (m?['skillIds'] as List?)?.elementAtOrNull(index);
    if (sid is int && sid > 0) {
      final selected = rows(record['skillVariants'])
          .where((s) => s['id'] == sid)
          .firstOrNull;
      if (selected != null) return selected;
    }
    return rows(record['skills']).elementAtOrNull(index);
  }
}

bool isSupport(Json? m) =>
    const ['friend', 'npc', 'fixed'].contains(m?['supportType']);
int? ceOf(Json? member, [int slot = 1]) {
  final id =
      member?['equip$slot']?['id'] ?? (slot == 1 ? (member?['ceId']) : null);
  return id is int && id > 0 ? id : null;
}

bool identified(Json? m) => m?['svtId'] is int && m!['svtId'] > 0;
Json? visible(Json? m) {
  if (m == null || m.isEmpty) return null;
  if (!isSupport(m) || identified(m)) return m;
  if (m['starMapLevel'] != null || m['grandStarMapLevel'] != null) return m;
  if (m['supportType'] != 'friend') return null;
  if (ceOf(m) != null ||
      m['grandSvt'] == true &&
          (ceOf(m, 3) != null ||
              m['classBoardData']?['grandBondEquipSkillChange'] is bool)) {
    return m;
  }
  for (int i = 1; i <= 3; i++) {
    final candidates = m['equip$i']?['candidates'];
    if (candidates is List && candidates.isNotEmpty) return m;
  }
  return null;
}

List<Json?> members(Json doc, {bool raw = false}) => List.generate(6, (i) {
  final list = doc['team']?[i < 3 ? front : back] as List?;
  final m = list?.elementAtOrNull(i % 3) as Json?;
  return raw ? m : visible(m);
});
void setMember(Json doc, int index, Json? member) {
  final team = doc['team'] ??= <String, dynamic>{};
  team[front] ??= <dynamic>[null, null, null];
  team[back] ??= <dynamic>[null, null, null];
  final list = team[index < 3 ? front : back];
  while (list.length < 3) {
    list.add(null);
  }
  list[index % 3] = member;
}

void exchange(Json doc, int a, int b) {
  final slots = members(doc, raw: true);
  setMember(doc, a, slots[b]);
  setMember(doc, b, slots[a]);
}

void exchangeEquip(Json doc, int from, int to) {
  final list = members(doc), a = list[from], b = list[to];
  if (a == null || b == null || a == b) return;
  for (final key in [
    'equip1',
    'ceId',
    'ceLv',
    'ceLimitBreak',
    'maaEmptyEquip',
  ]) {
    final x = a[key];
    optional(a, key, b[key]);
    optional(b, key, x);
  }
  if (visible(a) == null || visible(b) == null) {
    throw const FormatException('仅礼装助战至少需要一件礼装');
  }
}

void optional(Json row, String key, Object? value) {
  if (value == null) {
    row.remove(key);
  } else {
    row[key] = value;
  }
}

bool changesServant(Json? old, Json selected, Catalog cat) {
  if (!identified(old)) return false;
  final id = old!['svtId'];
  return (cat.byId[id]?['id'] ?? id) !=
      (cat.byId[selected['id']]?['id'] ?? selected['id']);
}

Json replaceServant(Json? old, Json selected, Catalog cat) {
  final row = copyJson(
    old == null || !identified(old)
        ? <String, dynamic>{...cat.defaults['servant'] as Json, ...?old}
        : old,
  );
  final changed = changesServant(old, selected, cat);
  if (!identified(old) || changed) {
    for (final k in ['skillIds', 'tdId', 'limitCount', 'transformVal']) {
      row.remove(k);
    }
  }
  // An anonymous support can already have explicit requirements. Only clear
  // an identified servant's personal criteria on a real identity change.
  if (changed) {
    for (final k in [
      'maaCopyFace',
      'grandSvt',
      'maaVerifyGrand',
      'starMapLevel',
      'grandStarMapLevel',
      'classBoardData',
      'equip2',
      'equip3',
    ]) {
      row.remove(k);
    }
  }
  row['svtId'] = selected['id'];
  return row;
}

void setEquip(Json member, int slot, int? id) {
  final key = 'equip$slot';
  if (slot == 1) {
    if (id != null) {
      member.remove('maaEmptyEquip');
      final main = member['equip1'] ??= <String, dynamic>{};
      if (member['ceLv'] != null && !main.containsKey('lv')) {
        main['lv'] = member['ceLv'];
      }
      if (member['ceLimitBreak'] != null && !main.containsKey('limitBreak')) {
        main['limitBreak'] = member['ceLimitBreak'];
      }
    }
    for (final k in ['ceId', 'ceLv', 'ceLimitBreak']) {
      member.remove(k);
    }
  }
  if (id == null) {
    member.remove(key);
  } else {
    member[key] = {...?member[key] as Json?, 'id': id};
  }
}

class WorkshopModel {
  WorkshopModel(this.workspace);
  final Workspace workspace;
  bool get native => workspace.api is WorkshopGateway;
  Future<Json> tool(String name, [Json args = const {}]) {
    final api = workspace.api;
    if (api is! WorkshopGateway) throw const FormatException('本地工坊服务不可用');
    return (api as WorkshopGateway).workshop(workspace.device, name, args);
  }

  final preferences = <String, dynamic>{};
  bool preferencesLoaded = false;
  Json? bbc, pendingBbc;
  Future<Json> exportBbc() => workspace.call('export_bbc', {
    'data': document,
    if (bbc != null) 'sourceConfig': bbc,
  });
  Future<void> loadPreferences() async {
    if (!native || preferencesLoaded) return;
    final options = await tool('prefs');
    preferences.addAll(options);
    limit = preferences['limit'] ?? limit;
    preferencesLoaded = true;
  }

  Future<void> persistPreferences() async {
    if (!native || !preferencesLoaded) return;
    await tool('savePrefs', {
      for (final key in [
        'dark',
        'autoDraft',
        'cardRegion',
        'eventRegion',
        'thinking',
      ])
        if (preferences[key] != null) key: preferences[key],
      'limit': limit,
    });
  }

  Json? details;
  Future<Json>? _details;
  Future<Json> loadDetails() async {
    if (details != null) return details!;
    final cat = await loadCatalog();
    try {
      final result = await (_details ??= tool('catalogDetails'));
      for (final e in rows(result['equips'])) {
        cat.byCe[e['id']]?.addAll(e);
      }
      return details = result;
    } finally {
      _details = null;
    }
  }

  Future<void> reloadCatalog() async {
    final value = await workspace.api.catalog(workspace.device);
    catalog = Catalog(value);
    details = null;
  }

  Catalog? catalog;
  Future<Catalog>? _loading;
  Future<Catalog> loadCatalog() async {
    if (catalog != null) return catalog!;
    try {
      catalog = await (_loading ??= workspace.api
          .catalog(workspace.device)
          .then(Catalog.new));
      if (document.isEmpty) reset(catalog!.defaults['newBattle']);
      return catalog!;
    } finally {
      _loading = null;
    }
  }

  Json document = {};
  List<int>? original, pendingOriginal;
  String? source, hash;
  String draftId = requestId();
  int revision = 0, section = 0, slot = 0;
  int? _manualLimit;
  int get limit => _manualLimit ?? workspace.inventory['costMax'] ?? 117;
  set limit(int value) => _manualLimit = value;
  int? get manualLimit => _manualLimit;
  String _lastSave = '{}', _lastDraft = '';
  final _past = <Json>[], _future = <Json>[];
  bool get dirty => jsonEncode(document) != _lastSave;
  bool get atRisk => dirty && jsonEncode(document) != _lastDraft;
  bool get canUndo => _past.isNotEmpty;
  bool get canRedo => _future.isNotEmpty;
  bool get generated =>
      document.containsKey('_maaWeekly') || document.containsKey('_maaFarm');
  String get title {
    final name = document['team']?['name'];
    if (name is String &&
        name.trim().isNotEmpty &&
        (source == null || name != '未命名方案')) {
      return name;
    }
    return source == null ? '未命名方案' : titleOf({'name': source});
  }

  Json? report;

  void reset(Json value, {Json? record, Json? draft, bool imported = false}) {
    checkShape(value);
    document = copyJson(value);
    original = null;
    bbc = null;
    source = record?['name'] ?? draft?['sourceName'];
    hash = record?['hash'] ?? draft?['sourceHash'];
    _lastSave = draft != null || imported ? '' : jsonEncode(document);
    _lastDraft = draft == null ? '' : jsonEncode(document);
    draftId = draft?['id'] ?? requestId();
    revision = draft?['revision'] ?? 0;
    section = 0;
    slot = 0;
    report = null;

    _past.clear();
    _future.clear();
  }

  void edit(void Function(Json) change) {
    final next = copyJson(document);
    final cat = catalog;
    final answers = cat == null ? <Json, Choices>{} : captureChoices(next, cat);
    change(next);
    checkShape(next);
    if (cat != null && answers.isNotEmpty) {
      for (final e in captureChoices(next, cat).entries) {
        final before = answers[e.key];
        if (before != null) e.value.reconcile(before);
      }
    }
    applyDocument(next);
  }

  void applyDocument(Json compiled) {
    checkShape(compiled);
    final next = copyJson(compiled);
    if (jsonEncode(next) == jsonEncode(document)) return;
    if (_past.length >= 40) _past.removeAt(0);
    _past.add(document);
    _future.clear();
    document = next;
    report = null;
  }

  void undo({bool redo = false}) {
    final from = redo ? _future : _past, to = redo ? _past : _future;
    if (from.isEmpty) return;
    to.add(document);
    document = from.removeLast();
    report = null;
  }

  Future<void> open(String name) async {
    final row = await workspace.call('read_project', {'name': name});
    reset(row['data'], record: row);
  }

  Future<void> restore(String id) async {
    final row = await workspace.call('read_draft', {'id': id});
    reset(row['data'], draft: row);
  }

  void detachDraft() {
    draftId = requestId();
    revision = 0;
    _lastDraft = '';
  }

  Future<void>? _savingDraft;
  Future<void> saveDraft() async {
    if (_savingDraft != null) {
      await _savingDraft;
      if (!atRisk) return;
    }
    try {
      await (_savingDraft = _writeDraft());
    } finally {
      _savingDraft = null;
    }
  }

  Future<void> _writeDraft() async {
    final id = draftId, data = jsonEncode(document);
    final row = await workspace.call('save_draft', {
      'id': draftId,
      'revision': revision,
      'data': document,
      if (source != null) 'sourceName': source,
      if (hash != null) 'sourceHash': hash,
    });
    if (id != draftId) return;
    revision = row['revision'];
    _lastDraft = data;
  }

  Future<Json> validate() async =>
      report = await workspace.call('validate', {'data': document});
  Future<void> save(String name, {bool overwrite = false}) async {
    if (report?['valid'] != true) throw const FormatException('请先检查方案');
    if (overwrite &&
        (source == null || hash == null || source != name || generated)) {
      throw const FormatException('当前方案只能另存为新文件');
    }
    final result = await workspace.call(
      overwrite ? 'update_project' : 'create_project',
      {'name': name, 'data': document, if (overwrite) 'hash': hash},
    );
    source = result['name'];
    hash = result['hash'];
    _lastSave = jsonEncode(document);
    if (!overwrite) {
      draftId = requestId();
      revision = 0;
      _lastDraft = '';
    }

    await workspace.loadProjects();
  }
}
