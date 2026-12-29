import '../session.dart';
import 'model.dart';

class Actor {
  const Actor(this.member, this.slot);
  final Json member;
  final int slot;
  int? get id => identified(member) ? member['svtId'] : null;
  Json get binding => {'initialSlot': slot, 'svtId': id};
}

Json automaticAttack() => {'type': 'attack', 'attacks': <dynamic>[]};
int? masterId(Json doc) {
  final id = doc['team']?['mysticCode']?['mysticCodeId'];
  return id is int ? id : null;
}

bool swaps(Json doc, Json action) =>
    swapCodes.contains(masterId(doc)) &&
    action['type'] == 'skill' &&
    action['svt'] == null &&
    action['skill'] == 2;
typedef Span = ({int start, int end, bool attack});

List<Span> turns(Json doc) {
  final result = <Span>[];
  var first = 0;
  final actions = rows(doc['actions']);
  for (final (i, a) in actions.indexed) {
    if (a['type'] == 'attack') {
      result.add((start: first, end: i, attack: true));
      first = i + 1;
    }
  }
  if (first < actions.length) {
    result.add((start: first, end: actions.length, attack: false));
  }
  return result;
}

int swapIndex(Json doc, int index) =>
    rows(doc['actions']).take(index).where((a) => swaps(doc, a)).length;
List? swapAt(Json doc, int index) {
  final value = (doc['delegate']?['replaceMemberIndexes'] as List?)
      ?.elementAtOrNull(swapIndex(doc, index));
  return value is List &&
          value.length == 2 &&
          value[0] is int &&
          value[1] is int
      ? value
      : null;
}

List<Actor?> actorsAt(Json doc, int index) {
  var party = members(doc);
  if (doc['_source'] != 'bbc' &&
      doc['minBuild'] is int &&
      doc['appBuild'] is int) {
    final positions = [
      for (int i = 0; i < 6; i++)
        if (party[i] != null) i,
    ].take(3).toList();
    if (positions.isNotEmpty) {
      final ordered = [
        for (final i in positions) party[i],
        if (positions.length == 3) ...party.skip(positions.last + 1),
      ];
      party = List.generate(6, (i) => ordered.elementAtOrNull(i));
    }
  }
  final actors = <Actor?>[
    for (final (i, m) in party.indexed) m == null ? null : Actor(m, i),
  ];
  advance(actors, doc, index);
  return actors;
}

void advance(List<Actor?> actors, Json doc, int index) {
  for (final (i, a) in rows(doc['actions']).take(index).indexed) {
    if (swaps(doc, a)) {
      final pair = swapAt(doc, i);
      if (pair == null) continue;
      final int from = pair[0], to = pair[1] < 3 ? pair[1] + 3 : pair[1];
      if (from < 0 || from >= 3 || to < 3 || to >= 6) continue;
      final x = actors[from];
      actors[from] = actors[to];
      actors[to] = x;
    } else if (a['type'] == 'retire') {
      final slot = a['svt'];
      final incoming = actors.indexWhere((e) => e != null, 3);
      if (slot is! int || slot < 0 || slot > 2 || incoming < 0) continue;
      actors[slot] = actors.removeAt(incoming);
      actors.add(null);
    }
  }
}

List<Actor?> branchActors(Json root, int end, int extra, int index) {
  final actors = actorsAt(root, end);
  final children = rows(root['actions'][end]['maaExtraTurns']);
  for (int i = 0; i <= extra; i++) {
    final child = children[i];
    advance(actors, {
      ...child,
      'team': root['team'],
    }, i == extra ? index : child['actions'].length);
  }
  return actors;
}

// Keep the rules aligned with main attacks. Extra turns have their own delegate.
void resizeTactics(Json doc, int count, {int? remove}) {
  final rules = doc['delegate']?['maaTactics'];
  if (rules == null) return;
  if (remove != null && count == 1) {
    throw const FormatException('请先移除动态策略，再删除最后一回合。');
  }
  final entries = rules['turns'] as List? ?? [];
  final waves = rules['waves'] as List? ?? [];
  if (entries.length > count ||
      waves.isNotEmpty &&
          waves.fold<int>(0, (sum, n) => sum + (n as int)) != count) {
    throw const FormatException('请先核对动态策略的波次分配。');
  }
  if (remove != null && remove < entries.length) entries.removeAt(remove);
  if (waves.isEmpty) return;
  if (remove == null) {
    if (waves.last >= 100) throw const FormatException('每面最多 100 回合。');
    waves.last = waves.last + 1;
  } else {
    int total = 0;
    final i = waves.indexWhere((n) => (total += n as int) > remove);
    waves[i]--;
  }
}

