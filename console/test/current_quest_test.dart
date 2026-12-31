import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/session.dart';

import 'console_test.dart' show start, click;
import 'native_workshop_test.dart' show NativeFixture;
import 'task_hub_test.dart' show MenuAgent;

const current = <String, dynamic>{
  'status': 'matched',
  'screen': 'confirm',
  'kind': 'event',
  'questId': 94100009,
  'phase': 2,
  'name': '活动关卡 90++',
  'detail': '演练活动',
  'ap': 40,
  'instance': 'mumu0',
};

class Live extends NativeFixture {
  final menu = MenuAgent();
  Json recognized = current;
  Completer<Json>? wait;
  bool jp = false;

  @override
  Future<Json> call(String name, Json args) async {
    if (name == 'capture_quest') {
      log.add((name, args));
      return await (wait?.future ?? Future.value(recognized));
    }
    if (name == 'inspect_mxu_task') return menu.call(name, args);
    final data = await super.call(name, args);
    if ((name == 'capabilities' || name == 'instances') &&
        data['instances'] is List) {
      final first = data['instances'].first;
      first['device'] = 'fixture:5555';
      if (jp) first['layer'] = 'jp';
    }
    return data;
  }

  @override
  Future<Json> workshop(Json device, String method, Json args) async {
    if (method == 'projectMetadata') return {};
    if (method == 'currentQuestTeams' || method == 'refreshQuestIndex') {
      log.add((method, args));
      return {'teams': <Json>[], 'total': 0};
    }
    return super.workshop(device, method, args);
  }

  List<Json> callsTo(String name) => [
    for (final e in log)
      if (e.$1 == name) e.$2,
  ];
}

