import 'package:material_ui/material_ui.dart';

import 'session.dart';
import 'tasks.dart';
import 'widgets.dart';
import 'workshop/fields.dart' show sheet;
import 'workshop/model.dart';
import 'workshop/transfer.dart' show steps;

// Keep only labels, not a second copy of the workshop's training/skill data.
typedef _Label = ({String name, String search});

class ProjectNames {
  ProjectNames(Catalog catalog) {
    _Label label(Json row) => (
      name: row['name'] ?? '#${row['id']}',
      search: [
        row['name'],
        row['nameJp'],
        row['id'],
        row['collectionNo'],
        row['aliases'],
        row['searchAliases'],
        row['className'],
      ].whereType<Object>().join(' ').toLowerCase(),
    );
    for (final entry in catalog.byId.entries) {
      if (entry.key != null) servants[entry.key!] = label(entry.value);
    }
    for (final entry in catalog.byCe.entries) {
      equips[entry.key] = label(entry.value);
    }
  }

  final servants = <int, _Label>{}, equips = <int, _Label>{};
  static final _cache = Expando<Future<ProjectNames>>();

  static Future<ProjectNames> load(Workspace w, {bool refresh = false}) async {
    if (refresh) _cache[w] = null;
    final result = _cache[w] ??= w.api
        .catalog(w.device)
        .then(Catalog.new)
        .then(ProjectNames.new);
    try {
      return await result;
    } catch (_) {
      if (_cache[w] == result) _cache[w] = null;
      rethrow;
    }
  }
}

bool validProject(Json item) => item['hash'] != null && item['error'] == null;

// Older hosts supplied only front-line servant IDs. Keep their empty slots.
List<Json?> _lineup(Json item) {
  final list = (item['lineup'] ?? item['servants']) as List? ?? [];
  return List.generate(6, (i) {
    final member = list.elementAtOrNull(i);
    if (member is int && member > 0) return {'svtId': member};
    return member is Json ? member : null;
  });
}

bool hasLineup(Json item) => _lineup(item).any((m) => m != null);

List<int> _ces(Json member) {
  final ids = (member['ceIds'] as List? ?? []).whereType<int>().where(
    (id) => id > 0,
  );
  return ids.isNotEmpty ? ids.toList() : [?ceOf(member)];
}

String _member(Json m, ProjectNames? names) => !identified(m)
    ? (isSupport(m) ? '未指定助战' : '未指定')
    : names?.servants[m['svtId']]?.name ?? '#${m['svtId']}';

String _ce(int id, ProjectNames? names) => names?.equips[id]?.name ?? '礼装 #$id';

bool matchesProject(Json item, List<String> words, ProjectNames? names) {
  if (words.isEmpty) return true;
  final text = [
    item['name'],
    item['title'],
    for (final m in _lineup(item).whereType<Json>()) ...[
      if (isSupport(m)) '助战',
      m['svtId'],
      names?.servants[m['svtId']]?.search,
      for (final id in _ces(m)) ...[id, names?.equips[id]?.search],
    ],
  ].whereType<Object>().join(' ').toLowerCase();
  return words.every(text.contains);
}

String _stats(Json item) => [
  if (item['grandStage'] != null) '冠位',
  if (item['turnCount'] == 0)
    '自动战斗'
  else if (item['turnCount'] != null)
    '${item['turnCount']} 回合',
  if ((item['extraTurnCount'] ?? 0) > 0) '追加 ${item['extraTurnCount']} 回合',
  if ((item['skillCount'] ?? 0) > 0) '${item['skillCount']} 次技能',
  if ((item['npCount'] ?? 0) > 0) '${item['npCount']} 次宝具',
  if ((item['swapCount'] ?? 0) > 0) '${item['swapCount']} 次换人',
].join('  ·  ');

class _Slot extends StatelessWidget {
  const _Slot(this.api, this.m, this.slot, this.names, {this.compact = false});
  final bool compact;
  final Gateway api;
  final Json? m;
  final int slot;
  final ProjectNames? names;

