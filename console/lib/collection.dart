import 'dart:io';

import 'package:material_ui/material_ui.dart';

import 'session.dart';
import 'widgets.dart';
import 'workshop/catalog.dart' as facts;
import 'workshop/fields.dart';
import 'workshop/model.dart';

enum CollectionMode { inventory, picker, corrections }

const _classes = {
  ...standardClassLabels,
  'shielder': '盾',
  'ruler': '尺',
  'avenger': '仇',
  'moonCancer': '月',
  'alterEgo': '他',
  'foreigner': '降',
  'pretender': '伪',
  'beast': '兽',
};
const _cardTypes = {'Buster': '红卡', 'Arts': '蓝卡', 'Quick': '绿卡'};
const _sortNames = {
  'id': '图鉴序号',
  'rarity': '星级',
  'name': '名称',
  'cost': 'COST',
  'level': '等级',
  'bond_level': '羁绊',
  'tdLv': '宝具等级',
  'initialNp': '初始 NP',
  'atkMax': '最高 ATK',
  'hpMax': '最高 HP',
};
const _groupNames = {
  'class': '职阶',
  'rarity': '星级',
  'kind': '礼装类型',
  'source': '来源',
  'statType': '属性',
  'cost': 'COST',
  'none': '不分组',
};

String _class(Json row) {
  final key = row['classKey'] ?? row['class'];
  if (key == 'unBeast') return 'beast';
  if (key != null && key != '') return key;
  final short = classOf(row);
  return _classes.keys.where((k) => _classes[k] == short).firstOrNull ??
      (short.isEmpty ? 'unknown' : short);
}

String _label(Json row, String group) {
  final f = row['filters'];
  return switch (group) {
    'class' =>
      _classes[_class(row)] ?? (classOf(row).isEmpty ? '未知职阶' : classOf(row)),
    'rarity' => row['rarity'] == null ? '星级未知' : '★ ${row['rarity']}',
    'kind' => f?['kindLabel'] ?? '类型未知',
    'source' => f?['sourceLabel'] ?? '来源未知',
    'statType' => facts.statNames[f?['statType']] ?? '属性未知',
    'cost' => row['cost'] == null ? 'COST 未知' : 'COST ${row['cost']}',
    _ => '全部',
  };
}

int _weight(Json row, String group) {
  switch (group) {
    case 'class':
      final pos = _classes.keys.toList().indexOf(_class(row));
      return pos < 0 ? 100 : pos;
    case 'rarity':
      return -(row['rarity'] as int? ?? -1);
    case 'cost':
      return row['cost'] ?? 1000;
    case 'kind':
      return switch (row['filters']?['kind']) {
        'normal' => 0,
        'bond' => 1,
        null || 'unknown' => 3,
        _ => 2,
      };
    default:
      return 0;
  }
}

/// Inventory is authoritative for ownership. Preserve unindexed imports and
/// alternate IDs, and never expand the set of executable CE templates.
List<Json> collectionRows(
  Catalog? cat,
  EntryKind kind,
  CollectionMode mode,
  List<Json> data,
) {
  final picker = mode == CollectionMode.picker;
  if (picker) {
    return kind == EntryKind.equip
        ? data.where((e) => e['image'] == true).toList()
        : data;
  }
  final lookup = switch (kind) {
    EntryKind.servant => cat?.byId,
    EntryKind.equip => cat?.byCe,
    EntryKind.master => cat?.byMaster,
  };
  final seen = <int>{};
  final merged = <Json>[];
  for (final item in data) {
    final meta = lookup?[item['id']];
    if (meta != null) seen.add(meta['id']);
    final values = item['values'] as Json? ?? {};
    merged.add(<String, dynamic>{
      ...?meta,
      ...item,
      if (meta?['name'] != null && (item['name'] ?? '').isEmpty)
        'name': meta!['name'],
      if (meta?['rarity'] != null && item['rarity'] == null)
        'rarity': meta!['rarity'],
      if (values['lv'] != null) 'level': values['lv'],
      if (values['tdLv'] != null) 'tdLv': values['tdLv'],
      'owned': true,
    });
  }
  if (mode == CollectionMode.inventory && cat != null) {
    final all = kind == EntryKind.servant ? cat.servants : cat.equips;
    for (final item in all) {
      if (!seen.contains(item['id'])) merged.add({...item, 'owned': false});
    }
  }
  return merged;
}

