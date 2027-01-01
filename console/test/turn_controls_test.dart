import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';
import 'package:maafgo_enhanced/widgets.dart';
import 'package:maafgo_enhanced/workshop/model.dart';
import 'package:maafgo_enhanced/workshop/sequence.dart';
import 'package:maafgo_enhanced/workshop/turns.dart';

import 'console_test.dart' show Agent;

Future<WorkshopModel> board(WidgetTester t, double width) async {
  t.view.devicePixelRatio = 1;
  t.view.physicalSize = Size(width, 790);
  addTearDown(t.view.reset);
  final m = WorkshopModel(Workspace(Agent(), true, {'instance': 'mumu0'}));
  final Json member = {'svtId': 100100};
  m.catalog = Catalog({
    'defaults': <String, dynamic>{},
    'servants': [
      for (int i = 0; i < 4; i++)
        <String, dynamic>{
          'id': 100100 + i,
          'name': '从者测试 ${i + 1}',
          'np': '宝具测试 ${i + 1}',
          'npColor': 2,
          'cards': [1, 2, 3, 3, 2],
          'skills': [
            <String, dynamic>{'name': '充能', 'target': 'none'},
            <String, dynamic>{'name': '回复', 'target': 'ally'},
            <String, dynamic>{
              'name': '弱化',
              'target': 'none',
              'targets': ['enemy'],
            },
          ],
        },
    ],
    'mysticCodes': [
      <String, dynamic>{'id': 210, 'name': '战斗服'},
    ],
  });
  m.reset({
    'team': {
      'onFieldSvts': [
        member,
        {'svtId': 100101},
        {...member, 'supportType': 'friend'},
      ],
      'backupSvts': [
        {'svtId': 100102},
        {'svtId': 100103},
        null,
      ],
      'mysticCode': {'mysticCodeId': 210, 'level': 10},
    },
    'actions': [automaticAttack()],
  });
  await t.pumpWidget(
    MaterialApp(
      theme: consoleTheme(),
      home: Scaffold(
        body: SingleChildScrollView(
          child: StatefulBuilder(
            builder: (_, redraw) =>
                TurnBoard(m, (change) => redraw(() => m.edit(change))),
          ),
        ),
      ),
    ),
  );
  await t.pumpAndSettle();
  return m;
}

Future<void> tap(WidgetTester t, String key) async {
  final button = find.byKey(ValueKey(key)).last;
  await t.ensureVisible(button);
  await t.pumpAndSettle();
  await t.tap(button);
  await t.pumpAndSettle();
}

void main() {
  testWidgets('Enemy positions and changed attackers stay explicit', (t) async {
    final m = await board(t, 880);
    await tap(t, 'turn-np-0');
    await tap(t, 'turn-skill-0-2');
    await tap(t, 'enemy-5');
    await t.tap(find.text('添加'));
    await t.pumpAndSettle();
    expect(m.document['actions'].first['options']['enemyTarget'], 5);
    await tap(t, 'enemy-0');
    expect(m.document['actions'].last['options']['enemyTarget'], 0);
    await tap(t, 'turn-skill--1-2');
    await tap(t, 'swap-out-0');
    await tap(t, 'swap-in-3');
    await t.tap(find.text('确认换人'));
    await t.pumpAndSettle();
    expect(find.text('请重选'), findsOneWidget);
    await tap(t, 'turn-slot-0');
    await tap(t, 'turn-pick-0-0');
    expect(m.document['actions'].last['attacks'][0]['actor']['initialSlot'], 3);
    expect(find.text('请重选'), findsNothing);
  });
  for (final width in [320.0, 760.0, 1160.0]) {
    testWidgets(
      'Turn controls keep original member bindings after a swap at $width',
      (t) async {
        final m = await board(t, width);
        List actions() => m.document['actions'];
        await tap(t, 'turn-skill-0-0');
        expect(actions().first['actor'], {'initialSlot': 0, 'svtId': 100100});
        await tap(t, 'turn-skill-2-1');
        await t.tap(find.byType(CloseButton));
        await t.pumpAndSettle();
        expect(actions().length, 2);
        await tap(t, 'turn-skill-2-1');
        await tap(t, 'ally-1');
        expect(actions()[1]['actor']['initialSlot'], 2);
        expect(actions()[1]['options']['playerTarget'], 1);
        await tap(t, 'turn-skill--1-2');
        await tap(t, 'swap-out-0');
        await tap(t, 'swap-in-4');
        await t.tap(find.text('确认换人'));
        await t.pumpAndSettle();
        expect(m.document['delegate']['replaceMemberIndexes'], [
          [0, 1],
        ]);
        await tap(t, 'turn-skill-0-0');
        await tap(t, 'turn-np-0');
        expect(actions()[3]['actor'], {'initialSlot': 4, 'svtId': 100103});
        expect(actions().last['attacks'][0]['actor'], {
          'initialSlot': 4,
          'svtId': 100103,
        });
        expect(t.takeException(), isNull);
      },
    );
  }

  testWidgets(
    'Card slots, repeated skills and automatic fill preserve existing choices',
    (t) async {
      final m = await board(t, 900);
      List cards() => m.document['actions'].last['attacks'];
      await tap(t, 'turn-skill-1-0');
      await tap(t, 'turn-skill-1-0');
      await t.tap(find.text('取消'));
      await t.pumpAndSettle();
      expect(m.document['actions'].length, 2);
      await tap(t, 'turn-slot-1');
      await tap(t, 'turn-pick-1-1');
      expect(cards().first, {'isAuto': true});
      expect(cards()[1]['cardType'], 1);
      await tap(t, 'turn-np-2');
      expect(cards().first['actor']['initialSlot'], 2);
      await tap(t, 'turn-slot-2');
      expect(
        t.widget<Tile>(find.byKey(const ValueKey('turn-pick-1-1'))).tap,
        isNull,
      );
      expect(
        t.widget<Tile>(find.byKey(const ValueKey('turn-pick-2-0'))).tap,
        isNull,
      );
      await tap(t, 'turn-pick--1-3');
      expect(cards().last, {'isTD': false, 'anyServant': true, 'cardType': 3});
      await tap(t, 'turn-np-0');
      expect(cards().last['anyServant'], true);
      expect(t.takeException(), isNull);
    },
  );
}
