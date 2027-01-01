import 'dart:convert';

import 'package:material_ui/material_ui.dart';

import 'project_card.dart';
import 'session.dart';
import 'tasks.dart';
import 'widgets.dart';
import 'workshop/fields.dart';
import 'workshop/model.dart';
import 'workshop/panels.dart' show writeFile;
import 'workshop/box.dart';
import 'workshop/growth.dart';
import 'collection.dart';

class Library extends StatefulWidget {
  const Library(
    this.workspace,
    this.choose, {
    this.formation,
    this.initial,
    this.edit,
    super.key,
  });
  final ValueChanged<Json>? formation, edit;
  final Json? initial;
  final Workspace workspace;
  final ValueChanged<Json> choose;
  @override
  State<Library> createState() => _LibraryState();
}

class _LibraryState extends State<Library> {
  String query = '';
  bool starred = false;
  String sort = 'modifiedAt';
  bool ascending = false;
  final search = TextEditingController();
  ProjectNames? names;
  String? nameProblem;
  bool loading = false;
  bool get picker => widget.formation == null;
  late final Object scope;
  (String, String)? pending;

  @override
  void initState() {
    super.initState();
    scope = widget.workspace.draftScope;
    final initial = widget.initial;
    if (initial != null && validProject(initial) && initial['name'] != null) {
      pending = (initial['name'], initial['hash']);
    }
    loadNames();
  }

