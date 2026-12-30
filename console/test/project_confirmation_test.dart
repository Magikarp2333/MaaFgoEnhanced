import 'package:flutter_test/flutter_test.dart';
import 'package:maafgo_enhanced/configure.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';
import 'package:material_ui/material_ui.dart';

import 'console_test.dart' show Agent, click, start;

class _ProjectService extends Agent {
  bool stale = false;
  List<Json> get previews =>
      log.where((e) => e.$1 == 'preview_job').map((e) => e.$2).toList();
  List<Json> get submissions => log
      .where((e) => e.$1 == 'start_job' || e.$1 == 'enqueue_job')
      .map((e) => e.$2)
      .toList();

  @override
  Future<Json> call(String name, Json args) async {
    if (name == 'inspect_mxu_task') {
      return {
        'instance': args['instance'],
        'mode': 'native',
        'page': 1,
        'total': 1,
        'items': [
          {'name': '示例任务', 'options': [], 'available': true},
        ],
      };
    }
    if (name != 'preview_job') return super.call(name, args);
    log.add((name, args));
    final confirmed = args['options']['confirmRisks'] != null;
    const risks = [
      {'code': 'summon', 'label': '核对抽取范围'},
      {'code': 'enhance', 'label': '核对强化材料'},
    ];
    return {
      'instance': args['instance'],
      'kind': 'project',
      'blockers': [if (!confirmed) '请核对 requiredConfirmations'],
      'canStart': confirmed,
      if (confirmed) 'planId': 'verified',
      'risks': risks,
      'riskLabels': [for (final risk in risks) risk['label']],
      'validation': {
        'steps': [
          {
            'name': '示例任务',
            'options': <String, dynamic>{},
            'risks': risks,
            'sourceHashes': {'方案': confirmed && stale ? 'new' : 'old'},
          },
        ],
        'requiredConfirmations': ['summon', 'enhance'],
      },
    };
  }
}

void main() {
  testWidgets('Only CN native battles advertise automatic game settings', (
    t,
  ) async {
    await t.pumpWidget(const MaterialApp(home: Scaffold()));
    final ctx = t.element(find.byType(Scaffold));
    final w = Workspace(Agent(), false, {'instance': 'mumu0', 'layer': 'cn'});
    const ap = {'code': 'ap', 'label': '战斗'};
    const bbc = {'code': 'bbc', 'label': '外置 BBC'};
    for (final (layer, mixed) in [('cn', false), ('cn', true), ('jp', true)]) {
      final decision = confirmPreview(ctx, w, {
        'kind': 'project',
        'layer': layer,
        'risks': [ap, bbc],
        'validation': {
          'steps': [
            {
              'name': '外置战斗',
              'risks': [ap, bbc],
            },
            if (mixed)
              {
                'name': '原生战斗',
                'risks': [ap],
              },
          ],
        },
      }, {});
      await t.pumpAndSettle();
      expect(find.textContaining('战斗中语音字幕显示'), findsOneWidget);
      expect(
        find.textContaining('技能使用确认'),
        mixed && layer == 'cn' ? findsOneWidget : findsNothing,
      );
      await click(t, '返回修改');
      expect(await decision, isNull);
    }
  });

  for (final stale in [false, true]) {
    testWidgets(
      'project requires each risk and a separate start, changed step = $stale',
      (t) async {
        final api = _ProjectService()..stale = stale;
        await start(t, api);
        await click(t, '任务编排');
        await click(t, '示例任务');
        await click(t, '加入组合');
        await click(t, '预检组合');
        expect(api.previews.single['options'], {
          'tasks': [
            {'name': '示例任务', 'options': {}},
          ],
        });
        expect(find.text('确认启动'), findsNothing);
        expect(find.text('确认排队'), findsNothing);
        await click(t, '核对抽取范围');
        final verify = find.widgetWithText(FilledButton, '确认风险并重新预检');
        expect(t.widget<FilledButton>(verify).onPressed, isNull);
        await click(t, '核对强化材料');
        await click(t, '确认风险并重新预检');
        expect(api.previews.length, 2);
        expect(api.previews.last['options']['confirmRisks'], [
          'summon',
          'enhance',
        ]);
        expect(api.submissions, isEmpty);
        if (stale) {
          expect(find.text('确认启动'), findsNothing);
          expect(find.text('确认排队'), findsNothing);
        } else {
          await click(t, '确认启动');
          expect(api.submissions.single['instance'], 'mumu0');
          expect(api.submissions.single['planId'], 'verified');
        }
        expect(t.takeException(), isNull);
      },
    );
  }
}
