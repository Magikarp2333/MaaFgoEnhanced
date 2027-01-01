import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/stage_picker.dart';
import 'package:maafgo_enhanced/tasks.dart';
import 'package:maafgo_enhanced/widgets.dart';

import 'console_test.dart' show Agent, click;

Json quest(
  int war,
  int id,
  String section,
  String title,
  String name, {
  String kind = 'free',
  String? spot,
  int ap = 20,
}) => {
  'questId': id,
  'warId': war,
  'kind': kind,
  'name': name,
  'section': section,
  'chapterTitle': title,
  'ap': ap,
  'phase': war == 401 ? 1 : 3,
  'spot': ?spot,
  if (war == 401) 'stormPods': 1,
};

class _Stages extends Agent implements WorkshopGateway {
  final data = [
    quest(101, 93000101, '主线 1', '第一章 · 奥尔良', '贞德诞生之地', spot: '栋雷米', ap: 7),
    quest(103, 93000301, '主线 1', '第三章 · 俄刻阿诺斯', '海盗之岛'),
    quest(203, 93020301, '主线 1.5', '1.5-3 · 下总国', '田园风景', spot: '农田'),
    quest(301, 93030101, '主线 2', '2.1 · 阿纳斯塔西娅', '风雪'),
    quest(308, 93031000, '主线 2', '2.6 · 阿瓦隆·勒·菲', '遗忘之沙滩', spot: '雾之海岸'),
    quest(310, 93031201, '主线 2', '2.6.5 · Traum', '阵地建造'),
    quest(401, 94137201, '白纸化地球', '阿拉伯半岛', '赏金猎人数光年', spot: '阿拉伯区域', ap: 40),
    quest(1002, 94061640, '日常', 'QP 本', '打开宝物库之门 极级', kind: 'daily'),
    quest(8399, 94146837, '冠位', '枪兵', '冠位钻研战〔枪兵〕 Ⅶ', kind: 'grand'),
  ];
  Json? picked;
  int loads = 0;

  @override
  Future<Json> workshop(Json device, String method, Json args) async {
    expect(method, 'farmStages');
    loads++;
    return {'stages': data};
  }
}

Future<_Stages> _open(WidgetTester t, double width, {bool daily = true}) async {
  t.view.devicePixelRatio = 1;
  t.view.physicalSize = Size(width, 760);
  addTearDown(t.view.reset);
  final api = _Stages();
  final w = Workspace(api, true, {'instance': 'mumu0', 'layer': 'cn'});
  await t.pumpWidget(
    MaterialApp(
      theme: consoleTheme(),
      home: Scaffold(
        body: Builder(
          builder: (ctx) => TextButton(
            onPressed: () async {
              api.picked = await chooseFarmStage(ctx, w, daily: daily);
            },
            child: const Text('选关'),
          ),
        ),
      ),
    ),
  );
  await click(t, '选关');
  return api;
}

void main() {
  testWidgets(
    'Desktop tree selects a chapter and searches globally without losing its place',
    (t) async {
      final api = await _open(t, 1080);
      expect(find.byType(VerticalDivider), findsOneWidget);
      await click(t, '主线 2');
      await click(t, '2.6 · 阿瓦隆·勒·菲');
      expect(find.text('遗忘之沙滩'), findsOneWidget);
      expect(find.text('阵地建造'), findsNothing);
      await t.enterText(find.byType(TextField), '阿拉伯区域 赏金');
      await t.pumpAndSettle();
      expect(find.text('赏金猎人数光年'), findsOneWidget);
      expect(find.text('遗忘之沙滩'), findsNothing);
      await t.tap(find.byTooltip('清除搜索'));
      await t.pumpAndSettle();
      await click(t, '遗忘之沙滩');
      expect(api.picked?['questId'], 93031000);
      expect(api.loads, 1);
      expect(t.takeException(), isNull);
    },
  );

  testWidgets('Narrow screens drill down and back through section and area', (
    t,
  ) async {
    final api = await _open(t, 345);
    expect(find.byType(VerticalDivider), findsNothing);
    expect(find.text('赏金猎人数光年'), findsNothing);
    await click(t, '白纸化地球');
    await click(t, '阿拉伯半岛');
    expect(find.text('40 AP'), findsOneWidget);
    expect(find.textContaining('每场 1 个风暴罐'), findsOneWidget);
    for (var i = 0; i < 2; i++) {
      await t.tap(find.byTooltip('返回上一级'));
      await t.pumpAndSettle();
    }
    await click(t, '白纸化地球');
    await click(t, '阿拉伯半岛');
    await click(t, '赏金猎人数光年');
    expect(api.picked?['questId'], 94137201);
    expect(api.picked?['stormPods'], 1);
    expect(t.takeException(), isNull);
  });

  testWidgets(
    'Chapter aliases, path, spot and ID resolve across categories in one click',
    (t) async {
      final api = await _open(t, 360);
      for (final e in {
        '主线 1 第一章': '贞德诞生之地',
        '1.5 第三章': '田园风景',
        '2.6': '遗忘之沙滩',
        '第二部不存在': null,
        '雾之海岸': '遗忘之沙滩',
        '93020301': '田园风景',
        '白纸化地球 → 阿拉伯半岛 → 赏金猎人数光年': '赏金猎人数光年',
      }.entries) {
        await t.enterText(find.byType(TextField), e.key);
        await t.pumpAndSettle();
        if (e.value == null) {
          expect(find.text('查看全部关卡'), findsOneWidget);
        } else {
          expect(find.byType(ListTile), findsOneWidget, reason: e.key);
          expect(find.text(e.value!), findsOneWidget);
        }
      }
      await click(t, '赏金猎人数光年');
      expect(api.picked?['questId'], 94137201);
      expect(t.takeException(), isNull);
    },
  );

  testWidgets(
    'Laplace pickers exclude daily and native-only Ordeal Call entries',
    (t) async {
      final api = await _open(t, 1050, daily: false);
      expect(find.text('白纸化地球'), findsNothing);
      expect(find.text('日常'), findsNothing);
      await t.enterText(find.byType(TextField), '94137201');
      await t.pumpAndSettle();
      expect(find.text('赏金猎人数光年'), findsNothing);
      await t.enterText(find.byType(TextField), '枪兵');
      await t.pumpAndSettle();
      await click(t, '冠位钻研战〔枪兵〕 Ⅶ');
      expect(api.picked?['questId'], 94146837);
      expect(t.takeException(), isNull);
    },
  );
}