String _search(Json row) {
  final f = row['filters'];
  return [
    row['id'],
    row['name'],
    row['nameJp'],
    row['collectionNo'],
    row['no'],
    row['aliases'],
    row['searchAliases'],
    row['className'],
    _class(row),
    _label(row, 'class'),
    row['np'],
    row['npFilter']?['types'],
    row['npFilter']?['cards'],
    for (final color in row['npFilter']?['cards'] ?? []) _cardTypes[color],
    f?['kindLabel'],
    f?['sourceLabel'],
    facts.statNames[f?['statType']],
    ...?((row['effectLabels'] as Map?)?.values),
  ].whereType<Object>().join(' ').toLowerCase();
}

class CollectionFilter {
  CollectionFilter(this.kind, this.mode) {
    owned = mode == CollectionMode.inventory;
    group = switch (kind) {
      EntryKind.servant => 'class',
      EntryKind.equip => 'rarity',
      _ => 'none',
    };
  }
  final EntryKind kind;
  final CollectionMode mode;
  bool get ce => kind == EntryKind.equip;
  bool get servant => kind == EntryKind.servant;
  bool owned = false, common = false, reverse = false;
  late String group;
  String query = '', status = 'all';
  final classes = <String>{};
  final stars = <int>{};
  Json advanced = {};
  String get sort => advanced['sort'] ?? (servant ? 'rarity' : 'id');
  bool get active =>
      query.isNotEmpty ||
      status != 'all' ||
      common ||
      owned != (mode == CollectionMode.inventory) ||
      classes.isNotEmpty ||
      stars.isNotEmpty ||
      advanced.isNotEmpty ||
      reverse;

  num? _number(Json e, String key) => switch (key) {
    'id' => e['collectionNo'] ?? e['no'] ?? e['id'],
    'initialNp' => e['filters']?[advanced['state'] ?? 'mlb']?['initialNp'],
    'atkMax' || 'hpMax' => e['filters']?[key],
    'level' => e['level'] ?? e['training']?['level'],
    'tdLv' => e['tdLv'] ?? e['training']?['tdLv'],
    _ => e[key],
  };
  int compare(Json a, Json b) {
    int order;
    if (sort == 'name') {
      order = (a['name'] ?? '').toString().compareTo(
        (b['name'] ?? '').toString(),
      );
    } else {
      final av = _number(a, sort), bv = _number(b, sort);
      if ((av == null) != (bv == null)) return av == null ? 1 : -1;
      order = av == null ? 0 : av.compareTo(bv!);
      if (!['id', 'cost'].contains(sort)) order = -order;
    }
    if (order != 0) return reverse ? -order : order;
    return (_number(a, 'id') ?? 0).compareTo(_number(b, 'id') ?? 0);
  }

