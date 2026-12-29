import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/collection.dart';
import 'package:maafgo_enhanced/library.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';
import 'package:maafgo_enhanced/widgets.dart';
import 'package:maafgo_enhanced/workshop/fields.dart';
import 'package:maafgo_enhanced/workshop/model.dart';

Json servant(int id, int stars, String job) => {
  'id': id,
  'rarity': stars,
  'name': '从者$id',
  'classKey': job,
  'cost': stars * 3,
  'className': switch (job) {
    'saber' => '剑(saber)',
    'archer' => '弓(archer)',
    'caster' => '术(caster)',
    _ => '仇(avenger)',
  },
  'collectionNo': id,
  'aliases': [id + 10000],
  'searchAliases': ['昵称$id'],
  'npFilter': {
    'cards': ['Arts'],
    'types': ['辅助宝具'],
  },
};
Json equip(int id, int rarity, String kind, String effect) => {
  'id': id,
  'image': id != 4,
  'name': '礼装$id',
  'rarity': rarity,
  'common': id == 1,
  'filters': {
    'kind': kind,
    'kindLabel': kind == 'normal' ? '普通礼装' : '羁绊礼装',
    'mlb': {
      'initialNp': id * 10,
      'tags': [effect],
    },
  },
  'effectLabels': {effect: effect == 'npStart' ? '初始 NP' : '羁绊获取'},
};
Json records() => {
  'defaults': {
    'newBattle': {'team': <String, dynamic>{}, 'actions': []},
  },
  'servants': [
    servant(1, 5, 'archer'),
    servant(2, 2, 'saber'),
    servant(3, 5, 'saber'),
    servant(4, 0, 'avenger'),
    for (int i = 5; i <= 51; i++) servant(i, 4, 'caster'),
  ],
  'equips': [
    equip(1, 4, 'normal', 'npStart'),
    equip(2, 5, 'bond', 'bond'),
    equip(3, 4, 'normal', 'npStart'),
    equip(4, 4, 'normal', 'npStart'),
  ],
  'mysticCodes': [],
};

class _Api implements Gateway {
  final pages = <int>[];
  @override
  Future<Json> catalog(Json device) async => records();
  @override
  Future<Json> call(String name, Json args) async {
    expect(name, 'inventory');
    final page = args['page'] as int;
    pages.add(page);
    final list = args['kind'] == 'equips'
        ? [1, 2]
        : [
            for (int i = 1; i <= 51; i++)
              if (i != 4) i,
            200,
          ];
    return {
      'total': list.length,
      'items': [
        for (final i in list.skip((page - 1) * 50).take(50))
          <String, dynamic>{
            'id': i,
            'level': i,
            'name': i == 200 ? '自定义从者' : '',
            'skillLvs': [8, 9, 10],
          },
      ],
    };
  }

  @override
  Future<void> close() async {}
  @override
  String? portrait(int id, bool equip) => null;
}

