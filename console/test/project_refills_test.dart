import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/configure.dart';

import 'console_test.dart' show click, start;
import 'task_hub_test.dart' show MenuAgent;

const group = '本次苹果使用上限';
const kinds = ['gold', 'silver', 'copper', 'blue'];

void main() {
  testWidgets('Older catalogues do not offer an unsupported refill mode', (
    t,
  ) async {
    await start(t, MenuAgent());
    expect(find.text('按使用上限补体'), findsNothing);
    expect(find.text('金苹果'), findsOneWidget);
  });

  testWidgets(
    'Limited refill previews carry only active fields and switching clears permission',
    (t) async {
      final agent = MenuAgent();
      agent.fields['吃苹果']!['cases'].add({
        'name': 'limited',
        'label': '按使用上限补体',
        'option': [group, for (var i = 1; i <= 4; i++) '苹果优先级$i'],
      });
      agent.fields[group] = {
        'type': 'input',
        'default': {for (final kind in kinds) 'limit_$kind': '0'},
        'cases': [
          for (final kind in kinds)
            {
              'name': 'limit_$kind',
              'label': '额度$kind',
              'pipeline_type': 'int',
              'verify': r'^(0|[1-9][0-9]{0,3})$',
              'pattern_msg': '每项最多 9999 个',
            },
        ],
      };
      for (var i = 1; i <= 4; i++) {
        agent.fields['苹果优先级$i'] = {
          'default': kinds[i - 1],
          'cases': [
            for (final k in kinds) {'name': k},
          ],
        };
      }
      await start(t, agent, 360);
      await click(t, '按使用上限补体');
      expect(find.text(group), findsOneWidget);
      final gold = find.byWidgetPredicate(
        (w) => w is TextField && w.decoration?.labelText == '额度gold',
      );
      await t.ensureVisible(gold);
      await t.enterText(gold, '10000');
      await click(t, '预检任务');
      expect(agent.log.any((e) => e.$1 == 'preview_job'), isFalse);
      await t.enterText(gold, '4');
      await click(t, '预检任务');
      final step = agent.log.last.$2['options']['tasks'].single;
      expect(step['options']['吃苹果'], 'limited');
      expect(step['options'][group]['limit_gold'], '4');
      expect(step['options'][group]['limit_silver'], '0');
      expect(step['options'], isNot(contains('消耗完后吃其他苹果')));
      expect(step['options'], isNot(contains('铜苹果一次拉满')));
      await click(t, '返回修改');
      await click(t, '不用苹果');
      await click(t, '预检任务');
      expect(
        agent.log.last.$2['options']['tasks'].single['options'],
        isNot(contains(group)),
      );
      expect(agent.log.any((e) => e.$1 == 'start_job'), isFalse);
    },
  );

  test('Summary uses effective limits in priority order, ignoring disabled and duplicate entries', () {
    expect(
      repeatSummary({
        'name': '芥雏子学姐连续代打',
        'options': <String, dynamic>{
          '原生自动战斗次数': 17,
          '吃苹果': 'limited',
          '苹果优先级1': 'silver',
          '苹果优先级2': 'silver',
          '苹果优先级3': 'copper',
          '苹果优先级4': 'gold',
          group: {
            'limit_silver': 2,
            'limit_gold': 1,
            'limit_blue': 5,
            'limit_copper': 0,
          },
        },
      }),
      '当前关卡  ·  最多 17 场  ·  银苹果最多 2 个 → 金苹果最多 1 个',
    );
  });
}