void insertStep(Json doc, int index, Json action, {List<int>? replacement}) {
  if (swaps(doc, action)) {
    if (replacement == null) throw const FormatException('请选择换人双方');
    final delegate = doc['delegate'] ??= <String, dynamic>{};
    final pairs = delegate['replaceMemberIndexes'] ??= <dynamic>[];
    final at = swapIndex(doc, index);
    if (at > pairs.length) throw const FormatException('原有的换人数据不完整，请先补全。');
    pairs.insert(at, replacement);
  }
  (doc['actions'] ??= <dynamic>[]).insert(index, action);
}

void deleteStep(Json doc, int index) {
  final raw = doc['actions'] as List;
  if (swaps(doc, raw[index])) {
    final idx = swapIndex(doc, index);
    final pairs = doc['delegate']?['replaceMemberIndexes'] as List?;
    if (pairs != null && idx < pairs.length) pairs.removeAt(idx);
  }
  raw.removeAt(index);
}

void moveStep(Json doc, int index, int dest) {
  final raw = doc['actions'] as List;
  if ((index - dest).abs() != 1 ||
      raw[index]['type'] == 'attack' ||
      raw[dest]['type'] == 'attack') {
    throw const FormatException('只能在同回合内调整步骤');
  }
  if (swaps(doc, raw[index]) && swaps(doc, raw[dest])) {
    final pairs = doc['delegate']?['replaceMemberIndexes'] as List?;
    final from = swapIndex(doc, index), to = swapIndex(doc, dest);
    if (pairs == null || from >= pairs.length || to >= pairs.length) {
      throw const FormatException('原换人配置不完整');
    }
    pairs.insert(to, pairs.removeAt(from));
  }
  raw.insert(dest, raw.removeAt(index));
}

const cardLabels = {1: '蓝卡', 2: '红卡', 3: '绿卡', 0: '宝具', -1: '自动补牌'};
int colorIndex(dynamic id) =>
    const {'arts': 1, 'buster': 2, 'quick': 3}['$id'.toLowerCase()] ??
    int.tryParse('$id') ??
    -2;
int cardColor(Json? card) => card == null || card['isAuto'] == true
    ? -1
    : card['isTD'] == true
    ? 0
    : colorIndex(card['cardType']);

Json cardFor(
  Catalog cat,
  List<Actor?> actors,
  int pos,
  int color,
  List<Json> used,
) {
  if (color == -1) return {'isAuto': true};
  if (pos == -1) {
    return {
      'anyServant': true,
      'isTD': color == 0,
      if (color != 0) 'cardType': color,
    };
  }
  final actor = actors[pos];
  if (actor == null || actor.id == null) throw const FormatException('请先选择从者');
  final same = used.where((c) => c['svt'] == pos);
  if (color == 0) {
    if (same.any((c) => c['isTD'] == true)) {
      throw const FormatException('这个回合已使用该从者的宝具');
    }
    return {'svt': pos, 'isTD': true, 'card': -1, 'actor': actor.binding};
  }
  final deck = (cat.byId[actor.id]?['cards'] as List?) ?? [];
  for (final (i, v) in deck.indexed) {
    if (colorIndex(v) == color && !same.any((c) => c['card'] == i)) {
      return {
        'svt': pos,
        'isTD': false,
        'cardType': color,
        'card': i,
        'actor': actor.binding,
      };
    }
  }
  throw const FormatException('没有剩余的该色指令卡');
}

void setCard(Json attack, int index, Json? card) {
  final list = attack['attacks'] ??= <dynamic>[];
  if (card == null) {
    if (index < list.length) list.removeAt(index);
  } else {
    while (list.length <= index) {
      list.add(<String, dynamic>{'isAuto': true});
    }
    list[index] = card;
  }
  while (list.isNotEmpty &&
      list.last['isAuto'] == true &&
      list.last.length == 1) {
    list.removeLast();
  }
}