  List<List<Json>> sections(List<Json> entries, {List<String>? searchIndex}) {
    final terms = query
        .trim()
        .toLowerCase()
        .split(RegExp(r'\s+'))
        .where((s) => s.isNotEmpty)
        .toList();
    final groups = <String, List<Json>>{};
    for (final (i, e) in entries.indexed) {
      if (owned && e['owned'] != true || common && e['common'] != true) {
        continue;
      }
      if (status != 'all' && (e[status] as List? ?? []).isEmpty) continue;
      if (classes.isNotEmpty && !classes.contains(_class(e))) continue;
      if (stars.isNotEmpty && !stars.contains(e['rarity'] ?? -1)) continue;
      if (terms.isNotEmpty &&
          !terms.every((searchIndex?[i] ?? _search(e)).contains)) {
        continue;
      }
      if (advanced.isNotEmpty && !facts.matches(e, advanced, ce)) continue;
      (groups[_label(e, group)] ??= []).add(e);
    }
    final result = groups.values.toList();
    for (final rows in result) {
      rows.sort(compare);
    }
    result.sort((a, b) {
      final delta = _weight(a.first, group).compareTo(_weight(b.first, group));
      return delta != 0
          ? delta
          : _label(a.first, group).compareTo(_label(b.first, group));
    });
    return result;
  }
}

class _ClassMark extends StatelessWidget {
  const _ClassMark(this.row);
  final Json row;
  @override
  Widget build(BuildContext context) {
    final path = row['classIconPath'];
    if (path is! String) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(right: 3),
      child: Image.file(
        File(path),
        width: 19,
        height: 21,
        cacheWidth: 48,
        fit: BoxFit.contain,
        errorBuilder: (_, _, _) => const SizedBox.shrink(),
      ),
    );
  }
}

// Keep only the view, never inventory rows or controllers. A workspace may
// switch accounts and has independent views for servants and craft essences.
class _InventoryView {
  _InventoryView(EntryKind kind)
    : filter = CollectionFilter(kind, CollectionMode.inventory);

  CollectionFilter filter;
  double offset = 0;
  static final _views = Expando<Map<(Object, EntryKind), _InventoryView>>();

  static _InventoryView of(WorkshopModel model, EntryKind kind) {
    final w = model.workspace;
    return (_views[w] ??= {}).putIfAbsent((
      w.draftScope,
      kind,
    ), () => _InventoryView(kind));
  }
}

/// Shared library for the personal BOX, workshop picker and correction dialog.
class CollectionBrowser extends StatefulWidget {
  const CollectionBrowser({
    required this.model,
    required this.kind,
    required this.mode,
    required this.records,
    this.onSelect,
    this.rowBuilder,
    super.key,
  });
  final WorkshopModel model;
  final EntryKind kind;
  final CollectionMode mode;
  final List<Json> records;
  final ValueChanged<Json>? onSelect;
  final Widget Function(BuildContext, Json)? rowBuilder;
  @override
  State<CollectionBrowser> createState() => _CollectionBrowserState();
}

class _CollectionBrowserState extends State<CollectionBrowser> {
  _InventoryView? inventoryView;
  late CollectionFilter selection;
  final search = TextEditingController();
  late final ScrollController scroll;
  late List<Json> entries;
  late List<String> index;
  final collapsed = <String>{};
  bool loading = false;
  bool get picker => widget.mode == CollectionMode.picker;
  bool get correcting => widget.mode == CollectionMode.corrections;
  bool get master => widget.kind == EntryKind.master;
  bool get gallery =>
      !master &&
      !correcting &&
      widget.model.preferences['collectionGallery'] == true;
  bool get ce => widget.kind == EntryKind.equip;
  String get preferenceKey => widget.kind.name;

  @override
  void initState() {
    super.initState();
    initialize();
    scroll = ScrollController(
      initialScrollOffset: inventoryView?.offset ?? 0,
      keepScrollOffset: inventoryView == null,
    );
    scroll.addListener(() => inventoryView?.offset = scroll.offset);
  }

  void initialize() {
    inventoryView = widget.mode == CollectionMode.inventory
        ? _InventoryView.of(widget.model, widget.kind)
        : null;
    selection =
        inventoryView?.filter ?? CollectionFilter(widget.kind, widget.mode);
    if (picker) {
      selection.advanced = copyJson(
        widget.model.preferences[preferenceKey] ?? {},
      );
    }
    search.text = selection.query;
    reindex();
  }