  @override
  Widget build(BuildContext context) {
    final member = m;
    final support = isSupport(member);
    final title = member == null ? '空位' : _member(member, names);
    final ids = member == null ? <int>[] : _ces(member);
    final equipment = ids.map((i) => _ce(i, names)).join('、');
    final icon = SizedBox(
      height: 48,
      child: Center(
        child: member == null
            ? Container(
                width: 40,
                height: 40,
                alignment: Alignment.center,
                decoration: BoxDecoration(
                  borderRadius: small,
                  border: Border.all(color: edge),
                ),
                child: Text('$slot', style: caption),
              )
            : FittedBox(
                fit: BoxFit.scaleDown,
                child: SizedBox(
                  width: 64,
                  height: 48,
                  child: Stack(
                    children: [
                      Center(child: Portrait(api, member['svtId'], size: 40)),
                      if (ids.isNotEmpty)
                        Positioned(
                          bottom: 0,
                          right: 0,
                          child: DecoratedBox(
                            decoration: BoxDecoration(
                              color: surface,
                              borderRadius: small,
                            ),
                            child: Padding(
                              padding: const EdgeInsets.all(2),
                              child: Portrait(
                                api,
                                ids.first,
                                size: 22,
                                equip: true,
                              ),
                            ),
                          ),
                        ),
                      if (support)
                        Positioned(
                          top: 0,
                          left: 0,
                          child: Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 4,
                              vertical: 1,
                            ),
                            decoration: BoxDecoration(
                              color: sea,
                              borderRadius: BorderRadius.circular(5),
                            ),
                            child: Text(
                              '助战',
                              style: TextStyle(
                                fontSize: 10,
                                color: surface,
                                fontWeight: FontWeight.bold,
                              ),
                            ),
                          ),
                        ),
                    ],
                  ),
                ),
              ),
      ),
    );
    return Tooltip(
      message: [
        '$slot 号位  ${support ? '助战 · ' : ''}$title',
        if (ids.isNotEmpty) equipment,
      ].join('\n'),
      child: compact
          ? icon
          : Column(
              children: [
                icon,
                Text(
                  title,
                  style: caption.copyWith(
                    color: member == null ? muted : ink,
                    fontWeight: FontWeight.w600,
                  ),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
                Text(
                  ids.isEmpty
                      ? (member == null ? ' ' : '未指定礼装')
                      : '${ids.length > 1 ? '${ids.length} 件 · ' : ''}$equipment',
                  style: caption.copyWith(fontSize: 11),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ],
            ),
    );
  }
}

/// A compact reminder for a selection that has already been made, or a recent file.
class ProjectShortcut extends StatelessWidget {
  const ProjectShortcut(this.workspace, this.item, this.arrow, {super.key});
  final Workspace workspace;
  final Json item;
  final IconData arrow;

  @override
  Widget build(BuildContext context) {
    final lineup = _lineup(item);
    final api = workspace.api;
    final stats = _stats(item);
    final title = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          titleOf(item),
          style: strong,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
        ),
        if (stats.isNotEmpty)
          Text(
            stats,
            style: caption,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
          ),
      ],
    );
    if (item['lineup'] == null || lineup.every((m) => m == null)) {
      return Row(
        children: [
          Faces(api, item),
          space,
          Expanded(child: title),
          Icon(arrow),
        ],
      );
    }
    final team = FutureBuilder<ProjectNames>(
      future: ProjectNames._cache[workspace],
      builder: (_, snapshot) => Row(
        children: [
          for (final (i, m) in lineup.indexed) ...[
            if (i == 3) space,
            Expanded(child: _Slot(api, m, i + 1, snapshot.data, compact: true)),
          ],
        ],
      ),
    );
    return LayoutBuilder(
      builder: (_, size) => size.maxWidth < 520
          ? Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Expanded(child: title),
                    Icon(arrow),
                  ],
                ),
                ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 336),
                  child: team,
                ),
              ],
            )
          : Row(
              children: [
                SizedBox(width: 302, child: team),
                space,
                Expanded(child: title),
                Icon(arrow),
              ],
            ),
    );
  }
}

class _Team extends StatelessWidget {
  const _Team(this.api, this.lineup, this.names);
  final Gateway api;
  final List<Json?> lineup;
  final ProjectNames? names;

  Widget group(int start) => Container(
    padding: const EdgeInsets.fromLTRB(7, 5, 5, 6),
    decoration: BoxDecoration(color: sky, borderRadius: small),
    child: Row(
      children: [
        Text(
          start == 0 ? '前排' : '后排',
          style: caption.copyWith(color: start == 0 ? sea : muted),
        ),
        for (int i = start; i < start + 3; i++)
          Expanded(child: _Slot(api, lineup[i], i + 1, names)),
      ],
    ),
  );

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (_, size) => size.maxWidth >= 548
        ? Row(
            children: [
              Expanded(child: group(0)),
              space,
              Expanded(child: group(3)),
            ],
          )
        : Column(children: [group(0), const SizedBox(height: 5), group(3)]),
  );
}

String _turnLabel(Json turn, List<Json?> lineup, ProjectNames? names) {
  // nps are original formation slots, already resolved through swaps/retirements.
  String who(dynamic slot) {
    final m = slot is int && slot >= 0 ? lineup.elementAtOrNull(slot) : null;
    if (m == null) return slot is int ? '${slot + 1} 号位' : '待定';
    return '${isSupport(m) && identified(m) ? '助战·' : ''}${_member(m, names)}';
  }

  final nps = (turn['nps'] as List? ?? []).map(who);
  return [
    if ((turn['skills'] ?? 0) > 0) '${turn['skills']} 技能',
    nps.isEmpty ? '无宝具' : '宝具 ${nps.join(' → ')}',
  ].join(' · ');
}