  @override
  void didUpdateWidget(Library oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.workspace != oldWidget.workspace) {
      names = null;
      loading = false;
      nameProblem = null;
    }
    if (names == null && !loading && nameProblem == null) loadNames();
  }

  @override
  void dispose() {
    search.dispose();
    super.dispose();
  }

  Future<void> loadNames({bool refresh = false}) async {
    final w = widget.workspace;
    if (!w.projects.any(hasLineup)) return;
    loading = true;
    nameProblem = null;
    try {
      final labels = await ProjectNames.load(w, refresh: refresh);
      if (mounted && widget.workspace == w) {
        setState(() {
          names = labels;
          loading = false;
        });
      }
    } catch (_) {
      if (mounted && widget.workspace == w) {
        setState(() {
          loading = false;
          nameProblem = '图鉴读取失败，请按方案名或编号查找';
        });
      }
    }
  }

  void resetFilter() => setState(() {
    search.clear();
    query = '';
    starred = false;
  });

  bool current(Json item) =>
      validProject(item) && (item['name'], item['hash']) == pending;

  void confirm() {
    final w = widget.workspace;
    if (w.draftScope != scope) {
      Navigator.pop(context);
      return;
    }
    final latest = w.projects.where(current).firstOrNull;
    if (latest == null) {
      setState(() => pending = null);
      toast(context, '方案已变动，请重新选择');
      return;
    }
    widget.choose(latest);
  }

  Future<void> manage(Json item, String op) async {
    final w = widget.workspace;
    try {
      if (op == 'androidGrand') {
        final scope = w.draftScope;
        if (!await ask(
              context,
              '导出安卓冠位方案？',
              '文件包含当前队伍的练度、关卡资料和账号核验标识，请只传到自己的手机。苹果和绿方块额度需要在手机上重新确认。',
              '选择保存位置',
            ) ||
            !mounted ||
            widget.workspace != w ||
            scope != w.draftScope) {
          return;
        }
        final model = WorkshopModel(w);
        final result = await model.tool('exportAndroidGrand', {
          'name': item['name'],
          'hash': item['hash'],
        });
        if (!mounted || widget.workspace != w || scope != w.draftScope) return;
        await writeFile(
          context,
          model,
          'json',
          base64Decode(result['payload']),
          suggestedName: '${titleOf(item)}-安卓冠位.json',
        );
        return;
      } else if (op == 'star') {
        await w.call('favorite', {
          'name': item['name'],
          'favorite': item['favorite'] != true,
        });
      } else if (op == 'delete') {
        if (!await ask(
          context,
          '备份并删除方案？',
          '将从 ${w.name} 删除 ${item['name']}，保留文件备份。该方案对应的额度不会自动转移。',
          '确认删除',
        )) {
          return;
        }
        final r = await WorkshopModel(w).tool('deleteProject', {
          'name': item['name'],
          'hash': item['hash'],
          'confirm': true,
        });
        if (w.draft.project == item['name']) w.draft.project = null;
        if (mounted) toast(context, r['libraryWarning'] ?? '已备份并删除方案');
      }
      await w.loadProjects();
      if (mounted && widget.workspace == w) {
        if (op == 'refresh') loadNames(refresh: true);
        setState(() {});
      }
    } catch (e) {
      if (mounted) toast(context, message(e));
    }
  }

  @override
  Widget build(BuildContext context) {
    final w = widget.workspace;
    final words = query.isEmpty ? <String>[] : query.split(RegExp(r'\s+'));
    final projects =
        w.projects
            .where(
              (e) =>
                  (!starred || e['favorite'] == true) &&
                  matchesProject(e, words, names),
            )
            .toList()
          ..sort(
            (a, b) =>
                (ascending ? 1 : -1) *
                (a[sort] ?? '').toString().compareTo(
                  (b[sort] ?? '').toString(),
                ),
          );
    final selected = picker ? projects.where(current).firstOrNull : null;
    return Column(
      children: [
        Row(
          children: [
            Expanded(
              child: FilterField(
                '搜索方案、从者或礼装',
                (s) => setState(() => query = s.trim().toLowerCase()),
                controller: search,
                onClear: query.isEmpty
                    ? null
                    : () => setState(() {
                        query = '';
                        search.clear();
                      }),
              ),
            ),
            space,
            FilterChip(
              label: const Text('收藏'),
              selected: starred,
              onSelected: (v) => setState(() => starred = v),
            ),
            PopupMenuButton<String>(
              tooltip: '排序与刷新',
              icon: const Icon(Icons.sort),
              onSelected: (key) {
                if (key == 'refresh') {
                  manage({}, key);
                  return;
                }
                setState(() {
                  ascending = sort == key ? !ascending : key == 'name';
                  sort = key;
                });
              },
              itemBuilder: (_) => [
                for (final e in const {
                  'modifiedAt': '更新时间',
                  'createdAt': '创建时间',
                  'name': '文件名',
                  'refresh': '刷新方案库',
                }.entries)
                  PopupMenuItem(
                    value: e.key,
                    child: Text(
                      '${e.value}${sort == e.key
                          ? ascending
                                ? ' ↑'
                                : ' ↓'
                          : ''}',
                    ),
                  ),
              ],
            ),
          ],
        ),
        if (nameProblem != null)
          Text(nameProblem!, style: caption)
        else if (loading)
          const LinearProgressIndicator(minHeight: 2),
        const SizedBox(height: 10),
        Expanded(
          child: projects.isEmpty
              ? Center(
                  child: SingleChildScrollView(
                    child: Column(
                      children: [
                        Blank(
                          w.projects.isEmpty
                              ? '还没有方案，可在编队工坊新建或导入后保存'
                              : loading && query.isNotEmpty
                              ? '正在读取从者与礼装名称…'
                              : starred && query.isEmpty
                              ? '还没有收藏方案'
                              : '没有匹配的方案',
                        ),
                        if (w.projects.isNotEmpty)
                          TextButton(
                            onPressed: resetFilter,
                            child: const Text('显示全部方案'),
                          ),
                      ],
                    ),
                  ),
                )
              : ListView.separated(
                  key: ValueKey((query, starred, sort, ascending)),
                  itemCount: projects.length,
                  separatorBuilder: (_, _) => const SizedBox(height: 8),
                  itemBuilder: (context, i) {
                    final item = projects[i];
                    final valid = validProject(item);
                    return ProjectCard(
                      w,
                      item,
                      key: ValueKey((item['name'], item['hash'])),
                      names: names,
                      selected: picker
                          ? current(item)
                          : valid && item['name'] == w.draft.project,
                      onTap: picker && valid
                          ? () => setState(
                              () => pending = (item['name'], item['hash']),
                            )
                          : null,
                      menu: valid && w.api is WorkshopGateway
                          ? PopupMenuButton<String>(
                              tooltip: '管理方案',
                              onSelected: (op) => manage(item, op),
                              itemBuilder: (_) => [
                                if (!picker &&
                                    w.device['layer'] == 'cn' &&
                                    item['grandStage'] != null)
                                  const PopupMenuItem(
                                    value: 'androidGrand',
                                    child: Text('导出安卓冠位方案'),
                                  ),
                                PopupMenuItem(
                                  value: 'star',
                                  child: Text(
                                    item['favorite'] == true ? '取消收藏' : '收藏方案',
                                  ),
                                ),
                                const PopupMenuItem(
                                  value: 'delete',
                                  child: Text('备份并删除'),
                                ),
                              ],
                            )
                          : null,
                      actions: picker || !valid
                          ? null
                          : Wrap(
                              spacing: 6,
                              alignment: WrapAlignment.end,
                              children: [
                                if (widget.edit != null)
                                  Tooltip(
                                    message: '在工坊编辑',
                                    child: TextButton.icon(
                                      onPressed: () => widget.edit!(item),
                                      icon: const Icon(
                                        Icons.edit_outlined,
                                        size: 16,
                                      ),
                                      label: const Text('编辑'),
                                    ),
                                  ),
                                OutlinedButton(
                                  onPressed: () => widget.formation!(item),
                                  child: const Text('仅编队'),
                                ),
                                FilledButton.tonal(
                                  onPressed: () => widget.choose(item),
                                  child: const Text('用于周回'),
                                ),
                              ],
                            ),
                    );
                  },
                ),
        ),
        if (picker) ...[
          const Divider(height: 16),
          Row(
            children: [
              Expanded(
                child: Text(
                  selected == null
                      ? '共 ${projects.length} 个方案'
                      : '已选 · ${titleOf(selected)}',
                  style: selected == null
                      ? caption
                      : strong.copyWith(color: sea),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              TextButton(
                onPressed: () => Navigator.pop(context),
                child: const Text('取消'),
              ),
              FilledButton(
                onPressed: selected == null ? null : confirm,
                child: const Text('确认选用'),
              ),
            ],
          ),
        ],
      ],
    );
  }
}