void main() {
  final cat = Catalog(records());
  test('merge ownership by canonical id and preserve unindexed entries', () {
    final rows = collectionRows(
      cat,
      EntryKind.servant,
      CollectionMode.inventory,
      [
        {'id': 10001, 'level': 100},
        {'id': 9000, 'name': '未收录', 'rarity': 3},
      ],
    );
    expect(rows.where((e) => e['owned'] == true).length, 2);
    expect(rows.first['name'], '从者1');
    expect(rows.first['level'], 100);
    expect(rows.any((e) => e['id'] == 1), false);
    expect(rows[1]['name'], '未收录');
  });
  test('genuine zero stars, class ordering, multiselect and aliases', () {
    final f = CollectionFilter(EntryKind.servant, CollectionMode.picker);
    final g = f.sections(cat.servants);
    expect(g.first.map((e) => e['id']), [3, 2]);
    expect(g[1].single['name'], '从者1');
    f.classes.addAll(['saber', 'archer']);
    f.stars.add(5);
    expect(f.sections(cat.servants).length, 2);
    f.query = '昵称3 saber';
    expect(f.sections(cat.servants).single.single['id'], 3);
    f.classes.clear();
    f.stars
      ..clear()
      ..add(0);
    f.query = '';
    expect(f.sections(cat.servants).single.single['id'], 4);
  });
  test('CE type and effect filters do not expand selectable templates', () {
    final list = collectionRows(
      cat,
      EntryKind.equip,
      CollectionMode.picker,
      cat.equips,
    );
    final f = CollectionFilter(EntryKind.equip, CollectionMode.picker)
      ..group = 'kind';
    expect(f.sections(list).length, 2);
    f.advanced = {
      'sort': 'initialNp',
      'kind': 'normal',
      'effects': ['npStart'],
    };
    expect(f.sections(list).single.map((e) => e['id']), [3, 1]);
    f.reverse = true;
    expect(f.sections(list).single.map((e) => e['id']), [1, 3]);
    f.common = true;
    expect(f.sections(list).single.single['id'], 1);
    f.query = '初始 NP';
    expect(f.sections(list).single.single['id'], 1);
  });
  test('correction status and level sorting preserve row data', () {
    final items = collectionRows(
      cat,
      EntryKind.servant,
      CollectionMode.corrections,
      [
        {
          'id': 1,
          'values': {'lv': 20},
          'manual': ['lv'],
        },
        {
          'id': 2,
          'values': {'lv': 75},
          'missing': ['tdLv'],
        },
      ],
    );
    final f = CollectionFilter(EntryKind.servant, CollectionMode.corrections)
      ..group = 'none'
      ..advanced = {'sort': 'level'};
    expect(f.sections(items).single.first['id'], 2);
    f.status = 'manual';
    expect(f.sections(items).single.single['id'], 1);
    f.status = 'missing';
    expect(f.sections(items).single.single['id'], 2);
  });
  for (final width in [320.0, 360.0, 800.0, 1230.0]) {
    testWidgets(
      'BOX filters span all pages, including unknown IDs, at $width',
      (t) async {
        t.view.devicePixelRatio = 1;
        t.view.physicalSize = Size(width, 720);
        addTearDown(t.view.reset);
        final api = _Api(),
            w = Workspace(api, true, {'instance': 'demo', 'layer': 'cn'});
        await t.pumpWidget(
          MaterialApp(
            theme: consoleTheme(),
            home: Scaffold(body: BoxBrowser(w, () {})),
          ),
        );
        await t.pumpAndSettle();
        expect(api.pages, [1, 2]);
        expect(t.takeException(), isNull);
        await t.enterText(find.byType(TextField), '自定义');
        await t.pumpAndSettle();
        expect(find.text('自定义从者'), findsOneWidget);
        await t.enterText(find.byType(TextField), '昵称4 avenger');
        await t.pumpAndSettle();
        expect(find.text('从者4'), findsNothing);
        if (width < 735) {
          await t.tap(find.byTooltip('分类与筛选'));
          await t.pumpAndSettle();
        }
        await t.tap(find.text('仅持有').last);
        await t.pumpAndSettle();
        if (width < 735) {
          await t.tap(find.text('查看结果'));
          await t.pumpAndSettle();
        }
        expect(find.text('从者4'), findsOneWidget);
        expect(t.takeException(), isNull);
        expect(api.pages, [1, 2]);
        await t.tap(find.byTooltip('切换到紧凑图鉴'));
        await t.pumpAndSettle();
        expect(find.text('从者4'), findsOneWidget);
        expect(t.takeException(), isNull);
        await t.tap(find.text('概念礼装').first);
        await t.pumpAndSettle();
        expect(find.text('礼装2'), findsOneWidget);
        expect(find.text('礼装3'), findsNothing);
        expect(t.takeException(), isNull);
      },
    );
  }
  testWidgets(
    'Picker class, rarity and effects narrow results before selection',
    (t) async {
      t.view.devicePixelRatio = 1;
      t.view.physicalSize = const Size(1200, 800);
      addTearDown(t.view.reset);
      final m = WorkshopModel(Workspace(_Api(), false, {}));
      await m.loadCatalog();
      Json? chosen;
      await t.pumpWidget(
        MaterialApp(
          theme: consoleTheme(),
          home: Scaffold(
            body: Builder(
              builder: (ctx) => Column(
                children: [
                  for (final kind in [EntryKind.servant, EntryKind.equip])
                    TextButton(
                      onPressed: () async {
                        chosen = await catalogPicker(ctx, m, kind);
                      },
                      child: Text(kind.name),
                    ),
                ],
              ),
            ),
          ),
        ),
      );
      await t.tap(find.text('servant'));
      await t.pumpAndSettle();
      for (final name in ['剑', '★ 5', '从者3']) {
        await t.tap(find.text(name).first);
        await t.pumpAndSettle();
      }
      expect(chosen?['id'], 3);
      await t.tap(find.text('equip'));
      await t.pumpAndSettle();
      for (final name in ['初始 NP', '常用礼装', '礼装1']) {
        await t.tap(find.text(name).first);
        await t.pumpAndSettle();
      }
      expect(chosen?['id'], 1);
      expect(t.takeException(), isNull);
    },
  );
}
