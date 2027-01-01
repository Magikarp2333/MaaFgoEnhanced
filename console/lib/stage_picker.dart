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
            (daily || s['kind'] != 'daily') &&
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
  Future<List<Json>>? result;
  var revision = 0;
  var query = '', kind = '';
  final choice = await sheet<Json>(
    context,
    '选择周回关卡',
    (ctx, update) => stack([
      TextField(
        autofocus: true,
        key: ValueKey(revision),
        onChanged: (s) => update(() => query = s.trim().toLowerCase()),
        decoration: InputDecoration(
          labelText: '按章节、关卡名或 ID 搜索',
          prefixIcon: const Icon(Icons.search),
          suffixIcon: query.isEmpty
              ? null
              : IconButton(
                  tooltip: '清除搜索',
                  icon: const Icon(Icons.clear),
                  onPressed: () => update(() {
                    query = '';
                    revision++;
                  }),
                ),
        ),
      ),
      flow([
        for (final e in {'': '全部', ..._kinds}.entries)
          if (daily || e.key != 'daily')
            ChoiceChip(
              label: Text(e.value),
              selected: e.key == kind,
              onSelected: (_) => update(() => kind = e.key),
            ),
      ]),
      FutureBuilder<List<Json>>(
        future: result ??= load(),
        builder: (_, snapshot) {
          if (snapshot.hasError) {
            return stack([
              Text(message(snapshot.error!), style: caption),
              action('重新加载', () => update(() => result = load())),
            ]);
          }
          if (!snapshot.hasData) return const LinearProgressIndicator();
          final words = query.split(RegExp(r'\s+'));
          final matches = snapshot.data!.where((s) {
            if (kind.isNotEmpty && kind != s['kind']) return false;
            final haystack =
                '${s['name']} ${s['chapter'] ?? ''} ${_kinds[s['kind']]} ${stageLine(s)}'
                    .toLowerCase();
            return words.every(haystack.contains);
          }).toList();
          return Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                '共 ${matches.length} 关 · 可用空格组合搜索，例如「冬木 爆炸」',
                style: caption,
              ),
              if (matches.isEmpty)
                const Text('没有匹配的关卡，请换个关键词或分类。')
              else
                SizedBox(
                  height: 360,
                  child: ListView.builder(
                    key: ValueKey((kind, query)),
                    itemCount: matches.length,
                    itemBuilder: (_, i) {
                      final row = matches[i];
                      return ListTile(
                        contentPadding: EdgeInsets.zero,
                        title: Text(row['name'], style: strong),
                        subtitle: Text(stageLine(row), style: caption),
                        trailing: const Icon(Icons.chevron_right),
                        onTap: () => Navigator.pop(ctx, row),
                      );
                    },
                  ),
                ),
            ],
          );
        },
      ),
    ]),
    width: 610,
  );
  return scope == w.draftScope ? choice : null;
}