  void reindex() {
    entries = collectionRows(
      widget.model.catalog,
      widget.kind,
      widget.mode,
      widget.records,
    );
    index = entries.map(_search).toList();
  }

  @override
  void didUpdateWidget(CollectionBrowser old) {
    super.didUpdateWidget(old);
    if (widget.model != old.model ||
        widget.kind != old.kind ||
        widget.mode != old.mode) {
      initialize();
      collapsed.clear();
    } else if (widget.records != old.records) {
      reindex();
    }
  }

  @override
  void dispose() {
    search.dispose();
    scroll.dispose();
    super.dispose();
  }

  void modify(VoidCallback apply) {
    if (scroll.hasClients) scroll.jumpTo(0);
    setState(() {
      apply();
      collapsed.clear();
    });
  }

  void reset() => modify(() {
    selection = CollectionFilter(widget.kind, widget.mode);
    inventoryView?.filter = selection;
    search.clear();
    if (picker) widget.model.preferences.remove(preferenceKey);
  });

  Future<void> advancedFilters() async {
    if (loading) return;
    setState(() => loading = true);
    try {
      if (ce && widget.model.native) {
        await widget.model.loadDetails();
        if (!mounted) return;
        reindex();
      }
      final f = await facts.filters(
        context,
        widget.model,
        ce,
        selection.advanced,
      );
      if (mounted && f != null) {
        modify(() {
          selection.advanced = f;
          if (picker) widget.model.preferences[preferenceKey] = copyJson(f);
        });
      }
    } catch (e) {
      if (mounted) toast(context, '无法读取图鉴筛选条件，请重试');
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Widget chip(
    String name,
    bool selected,
    VoidCallback tap, {
    Widget? icon,
    String? hint,
    Color? accent,
  }) {
    final color = selected ? sea : accent ?? muted;
    final child = Material(
      borderRadius: small,
      color: selected ? foam : surface,
      child: InkWell(
        onTap: tap,
        borderRadius: small,
        child: Container(
          constraints: const BoxConstraints(minHeight: 34),
          padding: EdgeInsets.symmetric(
            horizontal: icon is _ClassMark ? 5 : 9,
            vertical: 5,
          ),
          decoration: BoxDecoration(
            border: Border.all(color: selected ? sea : edge),
            borderRadius: small,
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              ?icon,
              Text(name, style: strong.copyWith(color: color, fontSize: 13)),
            ],
          ),
        ),
      ),
    );
    return Semantics(
      button: true,
      selected: selected,
      child: hint == null ? child : Tooltip(message: hint, child: child),
    );
  }

  Widget menu(
    String hint,
    IconData icon,
    Map<String, String> items,
    String current,
    ValueChanged<String> select,
  ) {
    return PopupMenuButton<String>(
      tooltip: hint,
      onSelected: select,
      itemBuilder: (_) => [
        for (final option in items.entries)
          CheckedPopupMenuItem(
            value: option.key,
            checked: option.key == current,
            child: Text(option.value),
          ),
      ],
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 8, horizontal: 4),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 17, color: sea),
            const SizedBox(width: 4),
            Text(items[current] ?? hint, style: strong.copyWith(fontSize: 13)),
            const Icon(Icons.keyboard_arrow_down_rounded, size: 16),
          ],
        ),
      ),
    );
  }

  Widget order() {
    final groupKeys = [
      if (selection.servant) 'class',
      if (!master) 'rarity',
      if (ce) ...['kind', 'source', 'statType'],
      if (!master) 'cost',
      'none',
    ];
    final sortKeys = [
      'id',
      'name',
      if (!master) ...['rarity', 'cost'],
      if (!picker || selection.servant) 'level',
      if (selection.servant) ...[
        'tdLv',
        if (!picker && !correcting) 'bond_level',
      ],
      if (ce) ...['initialNp', 'atkMax', 'hpMax'],
    ];
    final descending =
        !['id', 'name', 'cost'].contains(selection.sort) != selection.reverse;
    return Wrap(
      spacing: 4,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        if (!master)
          menu(
            '分组方式',
            Icons.folder_copy_outlined,
            {
              for (final k in groupKeys)
                k: k == 'none' ? '不分组' : '按${_groupNames[k]}',
            },
            selection.group,
            (v) => modify(() => selection.group = v),
          ),
        menu(
          '组内排序',
          Icons.sort_rounded,
          {for (final k in sortKeys) k: _sortNames[k]!},
          selection.sort,
          (v) => modify(() {
            selection.advanced['sort'] = v;
            selection.reverse = false;
          }),
        ),
        IconButton(
          visualDensity: VisualDensity.compact,
          tooltip: descending ? '切换为升序' : '切换为降序',
          onPressed: () => modify(() => selection.reverse = !selection.reverse),
          icon: Icon(
            descending
                ? Icons.arrow_downward_rounded
                : Icons.arrow_upward_rounded,
            size: 17,
          ),
        ),
      ],
    );
  }

  List<Widget> quick(VoidCallback Function(VoidCallback) change) {
    final classes =
        <String, Json>{for (final e in entries) _class(e): e}.values.toList()
          ..sort((a, b) => _weight(a, 'class').compareTo(_weight(b, 'class')));
    final stars = entries.map((e) => e['rarity'] as int? ?? -1).toSet().toList()
      ..sort((a, b) => b.compareTo(a));
    final kinds = {
      for (final e in entries)
        if (e['filters']?['kind'] != null)
          e['filters']['kind']: e['filters']['kindLabel'],
    };
    final advanced = selection.advanced;
    void toggle<T>(Set<T> set, T k) {
      if (!set.remove(k)) set.add(k);
    }

    void filter(String k, dynamic value) {
      optional(advanced, k, advanced[k] == value ? null : value);
    }

    return [
      if (selection.servant)
        Wrap(
          spacing: 5,
          runSpacing: 6,
          children: [
            chip(
              '全部职阶',
              selection.classes.isEmpty,
              change(selection.classes.clear),
            ),
            for (final e in classes)
              chip(
                _label(e, 'class'),
                selection.classes.contains(_class(e)),
                change(() => toggle(selection.classes, _class(e))),
                icon: _ClassMark(e),
                hint: e['className'] ?? _label(e, 'class'),
              ),
          ],
        ),
      if (ce)
        Wrap(
          spacing: 6,
          runSpacing: 6,
          children: [
            chip(
              '全部类型',
              advanced['kind'] == null,
              change(() => advanced.remove('kind')),
            ),
            for (final e in kinds.entries)
              chip(
                e.value ?? e.key,
                advanced['kind'] == e.key,
                change(() => filter('kind', e.key)),
              ),
            chip(
              '常用礼装',
              selection.common,
              change(() => selection.common = !selection.common),
            ),
            for (final e in const {
              'npStart': '初始 NP',
              'bond': '羁绊加成',
              'qp': 'QP 获取',
              'eventDrop': '活动掉落',
            }.entries)
              chip(
                e.value,
                advanced['effects']?.contains(e.key) == true,
                change(() {
                  final list = advanced['effects'] ??= <dynamic>[];
                  if (!list.remove(e.key)) list.add(e.key);
                  if (list.isEmpty) advanced.remove('effects');
                }),
              ),
          ],
        ),
      if (!master)
        Wrap(
          spacing: 6,
          runSpacing: 6,
          children: [
            chip(
              '全部星级',
              selection.stars.isEmpty,
              change(selection.stars.clear),
            ),
            for (final star in stars)
              chip(
                star < 0 ? '未知' : '★ $star',
                selection.stars.contains(star),
                change(() => toggle(selection.stars, star)),
                accent: star >= 4 ? amber : null,
              ),
            if (!correcting)
              chip(
                '仅持有',
                selection.owned,
                change(() => selection.owned = !selection.owned),
                icon: Padding(
                  padding: const EdgeInsets.only(right: 4),
                  child: Icon(
                    Icons.inventory_2_outlined,
                    size: 14,
                    color: selection.owned ? sea : muted,
                  ),
                ),
              ),
          ],
        ),
      if (correcting)
        Wrap(
          spacing: 6,
          runSpacing: 6,
          children: [
            for (final e in const {
              'all': '全部',
              'missing': '缺少练度',
              'manual': '手动修正',
            }.entries)
              chip(
                e.value,
                selection.status == e.key,
                change(() => selection.status = e.key),
              ),
          ],
        ),
    ];
  }

  Future<void> compactFilters() async {
    await sheet<void>(
      context,
      '分类与筛选',
      (ctx, update) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        spacing: 12,
        children: [
          ...quick(
            (fn) => () {
              modify(fn);
              update(() {});
            },
          ),
          if (!master)
            OutlinedButton.icon(
              icon: const Icon(Icons.tune_rounded, size: 16),
              onPressed: () {
                Navigator.pop(ctx);
                advancedFilters();
              },
              label: const Text('高级筛选'),
            ),
          Row(
            children: [
              TextButton(
                onPressed: () {
                  reset();
                  update(() {});
                },
                child: const Text('重置'),
              ),
              const Spacer(),
              FilledButton(
                onPressed: () => Navigator.pop(ctx),
                child: const Text('查看结果'),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget searchBar(bool compact) {
    final hasAdvanced = selection.advanced.keys.any((k) => k != 'sort');
    return Row(
      children: [
        Expanded(
          child: TextField(
            controller: search,
            onChanged: (v) => modify(() => selection.query = v),
            decoration: InputDecoration(
              prefixIcon: const Icon(Icons.search_rounded),
              hintText: compact
                  ? '名称、编号或 ID'
                  : ce
                  ? '搜索礼装、编号或效果'
                  : '名称、别名、图鉴编号或 ID',
              suffixIcon: search.text.isEmpty
                  ? null
                  : IconButton(
                      tooltip: '清空搜索',
                      icon: const Icon(Icons.close_rounded, size: 17),
                      onPressed: () => modify(() {
                        search.clear();
                        selection.query = '';
                      }),
                    ),
            ),
          ),
        ),
        if (!compact) ...[space, order()],
        if (!master && !correcting)
          IconButton(
            tooltip: gallery ? '切换到详细列表' : '切换到紧凑图鉴',
            icon: Icon(
              gallery ? Icons.view_list_outlined : Icons.grid_view_rounded,
              size: 19,
            ),
            onPressed: () => modify(
              () => widget.model.preferences['collectionGallery'] = !gallery,
            ),
          ),
        if (!master || correcting) ...[
          const SizedBox(width: 6),
          if (loading)
            const Padding(
              padding: EdgeInsets.all(10),
              child: SizedBox.square(
                dimension: 20,
                child: CircularProgressIndicator(strokeWidth: 2),
              ),
            )
          else if (compact)
            IconButton(
              tooltip: '分类与筛选',
              onPressed: compactFilters,
              icon: Icon(
                Icons.tune_rounded,
                color: selection.active ? sea : muted,
              ),
            )
          else
            TextButton.icon(
              icon: const Icon(Icons.tune_rounded, size: 17),
              onPressed: advancedFilters,
              label: Text(hasAdvanced ? '筛选已开启' : '高级筛选'),
            ),
        ],
      ],
    );
  }

  Widget card(BuildContext context, Json row, double iconSize) {
    if (widget.rowBuilder != null) return widget.rowBuilder!(context, row);
    final stars = row['rarity'];
    final info = [
      if (!master && stars != null) '★ $stars',
      if (selection.servant) _label(row, 'class'),
      if (ce) _label(row, 'kind'),
      if (row['cost'] != null) 'COST ${row['cost']}',
      if (master && row['orderChange'] == true) '可换人',
      if (picker && row['owned'] == true) '持有',
    ];
    Future<void> details() async {
      final before = widget.model.details;
      await facts.catalogInfo(context, widget.model, row, ce);
      if (mounted && before != widget.model.details) setState(reindex);
    }

    final owned = row['owned'] == true;
    final abilities = row['effectLabels'] as Map?;
    final skills = row['skillLvs'] as List?;
    final name = row['name'] ?? 'ID ${row['id']}';
    if (gallery) {
      final badges = [
        if (stars != null) '★ $stars',
        if (selection.servant) _label(row, 'class'),
        if (owned && !picker && row['level'] != null) 'Lv.${row['level']}',
      ];
      return Tooltip(
        message: [name, ...info, if (picker) '长按查看详情'].join(' · '),
        child: GestureDetector(
          onLongPress: picker ? details : null,
          child: Tile(
            border: true,
            color: surface,
            padding: 6,
            tap: picker ? () => widget.onSelect!(row) : details,
            child: Column(
              mainAxisAlignment: MainAxisAlignment.center,
              spacing: 4,
              children: [
                SizedBox.square(
                  dimension: 62,
                  child: Stack(
                    children: [
                      Portrait(
                        widget.model.workspace.api,
                        row['id'],
                        size: 62,
                        equip: ce,
                      ),
                      if (owned && (!selection.owned || picker))
                        Positioned(
                          right: 0,
                          bottom: 0,
                          child: DecoratedBox(
                            decoration: BoxDecoration(
                              color: surface,
                              shape: BoxShape.circle,
                            ),
                            child: Icon(
                              Icons.check_circle_rounded,
                              size: 16,
                              color: sea,
                            ),
                          ),
                        ),
                    ],
                  ),
                ),
                Text(
                  name,
                  style: strong.copyWith(fontSize: 12),
                  overflow: TextOverflow.ellipsis,
                  maxLines: 1,
                ),
                Text(
                  badges.join('  '),
                  style: caption.copyWith(
                    fontSize: 11,
                    color: (stars ?? 0) >= 4 ? amber : muted,
                  ),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ],
            ),
          ),
        ),
      );
    }
    return Tile(
      border: true,
      color: surface,
      padding: 10,
      tap: picker ? () => widget.onSelect!(row) : details,
      child: Row(
        children: [
          master
              ? mysticImage(row, size: iconSize)
              : Portrait(
                  widget.model.workspace.api,
                  row['id'],
                  size: iconSize,
                  equip: ce,
                ),
          space,
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisAlignment: MainAxisAlignment.center,
              spacing: 3,
              children: [
                Text(
                  name,
                  style: strong,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
                if (info.isNotEmpty)
                  Text(
                    info.join('  ·  '),
                    style: caption,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                if (picker || !owned)
                  Text(
                    [
                      if (!picker) '库存未记录',
                      if (ce && abilities != null && abilities.isNotEmpty)
                        abilities.values.take(2).join(' · ')
                      else
                        'ID ${row['id']}',
                    ].join('  ·  '),
                    style: caption.copyWith(fontSize: 12),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  )
                else ...[
                  Text(
                    'Lv. ${row['level'] ?? '—'}   ${ce ? (row['limit_break_known'] == true ? (row['limit_break'] == true ? '已满破' : '未满破') : '满破未知') : '宝具 ${row['tdLv'] ?? '—'}'}${row['bond_level'] != null ? '   绊 ${row['bond_level']}' : ''}',
                    style: caption,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                  Text(
                    ce
                        ? (abilities?.values.isNotEmpty == true
                              ? abilities!.values.take(2).join(' · ')
                              : 'ID ${row['id']}')
                        : '技能  ${skills?.join(' / ') ?? '—'}',
                    style: caption.copyWith(fontSize: 12),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ],
              ],
            ),
          ),
          if (picker && !master)
            IconButton(
              tooltip: '查看详情',
              icon: const Icon(Icons.info_outline, size: 18),
              onPressed: details,
              visualDensity: VisualDensity.compact,
            ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final sections = selection.sections(entries, searchIndex: index);
    final total = sections.fold<int>(0, (n, rows) => n + rows.length);
    return LayoutBuilder(
      builder: (context, constraints) {
        final compact =
            constraints.maxWidth < 735 || constraints.maxHeight < 425 || master;
        final scale = MediaQuery.textScalerOf(context).scale(14) / 14;
        final columns =
            (constraints.maxWidth /
                    (gallery
                        ? (scale > 1.2 ? 124 : 98)
                        : (scale > 1.2 ? 310 : 258)))
                .floor()
                .clamp(1, gallery ? 16 : 5);
        final width = constraints.maxWidth / columns;
        final controls = compact
            ? <Widget>[order()]
            : quick(
                (fn) =>
                    () => modify(fn),
              );
        final toolbar = Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 8,
          children: [
            ...controls.take(controls.length - 1),
            Row(
              children: [
                Expanded(child: controls.last),
                if (selection.active)
                  IconButton(
                    tooltip: '重置筛选',
                    icon: const Icon(Icons.filter_alt_off_outlined, size: 17),
                    onPressed: reset,
                    visualDensity: VisualDensity.compact,
                  ),
                Text('$total 项', style: caption),
              ],
            ),
          ],
        );
        final search = ColoredBox(
          color: widget.mode == CollectionMode.inventory ? sky : surface,
          child: Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: searchBar(compact),
          ),
        );
        return CustomScrollView(
          controller: scroll,
          slivers: [
            if (constraints.maxHeight >= 240)
              PinnedHeaderSliver(child: search)
            else
              SliverToBoxAdapter(child: search),
            SliverToBoxAdapter(child: toolbar),
            if (sections.isEmpty)
              SliverToBoxAdapter(
                child: Blank(
                  correcting
                      ? '没有匹配的记录'
                      : selection.owned
                      ? '没有匹配的持有记录，可取消「仅持有」查看图鉴'
                      : '没有匹配项，请尝试其他名称或取消筛选',
                ),
              ),
            for (final rows in sections) ...[
              if (selection.group != 'none')
                SliverToBoxAdapter(child: _heading(rows)),
              if (!collapsed.contains(_label(rows.first, selection.group)))
                if (correcting)
                  SliverList.builder(
                    itemCount: rows.length,
                    itemBuilder: (ctx, i) => card(ctx, rows[i], 42),
                  )
                else
                  SliverGrid.builder(
                    gridDelegate: SliverGridDelegateWithFixedCrossAxisCount(
                      crossAxisCount: columns,
                      mainAxisExtent: gallery
                          ? 84 + 40 * scale.clamp(1, 3)
                          : 22 + (picker ? 75 : 95) * scale.clamp(1, 3),
                      mainAxisSpacing: 8,
                      crossAxisSpacing: 8,
                    ),
                    itemCount: rows.length,
                    itemBuilder: (ctx, i) =>
                        card(ctx, rows[i], width < 270 ? 46 : 56),
                  ),
            ],
          ],
        );
      },
    );
  }

  Widget _heading(List<Json> rows) {
    final name = _label(rows.first, selection.group),
        hidden = collapsed.contains(name);
    return Tile(
      padding: 8,
      tap: () => setState(() {
        if (!collapsed.remove(name)) collapsed.add(name);
      }),
      child: Row(
        children: [
          if (selection.group == 'class') _ClassMark(rows.first),
          Text(name, style: strong),
          space,
          Text('${rows.length}', style: caption),
          space,
          Expanded(child: Divider(color: edge)),
          Icon(hidden ? Icons.expand_more : Icons.expand_less, size: 18),
        ],
      ),
    );
  }
}