Future<Json?> pickProject(
  BuildContext context,
  Workspace w, {
  required String purpose,
  Json? initial,
}) {
  final scope = w.draftScope;
  return showDialog<Json>(
    context: context,
    builder: (context) => Dialog(
      backgroundColor: surface,
      insetPadding: const EdgeInsets.all(12),
      child: Container(
        constraints: const BoxConstraints(maxWidth: 880, maxHeight: 800),
        padding: EdgeInsets.all(
          MediaQuery.sizeOf(context).width < 560 ? 10 : 18,
        ),
        child: Column(
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    '选择方案  ·  $purpose  ·  ${w.name}',
                    style: heading,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                const CloseButton(),
              ],
            ),
            const SizedBox(height: 8),
            Expanded(
              child: Library(
                w,
                (item) => Navigator.pop(context, item),
                initial: initial,
              ),
            ),
          ],
        ),
      ),
    ),
  ).then((result) => scope == w.draftScope ? result : null);
}

class Archive extends StatefulWidget {
  const Archive(this.items, {super.key});
  final List<Json> items;
  @override
  State<Archive> createState() => _ArchiveState();
}

class _ArchiveState extends State<Archive> {
  String query = '';
  @override
  Widget build(BuildContext context) {
    final filtered = widget.items
        .where(
          (e) => '${titleOf(e)} ${runKind(e)} ${labelOf(e['status'])}'
              .toLowerCase()
              .contains(query),
        )
        .toList();
    return Column(
      children: [
        FilterField(
          '搜索最近 100 条记录中的方案、任务或状态',
          (s) => setState(() => query = s.trim().toLowerCase()),
        ),
        gap,
        Expanded(
          child: Panel(
            filtered.isEmpty
                ? const Blank('没有匹配的运行记录')
                : ListView.separated(
                    itemCount: filtered.length,
                    itemBuilder: (_, i) => RunTile(filtered[i]),
                    separatorBuilder: (_, _) => const Divider(height: 10),
                  ),
            padding: 12,
          ),
        ),
      ],
    );
  }
}

class BoxBrowser extends StatefulWidget {
  const BoxBrowser(
    this.workspace,
    this.scan, {
    this.initialEquip = false,
    this.book,
    this.onFarm,
    super.key,
  });
  final bool initialEquip;
  final ValueChanged<FarmSuggestion>? onFarm;
  final WorkshopModel? book;
  final Workspace workspace;
  final VoidCallback scan;
  @override
  State<BoxBrowser> createState() => _BoxBrowserState();
}

