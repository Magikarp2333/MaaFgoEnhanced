import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';
import 'package:maafgo_enhanced/workshop/model.dart';
import 'package:maafgo_enhanced/workshop/sequence.dart';

import 'console_test.dart' show Agent, start, click;

Json example() => {
  'team': {
    'name': '演练',
    'onFieldSvts': [
      {
        'svtId': 100100,
        'supportType': 'none',
        'ceId': 9,
        'ceLv': 19,
        'other': 42,
      },
      null,
      null,
    ],
    'backupSvts': [
      {'svtId': 100100, 'supportType': 'friend'},
      null,
      null,
    ],
    'mysticCode': {'mysticCodeId': 210, 'level': 10},
  },
  'actions': [automaticAttack()],
  'delegate': {
    'opaque': [5],
  },
  'custom': {'enabled': true},
};

class Documents extends Agent {
  bool valid = true;
  @override
  Future<Json> call(String name, Json args) async {
    if (!const [
      'read_project',
      'validate',
      'save_draft',
      'create_project',
      'update_project',
    ].contains(name)) {
      return super.call(name, args);
    }
    log.add((name, args));
    return switch (name) {
      'read_project' => {
        'name': args['name'],
        'hash': 'initial',
        'data': example(),
      },
      'validate' => {
        'valid': valid,
        'issues': [
          if (!valid) {'message': '无效', 'path': 'team', 'severity': 'error'},
        ],
        'summary': <String, dynamic>{},
      },
      'save_draft' => {'id': args['id'], 'revision': args['revision'] + 1},
      _ => {'name': args['name'], 'hash': 'saved', 'data': args['data']},
    };
  }
}