class ProjectCard extends StatelessWidget {
  const ProjectCard(
    this.w,
    this.item, {
    required this.names,
    required this.selected,
    this.onTap,
    this.menu,
    this.actions,
    super.key,
  });
  final Workspace w;
  final Json item;
  final ProjectNames? names;
  final bool selected;
  final VoidCallback? onTap;
  final Widget? menu, actions;

  Future<void> details(BuildContext context) async {
    final scope = w.draftScope;
    try {
      final row = await w.call('read_project', {'name': item['name']});
      if (!context.mounted || w.draftScope != scope) return;
      if (row['hash'] != item['hash']) {
        throw const FormatException('方案已变动，请刷新方案库后重新选择。');
      }
      final Json doc = row['data'];
      checkShape(doc);
      final actions = steps(doc);
      final team = members(doc, raw: true);
      await sheet<void>(
        context,
        '${titleOf(item)} · 出招详情',
        (_, _) => Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            for (final (i, m) in team.indexed)
              if (m != null)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 3),
                  child: Row(
                    children: [
                      Text('${i + 1}', style: caption),
                      space,
                      Portrait(w.api, m['svtId'], size: 30),
                      space,
                      Expanded(
                        child: Text(
                          '${isSupport(m) ? '助战 · ' : ''}${_member(m, names)}',
                          style: strong,
                        ),
                      ),
                      Expanded(
                        child: Text(
                          [
                            for (int j = 1; j <= 3; j++)
                              if (ceOf(m, j) case final int id) _ce(id, names),
                          ].join('、'),
                          style: caption,
                        ),
                      ),
                    ],
                  ),
                ),
            if (team.any((m) => m != null)) const Divider(height: 22),
            if (actions.isEmpty)
              Text('自动战斗 · 未指定回合', style: caption)
            else ...[
              Text('出招按当时的场上位置显示，换人或退场后位置会变化。', style: caption),
              for (final line in actions)
                Padding(
                  padding: const EdgeInsets.only(top: 10),
                  child: SelectableText(line),
                ),
            ],
          ],
        ),
        width: 680,
      );
    } catch (e) {
      if (context.mounted) toast(context, message(e));
    }
  }

  @override
  Widget build(BuildContext context) {
    final valid = validProject(item);
    final lineup = _lineup(item);
    final preview = rows(item['turnPreview']);
    final stats = _stats(item);
    final subtitle = [
      if (item['title'] != titleOf(item)) item['title'],
      if (item['modifiedAt'] != null)
        '更新于 ${item['modifiedAt'].toString().split('T').first}',
    ].whereType<String>().join('  ·  ');
    final summary = Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            if (onTap != null) ...[
              Icon(
                selected ? Icons.check_circle : Icons.radio_button_unchecked,
                color: selected ? sea : muted,
              ),
              space,
            ],
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    titleOf(item),
                    style: strong.copyWith(fontSize: 16),
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),
                  if (!valid || subtitle.isNotEmpty)
                    Text(
                      valid ? subtitle : '文件异常，请在工坊检查',
                      style: caption.copyWith(color: valid ? muted : bad),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                ],
              ),
            ),
            if (item['favorite'] == true)
              const Icon(Icons.star_rounded, color: Color(0xffe2a438)),
            ?menu,
          ],
        ),
        if (valid) ...[
          if (lineup.any((m) => m != null)) ...[
            const SizedBox(height: 6),
            _Team(w.api, lineup, names),
          ] else if (item['lineup'] != null)
            Text('未指定编队', style: caption),
          if (preview.isNotEmpty) ...[
            const SizedBox(height: 8),
            Wrap(
              spacing: 16,
              runSpacing: 4,
              children: [
                for (final (i, t) in preview.indexed)
                  Text.rich(
                    TextSpan(
                      style: caption.copyWith(color: ink),
                      children: [
                        TextSpan(
                          text: 'T${i + 1}  ',
                          style: strong.copyWith(color: sea, fontSize: 12),
                        ),
                        TextSpan(text: _turnLabel(t, lineup, names)),
                      ],
                    ),
                  ),
              ],
            ),
          ],
          Row(
            children: [
              Expanded(child: Text(stats, style: caption)),
              TextButton(
                onPressed: () => details(context),
                child: const Text('出招详情'),
              ),
            ],
          ),
          ?actions,
        ],
      ],
    );
    if (onTap != null) {
      return Tile(
        border: true,
        selected: selected,
        color: selected ? foam : surface,
        tap: onTap,
        child: summary,
      );
    }
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: selected ? foam : surface,
        border: Border.all(color: selected ? sea : edge),
        borderRadius: small,
      ),
      child: summary,
    );
  }
}