class _BoxBrowserState extends State<BoxBrowser> {
  late bool equip = widget.initialEquip;
  late WorkshopModel book = widget.book ?? WorkshopModel(widget.workspace);
  late Object scope = widget.workspace.draftScope;
  int serial = 0;
  List<Json>? records;
  String? error;

  @override
  void initState() {
    super.initState();
    fetch();
  }

  @override
  void didUpdateWidget(BoxBrowser old) {
    super.didUpdateWidget(old);
    if (widget.workspace != old.workspace ||
        scope != widget.workspace.draftScope ||
        widget.book != old.book ||
        widget.initialEquip != old.initialEquip) {
      scope = widget.workspace.draftScope;
      equip = widget.initialEquip;
      book = widget.book ?? WorkshopModel(widget.workspace);
      fetch();
    }
  }

  // Load every page once before grouping. Filtering a single MCP page would
  // silently hide classes, rarities and matches in the rest of the account.
  Future<void> fetch({bool keepList = false}) async {
    final id = ++serial;
    final w = widget.workspace;
    final kind = equip ? 'equips' : 'servants';
    final entries = <Json>[];
    setState(() {
      if (!keepList) records = null;
      error = null;
    });
    try {
      await book.loadCatalog();
      int page = 0, total = -1;
      const size = 50;
      while (mounted && serial == id) {
        final data = await w.call('inventory', {
          'kind': kind,
          'pageSize': size,
          'page': ++page,
          'query': '',
        });
        if (!mounted || serial != id || scope != w.draftScope) return;
        final batch = rows(data['items']);
        if (total != -1 && total != data['total']) {
          throw const FormatException('库存已变化，请刷新后重试。');
        }
        total = data['total'] as int;
        entries.addAll(batch);
        if (entries.length >= total) break;
        if (batch.isEmpty) throw const FormatException('库存列表不完整，请刷新后重试。');
      }
      if (mounted && serial == id) {
        setState(() {
          records = entries;
          w.inventory = {
            ...w.inventory,
            kind: <String, dynamic>{
              ...?w.inventory[kind] as Json?,
              'count': entries.length,
            },
          };
        });
      }
    } catch (e) {
      if (mounted && serial == id) setState(() => error = message(e));
    }
  }

  @override
  Widget build(BuildContext context) {
    final w = widget.workspace;
    final count = w.inventory[equip ? 'equips' : 'servants']?['count'];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Wrap(
          spacing: 8,
          runSpacing: 4,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            for (final type in [false, true])
              ChoiceChip(
                label: Text(type ? '概念礼装' : '从者'),
                selected: equip == type,
                onSelected: (_) {
                  if (equip != type) {
                    equip = type;
                    fetch();
                  }
                },
              ),
            if (count != null) Text('库存 $count', style: caption),
            if (book.native && w.device['layer'] == 'cn')
              ...growthActions(
                context,
                book,
                () => fetch(keepList: true),
                onFarm: widget.onFarm,
              ),
            if (book.native && w.device['layer'] == 'cn')
              TextButton.icon(
                icon: const Icon(Icons.tune),
                label: const Text('BOX 管理'),
                onPressed: () async {
                  try {
                    // Restoring focus to the pinned search field on pop would
                    // scroll the inventory back to the beginning.
                    FocusManager.instance.primaryFocus?.unfocus();
                    final current = (book, scope);
                    final changed = await boxManager(
                      context,
                      book,
                      onFarm: widget.onFarm,
                    );
                    if (mounted && changed && current == (book, w.draftScope)) {
                      await fetch(keepList: true);
                    }
                  } catch (e) {
                    if (context.mounted) toast(context, message(e));
                  }
                },
              ),
            if (w.device['layer'] == 'cn')
              TextButton.icon(
                onPressed: widget.scan,
                icon: const Icon(Icons.document_scanner_outlined),
                label: const Text('扫描 BOX'),
              ),
          ],
        ),
        gap,
        Expanded(
          child: error != null
              ? Center(
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Blank(error!, icon: Icons.error_outline),
                      TextButton(onPressed: fetch, child: const Text('重试')),
                    ],
                  ),
                )
              : records == null
              ? const Center(child: CircularProgressIndicator())
              : CollectionBrowser(
                  key: ValueKey((w, scope, equip)),
                  model: book,
                  kind: equip ? EntryKind.equip : EntryKind.servant,
                  mode: CollectionMode.inventory,
                  records: records!,
                ),
        ),
      ],
    );
  }
}
