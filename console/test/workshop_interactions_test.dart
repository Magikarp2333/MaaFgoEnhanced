import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';
import 'package:maafgo_enhanced/widgets.dart';
import 'package:maafgo_enhanced/workshop/box.dart';
import 'package:maafgo_enhanced/workshop/growth.dart';
import 'package:maafgo_enhanced/workshop/model.dart';
import 'package:maafgo_enhanced/workshop/tools.dart';

import 'console_test.dart' show click;
import 'native_workshop_test.dart' show NativeFixture;

class _Api extends NativeFixture {
  final searches = <Json>[];
  final edits = <Json>[];
  bool pollFails = false;
  int cancelled = 0;

  @override
  Future<Json> call(String name, Json args) async {
    if (name == 'farm_search') {
      searches.add(copyJson(args));
      if (pollFails) return {'status': 'running', 'searchId': 'waiting'};
      if (searches.length == 1) throw const FormatException('条件冲突');
      if (searches.length == 2) return {'status': 'failed', 'message': '无解'};
    }
    if (name == 'farm_status') throw StateError('查询失败');
    if (name == 'farm_cancel') {
      expect(args['searchId'], 'waiting');
      cancelled++;
      return {};
    }
    return super.call(name, args);
  }

  @override
  Future<Json> workshop(Json device, String method, Json args) async {
    if (method == 'box' && args['route'] == 'edit') {
      edits.add(args['body']);
      return {};
    }
    if (method == 'growth') {
      final current = <String, dynamic>{
        'ascension': 2,
        'skills': [3, 3, 3],
        'appendSkills': [0, 0, 0, 0, 0],
        'grail': 0,
        'bondLimit': 10,
        'fouHp': 1,
        'costume:1': 0,
      };
      return {
        'profile': 'box',
        'plan': 'a',
        'revision': 'v1',
        'profiles': [
          {'id': 'box', 'name': '规划档'},
        ],
        'plans': [
          {'id': 'a', 'name': '当前方案'},
        ],
        'servants': [
          {
            'name': '演练剑士',
            'id': 100100,
            'no': 1,
            'rarity': 5,
            'owned': true,
            'planned': true,
            'current': current,
            'target': {
              ...current,
              'grail': 3,
              'bondLimit': 11,
              'fouHp': 5,
              'costume:1': 1,
            },
            'extras': [
              {'key': 'grail', 'label': '圣杯转临次数', 'min': 0, 'max': 10},
              {'key': 'bondLimit', 'label': '羁绊上限', 'min': 10, 'max': 15},
              {'key': 'fouHp', 'label': '四星芙芙 · HP', 'min': 0, 'max': 50},
              {'key': 'costume:1', 'label': '灵衣 · 演练', 'min': 0, 'max': 1},
            ],
          },
        ],
      };
    }
    return super.workshop(device, method, args);
  }
}

Future<WorkshopModel> _start(
  WidgetTester t,
  _Api api, {
  double width = 360,
}) async {
  t.view.devicePixelRatio = 1;
  t.view.physicalSize = Size(width, 820);
  addTearDown(t.view.reset);
  final w = Workspace(api, true, {'instance': 'demo', 'layer': 'cn'});
  final book = WorkshopModel(w);
  final catalog = await book.loadCatalog();
  catalog.byId[100100]!.addAll(<String, Object>{
    'skills': [
      {'name': '领袖气质'},
    ],
    'appendSkills': [
      {'name': '魔力装填', 'num': 2},
    ],
  });
  await t.pumpWidget(
    MaterialApp(
      theme: consoleTheme(),
      home: Scaffold(
        body: Builder(
          builder: (ctx) => Column(
            children: [
              TextButton(
                onPressed: () => farmTeam(ctx, book),
                child: const Text('配队'),
              ),
              TextButton(
                onPressed: () =>
                    rotation(ctx, book, (edit) => edit(book.document)),
                child: const Text('轮换'),
              ),
              TextButton(
                onPressed: () => correct(
                  ctx,
                  book,
                  {
                    'revision': 'r1',
                    'fields': {
                      'servants': ['lv', 'skillLvs', 'appendLvs'],
                    },
                  },
                  'servants',
                  {
                    'id': 100100,
                    'name': '测试剑士',
                    'values': {
                      'lv': 90,
                      'appendLvs': [0, 1, 0, 0, 0],
                    },
                    'manual': ['appendLvs'],
                  },
                ),
                child: const Text('修正'),
              ),
              ...growthActions(ctx, book, () async {}),
            ],
          ),
        ),
      ),
    ),
  );
  await t.pumpAndSettle();
  return book;
}

