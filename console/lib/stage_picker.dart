import 'package:material_ui/material_ui.dart';

import 'current_quest.dart';
import 'session.dart';
import 'tasks.dart';
import 'widgets.dart';
import 'workshop/fields.dart';
import 'workshop/panels.dart';

const _kinds = {'free': '自由本', 'daily': '日常本', 'grand': '冠位本'};

String stageLine(Json stage) => [
  if (stage['detail'] == null && stage['chapter'] != null) stage['chapter'],
  questSummary(stage),
  'ID ${stage['questId']}',
  if (stage['stormPods'] == 1) '每场 1 个风暴罐',
].join('  ·  ');

/// Resolve against today's local routes, not a previous OCR result or a
/// planning profile. The backend independently checks the route at preview.
Future<List<Json>> readFarmStages(Workspace w, {bool daily = true}) async {
  if (w.device['layer'] != 'cn') throw const FormatException('请先选择国服实例');
  final scope = w.draftScope;
  final result = await (w.api as WorkshopGateway).workshop(
    w.device,
    'farmStages',
    {},
  );
  if (scope != w.draftScope) throw const FormatException('当前账号或设备已切换，请重新选关。');
  return rows(result['stages'])
      .where(
        (s) =>
            _kinds.containsKey(s['kind']) &&
            (daily || (s['kind'] != 'daily' && s['warId'] != 401)) &&
            s['questId'] is int &&
            s['questId'] > 0 &&
            s['phase'] is int &&
            s['phase'] > 0 &&
            s['ap'] is int &&
            s['ap'] > 0 &&
            s['name'] is String,
      )
      .toList();
}

Future<Json?> chooseFarmStage(
  BuildContext context,
  Workspace w, {
  bool daily = true,
}) async {
  final scope = w.draftScope;
  Future<List<Json>> load() => readFarmStages(w, daily: daily);
  var result = load();
  final choice = await sheet<Json>(
    context,
    '选择周回关卡',
    (ctx, update) => FutureBuilder<List<Json>>(
      future: result,
      builder: (_, snapshot) {
        if (snapshot.hasError) {
          return stack([
            Text(message(snapshot.error!), style: caption),
            action('重新加载', () => update(() => result = load())),
          ]);
        }
        if (!snapshot.hasData) return const LinearProgressIndicator();
        return _Browser(snapshot.requireData);
      },
    ),
    width: 920,
  );
  return scope == w.draftScope ? choice : null;
}

String _norm(String value) =>
    value.toLowerCase().replaceAll(RegExp(r'[\s·・•]'), '');
String _section(Json row) => row['section'] ?? _kinds[row['kind']]!;
String _chapter(Json row) => row['chapterTitle'] ?? row['chapter'] ?? '未分类';

// Aliases are for search only. Only the catalogue supplies routes and IDs.
String _keywords(Json row) {
  final war = row['warId'];
  final number = switch (war) {
    int n when n >= 101 && n <= 107 => n - 100,
    int n when n >= 201 && n <= 204 => n - 200,
    int n when n >= 301 && n <= 304 => n - 300,
    305 || 306 => 5,
    308 => 6,
    311 => 7,
    _ => null,
  };
  return <String>[
    _section(row),
    _chapter(row),
    if (number != null) '第$number章 第${'一二三四五六七'[number - 1]}章',
    if (war == 401) '白纸化地球 白纸地球 OrdealCall',
    row['spot'] ?? '',
    row['chapter'] ?? '',
    row['name'],
    _kinds[row['kind']]!,
    stageLine(row),
  ].map(_norm).join(' ');
}

class _Browser extends StatefulWidget {
  const _Browser(this.rows);
  final List<Json> rows;

  @override
  State<_Browser> createState() => _BrowserState();
}

class _BrowserState extends State<_Browser> {
  final search = TextEditingController();
  final tree = <String, Map<String, int>>{};
  final index = <Json, String>{};
  String? section, chapter;
  String kind = '';

  @override
  void initState() {
    super.initState();
    final grouped = widget.rows.any((s) => s['section'] != null);
    for (final s in widget.rows) {
      index[s] = _keywords(s);
      if (!grouped) continue;
      final chapters = tree.putIfAbsent(_section(s), () => {});
      chapters.update(_chapter(s), (n) => n + 1, ifAbsent: () => 1);
    }
  }

  @override
  void dispose() {
    search.dispose();
    super.dispose();
  }

  void go(String? part, [String? name]) {
    setState(() {
      search.clear();
      section = part;
      chapter = name;
      kind = '';
    });
  }

  List<Json> matches() {
    if (search.text.trim().isEmpty) {
      return widget.rows
          .where(
            (s) =>
                (kind.isEmpty || kind == s['kind']) &&
                (section == null || section == _section(s)) &&
                (chapter == null || chapter == _chapter(s)),
          )
          .toList();
    }
    // A part number must not accidentally match digits in another quest ID.
    final query = search.text.trim().replaceAll(RegExp(r'[→>／/]+'), ' ');
    final part = RegExp(r'^主线\s*(1\.5|1|2)(?=\s|第|$)').firstMatch(query);
    final words = query
        .substring(part?.end ?? 0)
        .trim()
        .split(RegExp(r'\s+'))
        .map(_norm)
        .toList();
    return widget.rows
        .where(
          (s) =>
              (part == null || _norm(_section(s)) == _norm(part[0]!)) &&
              words.every(
                (word) => RegExp(r'^2\.\d(?:\.\d)?$').hasMatch(word)
                    ? _chapter(s).split(' ').first == word
                    : index[s]!.contains(word),
              ),
        )
        .toList();
  }