void main() {
  const updateIndex = '联网更新关卡目录并重新识别';

  testWidgets(
    'Current event is the default and preview inherits the selected game quest',
    (t) async {
      final api = Live();
      await start(t, api);
      expect(api.callsTo('capture_quest'), [
        {'instance': 'mumu0'},
      ]);
      expect(find.text(current['name']), findsOneWidget);
      expect(find.text('宅邸残迹'), findsNothing);
      await click(t, '10');
      await click(t, '金苹果');
      await click(t, '按此关卡自动配队');
      expect(find.text('关卡 ID'), findsNothing);
      expect(find.text('周常与轮换'), findsNothing);
      await click(t, '搜索队伍');
      final search = api.callsTo('farm_search').single;
      expect(search['questId'], current['questId']);
      expect(search['phase'], 2);
      expect(search['options']['count'], 10);
      expect(search['options']['offline'], isTrue);
      await click(t, '关闭');
      await click(t, '预检任务');
      final step = api.callsTo('preview_job').single['options']['tasks'].single;
      expect(step['name'], '芥雏子学姐连续代打');
      expect(step['options']['原生自动战斗次数'], 10);
      expect(step['options']['吃苹果'], 'gold');
      expect(step['options'].containsKey('chapter'), isFalse);
      expect(api.callsTo('start_job'), isEmpty);
      expect(api.callsTo('refreshQuestIndex'), isEmpty);
    },
  );

  testWidgets(
    'An explicit refresh can replace a matched ID or resolve an ambiguous title',
    (t) async {
      final api = Live();
      await start(t, api, 360);
      expect(find.byTooltip(updateIndex), findsOneWidget);
      api.recognized = {
        'status': 'ambiguous',
        'screen': 'detail',
        'instance': 'mumu0',
        'message': '同名关卡',
      };
      await t.tap(find.byTooltip(updateIndex));
      await t.pumpAndSettle();
      expect(find.text('同名关卡'), findsOneWidget);
      expect(find.text('按此关卡自动配队'), findsNothing);
      expect(find.byTooltip(updateIndex), findsNothing);
      api.recognized = {...current, 'questId': 94100010};
      await click(t, '联网更新活动关卡并重试');
      expect(api.callsTo('refreshQuestIndex'), [{}, {}]);
      expect(api.callsTo('capture_quest'), hasLength(3));
      expect(find.byTooltip(updateIndex), findsOneWidget);
      expect(t.takeException(), isNull);
      await click(t, '按此关卡自动配队');
      await click(t, '搜索队伍');
      expect(api.callsTo('farm_search').single['questId'], 94100010);
    },
  );

  testWidgets(
    'Offline team search never offers a network update until enabled',
    (t) async {
      final api = Live();
      await start(t, api);
      await click(t, '编队工坊');
      await click(t, '组队助手');
      await click(t, '自动配队');
      expect(find.byTooltip(updateIndex), findsNothing);
      expect(find.text('联网更新活动关卡并重试'), findsNothing);
      await click(t, '仅用本地资料');
      expect(find.byTooltip(updateIndex), findsOneWidget);
      await click(t, '仅用本地资料');
      expect(find.byTooltip(updateIndex), findsNothing);
      expect(api.callsTo('refreshQuestIndex'), isEmpty);
    },
  );

  testWidgets(
    'A missing title is harmless on support and manual refresh does not pick another target',
    (t) async {
      final api = Live()
        ..recognized = {'status': 'unknown', 'screen': 'support'};
      await start(t, api, 360);
      expect(find.textContaining('可直接周回'), findsOneWidget);
      expect(find.text('按此关卡自动配队'), findsNothing);
      expect(find.text('联网更新活动关卡并重试'), findsNothing);
      expect(find.byTooltip(updateIndex), findsNothing);
      for (final screen in ['formation', 'battle', 'detail', 'confirm']) {
        api.recognized = {'status': 'unknown', 'screen': screen};
        await t.tap(find.byTooltip('重新识别当前关卡'));
        await t.pumpAndSettle();
        expect(find.byTooltip(updateIndex), findsNothing);
        expect(find.text('联网更新活动关卡并重试'), findsNothing);
      }
      expect(api.callsTo('refreshQuestIndex'), isEmpty);
      api.recognized = {
        'status': 'unknown',
        'screen': 'confirm',
        'refresh': true,
      };
      await t.tap(find.byTooltip('重新识别当前关卡'));
      await t.pumpAndSettle();
      api.recognized = {...current, 'instance': 'mumu1'};
      await click(t, '联网更新活动关卡并重试');
      expect(api.callsTo('refreshQuestIndex'), [{}]);
      expect(find.text('按此关卡自动配队'), findsNothing);
      api.recognized = current;
      await t.tap(find.byTooltip('重新识别当前关卡'));
      await t.pumpAndSettle();
      expect(find.text(current['name']), findsOneWidget);
      expect(t.takeException(), isNull);
    },
  );

  testWidgets(
    'Changing to manual mode invalidates outstanding detection and leaves typed ID alone',
    (t) async {
      final api = Live();
      await start(t, api);
      await click(t, '编队工坊');
      await click(t, '组队助手');
      await click(t, '自动配队');
      expect(find.text('活动关卡 90++'), findsOneWidget);
      api.wait = Completer<Json>();
      await t.tap(find.byTooltip('重新识别当前关卡'));
      await t.pump();
      expect(find.text('活动关卡 90++'), findsNothing);
      final manual = find.text('手动输入关卡');
      await t.ensureVisible(manual);
      await t.tap(manual);
      await t.pumpAndSettle();
      await t.enterText(find.byType(TextField).first, '93000003');
      api.wait!.complete(current);
      await t.pumpAndSettle();
      await click(t, '搜索队伍');
      final search = api.callsTo('farm_search').single;
      expect(search['questId'], 93000003);
      expect(search['phase'], 1);
      expect(t.takeException(), isNull);
    },
  );

  testWidgets(
    'Common teams uses the detected quest phase without requiring an event list',
    (t) async {
      final api = Live();
      await start(t, api);
      await click(t, '编队工坊');
      await click(t, '组队助手');
      await click(t, '常用队伍');
      expect(find.text('活动关卡 90++'), findsOneWidget);
      await click(t, '查询 Chaldea 分享');
      expect(api.callsTo('currentQuestTeams').single, {
        'questId': 94100009,
        'phase': 2,
        'sort': 'upvotes',
        'offset': 0,
      });
      expect(api.calls, isNot(contains('events')));
      expect(api.calls, isNot(contains('eventQuests')));
      await click(t, '活动 Free 本');
      expect(find.text('联网获取活动'), findsOneWidget);
      expect(find.text('活动关卡 90++'), findsNothing);
    },
  );

  testWidgets('Japanese regular repeat does not use a CN lookup', (t) async {
    final api = Live()..jp = true;
    await start(t, api);
    expect(api.callsTo('capture_quest'), isEmpty);
    expect(find.textContaining('活动本也能刷'), findsOneWidget);
    expect(find.text('宅邸残迹'), findsNothing);
  });
}