void main() {
  testWidgets(
    'Retry after request failure and no solution keeps inputs, never permissions',
    (t) async {
      final api = _Api()..executableGrand = true;
      final model = await _start(t, api);
      await click(t, '配队');
      await t.enterText(find.byType(TextField).first, '94145437');
      await t.enterText(find.byType(TextField).at(1), '2');
      await t.enterText(find.byType(TextField).at(3), '17');
      await click(t, '仅用本地资料');
      await click(t, '关卡资料');
      expect(find.textContaining('已自动匹配日服'), findsOneWidget);
      await click(t, '搜索队伍');
      expect(find.text('条件冲突'), findsOneWidget);
      expect(api.searches.single['options'], isNot(contains('jpEnemyHash')));
      expect(api.searches.single['options']['offline'], false);
      expect(
        model.workspace.transientForms['farm-edit']!['options'],
        isNot(contains('jpEnemyHash')),
      );
      await click(t, '修改条件重试');
      expect(api.searches.length, 1);
      expect(find.textContaining('联网查询 Atlas'), findsNothing);
      expect(find.text('确认使用日服敌方数据'), findsNothing);
      await click(t, '搜索队伍');
      expect(api.searches.last['questId'], 94145437);
      expect(api.searches.last['phase'], 2);
      expect(api.searches.last['options'], {
        'count': 17,
        'offline': true,
        'maxTrials': 24,
      });
      expect(find.text('无解'), findsOneWidget);
      await click(t, '关闭');
      await click(t, '配队');
      expect(find.text('17'), findsOneWidget);
      await t.enterText(find.byType(TextField).first, '93000003');
      await click(t, '搜索队伍');
      await click(t, '关闭');
      expect(model.workspace.transientForms, isEmpty);
      expect(api.log.map((e) => e.$1), isNot(contains('farm_prepare')));
      expect(t.takeException(), isNull);
    },
  );

  testWidgets(
    'Retry cancels a failed poll before reopening, explicit cancel discards inputs',
    (t) async {
      final api = _Api()..pollFails = true;
      final model = await _start(t, api, width: 920);
      await click(t, '配队');
      await t.enterText(find.byType(TextField).first, '1234');
      await t.pumpAndSettle();
      await click(t, '搜索队伍');
      expect(api.searches, hasLength(1));
      await t.pump(const Duration(seconds: 1));
      await t.pumpAndSettle();
      expect(find.textContaining('查询失败'), findsOneWidget);
      await click(t, '修改条件重试');
      expect(api.cancelled, 1);
      expect(find.text('1234'), findsOneWidget);
      await click(t, '取消');
      expect(model.workspace.transientForms, isEmpty);
    },
  );

  testWidgets('Retry cannot carry a failed search into another account', (
    t,
  ) async {
    final api = _Api();
    final book = await _start(t, api);
    await click(t, '配队');
    await t.enterText(find.byType(TextField).first, '1234');
    await t.pumpAndSettle();
    await click(t, '搜索队伍');
    book.workspace.inventory = {
      'account': {'tag': 'different'},
    };
    book.workspace.resetInputs();
    await click(t, '修改条件重试');
    expect(api.searches, hasLength(1));
    expect(book.workspace.transientForms, isEmpty);
    expect(find.text('自动配队 · 国服'), findsNothing);
  });

  for (final flexible in [false, true]) {
    testWidgets(
      'Rotation slots follow party and skip unavailable members, flexible=$flexible',
      (t) async {
        final book = await _start(t, _Api());
        if (!flexible) {
          book.document['team'] = {
            front: [
              {'svtId': 100100},
              null,
              null,
            ],
            back: [
              {'svtId': 2},
              {'svtId': 3, 'supportType': 'friend'},
              null,
            ],
          };
        }
        book.document['maaBondRotation'] = {
          'enabled': true,
          'replaceMax': true,
          'replaceNine': false,
          'servantIds': [5, 6],
        };
        await click(t, '轮换');
        Tile slot(int i) =>
            t.widget<Tile>(find.byKey(ValueKey('rotation-slot-$i')));
        expect(find.text('前排'), findsOneWidget);
        expect(find.text('后排'), findsOneWidget);
        if (flexible) {
          expect(find.text('待编队'), findsNWidgets(6));
          for (int i = 1; i <= 6; i++) {
            expect(slot(i).tap, isNotNull);
          }
        } else {
          expect(find.text('测试剑士'), findsOneWidget);
          expect(find.text('助战 · 跳过'), findsOneWidget);
          expect(find.text('空位 · 跳过'), findsNWidgets(3));
          expect(slot(5).tap, isNull);
          expect(slot(6).tap, isNull);
        }
        await click(t, '只换后排');
        expect(slot(1).selected, false);
        expect(slot(4).selected, true);
        if (!flexible) {
          await click(t, '1 · 从者 #5');
          await t.tap(find.byType(ListTile).last);
          await t.pumpAndSettle();
          expect(find.text('1 · 从者 #6'), findsOneWidget);
          await click(t, '撤销名单修改');
          expect(find.text('1 · 从者 #5'), findsOneWidget);
        }
        await click(t, '应用');
        final cfg = book.document['maaBondRotation'];
        expect(cfg['slots'], flexible ? [4, 5, 6] : [4]);
        expect(cfg['servantIds'], [5, 6]);
        expect(t.takeException(), isNull);
      },
    );
  }

  testWidgets(
    'Skill grids validate each cell, support grouped paste and keep revision',
    (t) async {
      final api = _Api();
      await _start(t, api);
      await click(t, '修正');
      Finder cell(String group, int i) => find.byKey(ValueKey('$group-$i'));
      bool enabled() =>
          t
              .widget<FilledButton>(find.widgetWithText(FilledButton, '保存修正'))
              .onPressed !=
          null;
      Future<void> enter(String field, int i, String text) async {
        await t.enterText(cell(field, i), text);
        await t.pumpAndSettle();
      }

      expect(find.byTooltip('领袖气质'), findsOneWidget);
      expect(find.byTooltip('魔力装填'), findsOneWidget);
      expect(
        t.widget<TextField>(cell('skillLvs', 0)).controller!.text,
        isEmpty,
      );
      await enter('skillLvs', 0, '10');
      expect(enabled(), isFalse);
      expect(find.text('待填'), findsNWidgets(2));
      await enter('skillLvs', 2, '10/9/11');
      expect(enabled(), isFalse);
      expect(find.text('0–10'), findsOneWidget);
      await enter('skillLvs', 2, '8');
      expect(enabled(), isTrue);
      await enter('appendLvs', 0, '1，2,3,4');
      expect(enabled(), isFalse);
      expect(find.textContaining('一次粘贴 5 个等级'), findsOneWidget);
      await enter('appendLvs', 0, '1，2,3,4,5');
      expect(enabled(), isTrue);
      await enter('appendLvs', 2, '0 10 0 5 8');
      await click(t, '保存修正');
      expect(api.edits.single, {
        'id': 100100,
        'revision': 'r1',
        'kind': 'servants',
        'fields': {
          'skillLvs': [10, 9, 8],
          'appendLvs': [0, 10, 0, 5, 8],
        },
      });
      expect(t.takeException(), isNull);
    },
  );

  testWidgets(
    'Unknown levels stay absent, only restore clears the manual override',
    (t) async {
      final api = _Api();
      await _start(t, api, width: 960);
      await click(t, '修正');
      await t.enterText(find.byKey(const ValueKey('skillLvs-1')), '3');
      await t.pumpAndSettle();
      await click(t, '还原本组');
      await click(t, '恢复识别');
      await click(t, '撤销');
      expect(
        t
            .widget<TextField>(find.byKey(const ValueKey('appendLvs-1')))
            .controller!
            .text,
        '1',
      );
      await click(t, '恢复识别');
      await click(t, '保存修正');
      expect(api.edits.single['fields'], {'appendLvs': null});
    },
  );

  testWidgets('Extra-only goals show the actual differences on a narrow list', (
    t,
  ) async {
    await _start(t, _Api());
    await click(t, '养成规划');
    for (final text in [
      '圣杯转临次数   0 → 3',
      '羁绊上限   10 → 11',
      '四星芙芙 · HP   1 → 5',
      '灵衣 · 演练   未解锁 → 已解锁',
    ]) {
      expect(find.text(text), findsOneWidget);
    }
    expect(find.textContaining('目标   再临'), findsNothing);
    expect(t.takeException(), isNull);
  });
}