  Widget branch(
    String name,
    int count, {
    required bool wide,
    bool child = false,
  }) {
    final open = !child && section == name;
    final selected =
        search.text.isEmpty &&
        (child ? name == chapter : open && chapter == null);
    return Padding(
      padding: EdgeInsets.only(left: child && wide ? 18 : 0, bottom: 3),
      child: Material(
        color: selected ? foam : Colors.transparent,
        borderRadius: small,
        child: InkWell(
          borderRadius: small,
          onTap: () => child
              ? go(section, name)
              : go(open && wide && search.text.isEmpty ? null : name),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 11),
            child: Row(
              children: [
                Expanded(
                  child: Text(
                    name,
                    style: strong.copyWith(color: selected ? sea : ink),
                  ),
                ),
                Text('$count', style: caption),
                if (!wide || !child)
                  Icon(
                    open && wide
                        ? Icons.expand_less
                        : wide
                        ? Icons.expand_more
                        : Icons.chevron_right,
                    size: 20,
                    color: muted,
                  ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget chapters(bool wide) => ListView(
    primary: false,
    key: ValueKey(wide ? 'tree' : section),
    children: [
      if (wide)
        TextButton.icon(
          onPressed: () => go(null),
          icon: const Icon(Icons.apps, size: 18),
          label: Text('全部关卡 · ${widget.rows.length}'),
        ),
      for (final entry in tree.entries) ...[
        if (wide || section == null)
          branch(
            entry.key,
            entry.value.values.reduce((a, b) => a + b),
            wide: wide,
          ),
        if (section == entry.key)
          for (final chapter in entry.value.entries)
            branch(chapter.key, chapter.value, wide: wide, child: true),
      ],
    ],
  );

  Widget stages(List<Json> rows) {
    if (rows.isEmpty) {
      return Center(
        child: stack([
          Text(
            '没有匹配的关卡，请换个关键词或分类。',
            textAlign: TextAlign.center,
            style: caption,
          ),
          TextButton(onPressed: () => go(null), child: const Text('查看全部关卡')),
        ]),
      );
    }
    return ListView.separated(
      primary: false,
      key: ValueKey((section, chapter, kind, search.text)),
      itemCount: rows.length,
      separatorBuilder: (_, _) => Divider(color: edge, height: 1),
      itemBuilder: (ctx, i) {
        final row = rows[i];
        final details = [
          if (row['section'] != null) ...[
            _section(row),
            _chapter(row),
          ] else if (row['detail'] != null)
            row['detail'],
          if (row['spot'] is String &&
              row['spot'] != row['chapterTitle'] &&
              row['warId'] != 401)
            row['spot'],
          '第 ${row['phase']} 小节',
          if (row['stormPods'] == 1) '每场 1 个风暴罐',
          'ID ${row['questId']}',
        ];
        return ListTile(
          contentPadding: const EdgeInsets.symmetric(
            horizontal: 8,
            vertical: 4,
          ),
          title: Text(row['name'], style: strong),
          subtitle: Text(details.join('  ·  '), style: caption),
          trailing: DecoratedBox(
            decoration: BoxDecoration(color: foam, borderRadius: small),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 6),
              child: Text(
                '${row['ap']} AP',
                style: strong.copyWith(color: sea),
              ),
            ),
          ),
          onTap: () => Navigator.pop(ctx, row),
        );
      },
    );
  }

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (ctx, box) {
      final wide = tree.isNotEmpty && box.maxWidth >= 680;
      final searching = search.text.trim().isNotEmpty;
      final drill = !wide && tree.isNotEmpty && !searching;
      final rows = matches();
      final path = [
        if (section != null) section,
        if (chapter != null) chapter,
      ].join('  ›  ');
      final title = searching
          ? '全部章节的搜索结果'
          : path.isEmpty
          ? '全部章节'
          : path;
      final height = (MediaQuery.sizeOf(ctx).height - 285).clamp(225.0, 480.0);
      return stack([
        TextField(
          controller: search,
          autofocus: wide,
          onChanged: (_) => setState(() {}),
          decoration: InputDecoration(
            labelText: '按章节、关卡名或 ID 搜索',
            hintText: '冬木 爆炸、2.6、白纸化地球',
            prefixIcon: const Icon(Icons.search),
            suffixIcon: search.text.isEmpty
                ? null
                : IconButton(
                    tooltip: '清除搜索',
                    icon: const Icon(Icons.clear),
                    onPressed: () => setState(search.clear),
                  ),
          ),
        ),
        if (tree.isEmpty && !searching)
          flow([
            for (final e in {'': '全部', ..._kinds}.entries)
              if (e.key.isEmpty || widget.rows.any((r) => r['kind'] == e.key))
                ChoiceChip(
                  label: Text(e.value),
                  selected: kind == e.key,
                  onSelected: (_) => setState(() => kind = e.key),
                ),
          ]),
        SizedBox(
          height: height,
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (wide) ...[
                SizedBox(width: 235, child: chapters(true)),
                VerticalDivider(color: edge, width: 28),
              ],
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Row(
                      children: [
                        if (drill && section != null)
                          IconButton(
                            tooltip: '返回上一级',
                            onPressed: () =>
                                go(chapter == null ? null : section),
                            icon: const Icon(Icons.arrow_back),
                          ),
                        Expanded(
                          child: Text(
                            title,
                            style: strong.copyWith(color: sea),
                          ),
                        ),
                        Text('共 ${rows.length} 关', style: caption),
                      ],
                    ),
                    const SizedBox(height: 8),
                    Expanded(
                      child: drill && chapter == null
                          ? chapters(false)
                          : stages(rows),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ]);
    },
  );
}