void main() {
  late Documents service;
  late WorkshopModel model;
  setUp(() {
    service = Documents();
    model = WorkshopModel(Workspace(service, true, {'instance': 'mumu0'}));
  });

  test('Editing preserves unknown and legacy fields through undo, draft, and update', () async {
    await model.loadCatalog();
    await model.open('甲.json');
    final original = jsonEncode(model.document);
    model.edit((d) => exchange(d, 0, 1));
    expect(model.atRisk, isTrue);
    model.undo();
    expect(jsonEncode(model.document), original);
    model.undo(redo: true);
    await model.saveDraft();
    expect(model.atRisk, isFalse);
    expect(model.dirty, isTrue);
    expect(service.log.last.$2['revision'], 0);
    expect(service.log.last.$2['sourceHash'], 'initial');
    await model.validate();
    await model.save('甲.json', overwrite: true);
    final sent = service.log
        .singleWhere((item) => item.$1 == 'update_project')
        .$2;
    expect(sent['hash'], 'initial');
    expect(sent['instance'], 'mumu0');
    expect(sent['data']['custom'], {'enabled': true});
    expect(sent['data']['team']['onFieldSvts'][1]['ceLv'], 19);
    expect(model.dirty, false);
    expect(model.hash, 'saved');
  });
  test(
    'Only validated documents may be saved; invalid edits are atomic',
    () async {
      await model.loadCatalog();
      final before = copyJson(model.document);
      expect(() => model.edit((d) => d['team'] = false), throwsFormatException);
      expect(model.document, before);
      service.valid = false;
      await model.validate();
      await expectLater(model.save('不保存'), throwsFormatException);
      expect(service.log.where((item) => item.$1 == 'create_project'), isEmpty);
    },
  );
  test('Cost omits supports and grand secondary slots', () async {
    final c = await model.loadCatalog();
    c.byCe[9] = {'id': 9, 'cost': 12};
    final d = example();
    members(d).first!['equip2'] = {'id': 9};
    expect(c.cost(d), (value: 28, complete: true));
    setEquip(members(d).first!, 1, null);
    expect(c.cost(d).value, 16);
    expect(members(d).first!.containsKey('ceId'), false);
  });
  test(
    'Order change follows matching pairs and retirement promotes reserves',
    () {
      final doc = copyJson(example());
      setMember(doc, 4, {'svtId': 200100});
      insertStep(doc, 0, {'type': 'skill', 'skill': 2}, replacement: [0, 0]);
      expect(actorsAt(doc, 1).first!.slot, 3);
      insertStep(doc, 1, {'type': 'skill', 'skill': 2}, replacement: [0, 1]);
      expect(actorsAt(doc, 2).first!.slot, 4);
      moveStep(doc, 0, 1);
      expect(actorsAt(doc, 2).first!.slot, 3);
      deleteStep(doc, 1);
      expect(doc['delegate']['replaceMemberIndexes'], [
        [0, 1],
      ]);
      expect(doc['delegate']['opaque'], [5]);
      deleteStep(doc, 0);
      insertStep(doc, 0, {
        'type': 'retire',
        'svt': 0,
        'actor': actorsAt(doc, 0).first!.binding,
      });
      expect(actorsAt(doc, 1).first!.slot, 3);
      expect(actorsAt(doc, 1)[3]!.slot, 4);
    },
  );
  test('Hand uses distinct deck indexes, preserves auto holes and rejects a duplicate NP', () async {
    final c = await model.loadCatalog(), doc = example();
    final actors = actorsAt(doc, 0);
    final attack = doc['actions'].first as Json;
    final a = cardFor(c, actors, 0, 1, []);
    expect(cardFor(c, actors, 0, 1, [a])['card'], 1);
    final np = cardFor(c, actors, 0, 0, [a]);
    expect(() => cardFor(c, actors, 0, 0, [np]), throwsFormatException);
    setCard(attack, 2, np);
    expect(attack['attacks'][1], {'isAuto': true});
    setCard(attack, 2, null);
    expect(attack['attacks'], isEmpty);
  });
  testWidgets('Library edit, validate and use a plan in the same window', (
    t,
  ) async {
    await start(t, service);
    await click(t, '方案库');
    await t.tap(find.byTooltip('在工坊编辑'));
    await t.pumpAndSettle();
    expect(find.text('演练'), findsWidgets);
    await click(t, '检查方案');
    await click(t, '用于周回');
    expect(find.text('编辑当前方案'), findsOneWidget);
    expect(
      service.log.where((e) => e.$1 == 'preview_job' || e.$1 == 'start_job'),
      isEmpty,
    );
  });
  test(
    'Additional turns share changes only with later steps of the same wave',
    () {
      final d = copyJson(example());
      d['actions'][0]['maaExtraTurns'] = [
        {
          'actions': [
            {'type': 'skill', 'skill': 2},
            automaticAttack(),
          ],
          'delegate': {
            'replaceMemberIndexes': [
              [0, 0],
            ],
          },
        },
        {
          'actions': [automaticAttack()],
        },
      ];
      checkShape(d);
      expect(branchActors(d, 0, 1, 0).first!.slot, 3);
      expect(actorsAt(d, 1).first!.slot, 0);
      d['delegate']['maaTactics'] = {
        'waves': <int>[1, 2],
        'turns': <Json>[
          {},
          {'mode': 'normal'},
          {},
        ],
      };
      resizeTactics(d, 3, remove: 1);
      expect(d['delegate']['maaTactics']['waves'], [1, 1]);
      expect(d['delegate']['maaTactics']['turns'], [{}, {}]);
      resizeTactics(d, 2);
      expect(d['delegate']['maaTactics']['waves'], [1, 2]);
    },
  );

  test(
    'Unused support placeholder is visually empty, raw record survives a swap',
    () {
      final d = copyJson(example());
      final stub = {'svtId': 0, 'supportType': 'friend'};
      d['team']['onFieldSvts'][1] = stub;
      expect(members(d)[1], isNull);
      exchange(d, 1, 2);
      expect(d['team']['onFieldSvts'][2], stub);
      d['team']['onFieldSvts'][2]['equip1'] = {'id': 19};
      expect(isSupport(members(d)[2]), true);
    },
  );

  testWidgets('Edit a branch and switch between independent instance drafts', (
    t,
  ) async {
    await start(t, service);
    await click(t, '编队工坊');
    await click(t, '回合逻辑');
    await click(t, '添加第 1 回合');
    await click(t, '额外回合');
    await click(t, '自动补牌');
    await click(t, '红卡');
    await click(t, 'MuMu-1');
    expect(find.text('未保存'), findsNothing);
    await click(t, 'MuMu-0');
    expect(find.text('未保存'), findsOneWidget);
    await click(t, '保存');
    final check = service.log.lastWhere((row) => row.$1 == 'validate').$2;
    final action = check['data']['actions'][0];
    expect(action['attacks'], isEmpty);
    expect(
      action['maaExtraTurns'][0]['actions'][0]['attacks'][0]['cardType'],
      2,
    );
    await click(t, '取消');
  });

  for (final width in [360.0, 800.0, 1230.0]) {
    testWidgets('Edit a servant, skill, NP and save at $width', (t) async {
      await start(t, service, width);
      await t.tap(
        find.byTooltip('编队工坊').evaluate().isNotEmpty
            ? find.byTooltip('编队工坊')
            : find.text('编队工坊').first,
      );
      await t.pumpAndSettle();
      await click(t, '添加从者');
      await click(t, '测试剑士');
      expect(find.text('未保存'), findsOneWidget);
      await click(t, '回合逻辑');
      await click(t, '添加第 1 回合');
      await click(t, '添加动作');
      await click(t, '添加');
      await click(t, '自动补牌');
      await click(t, '宝具');
      await click(t, '保存');
      await t.enterText(find.byType(TextField).last, '新方案');
      await t.pumpAndSettle();
      await click(t, '另存为');
      expect(
        service.log.map((e) => e.$1),
        contains('create_project'),
        reason: t
            .widgetList<Text>(find.byType(Text))
            .map((e) => e.data)
            .join(' | '),
      );
      final sent = service.log
          .singleWhere((item) => item.$1 == 'create_project')
          .$2;
      expect(sent['data']['actions'][0]['type'], 'skill');
      expect(sent['data']['actions'][1]['attacks'][0]['isTD'], true);
      expect(t.takeException(), isNull);
    });
  }
}
