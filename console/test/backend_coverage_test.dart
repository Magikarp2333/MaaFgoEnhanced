import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/configure.dart';
import 'package:maafgo_enhanced/jobs.dart';
import 'package:maafgo_enhanced/schema_form.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';
import 'package:maafgo_enhanced/utilities.dart';

import 'console_test.dart' show Agent, click;

class _Service extends Agent implements ToolDirectory {
  @override
  Future<Map<String, Json>> toolSchemas() async => {
    'preview_job': {
      'inputSchema': {
        'properties': {
          'kind': {
            'enum': [
              'battle',
              'weekly',
              'farm_rotate',
              'mine',
              'inventory',
              'newJob',
              'later',
            ],
          },
          'options': {
            'properties': {
              for (final k in [
                'count',
                'limit',
                'maxAP',
                'phase',
                'pageLimit',
                'detailLimit',
                'cycles',
              ])
                k: {'type': 'integer', 'minimum': 1, 'maximum': 99},
              for (final k in [
                'offline',
                'oneClick',
                'bondOnly',
                'futureSwitch',
              ])
                k: {'type': 'boolean'},
              'unknown': {'type': 'string'},
              'maxStormPods': {
                'type': 'integer',
                'minimum': 0,
                'maximum': 999,
                'default': 0,
              },
              'items': {
                'type': 'array',
                'items': {'type': 'string'},
              },
              'jpEnemyHashes': {'type': 'object'},
              'tasks': {'type': 'array'},
              'confirmRisks': {'type': 'array'},
              'limits': {'type': 'object'},
            },
            'x-job-forms': {
              'battle': {
                'title': '周回',
                'project': 'required',
                'fields': ['count', 'limits', 'maxStormPods'],
              },
              'weekly': {
                'cn': true,
                'fields': ['count', 'offline', 'maxAP', 'jpEnemyHashes'],
              },
              'farm_rotate': {
                'cn': true,
                'fields': [
                  'count',
                  'phase',
                  'maxAP',
                  'offline',
                  'maxStormPods',
                ],
              },
              'inventory': {
                'fields': ['bondOnly', 'detailLimit', 'pageLimit'],
              },
              'mine': {
                'fields': ['limit', 'oneClick', 'items'],
              },
              'newJob': {
                'title': '动态任务',
                'fields': ['cycles', 'futureSwitch'],
                'required': ['cycles'],
              },
            },
          },
        },
      },
    },
    'futureTool': {
      'inputSchema': {
        'properties': {
          'instance': {'type': 'string'},
          'flag': {'type': 'boolean'},
        },
        'required': ['instance', 'flag'],
      },
    },
  };
}

void main() {
  late Workspace w;
  late JobDirectory jobs;
  setUp(() async {
    w = Workspace(_Service(), true, {'instance': 'mumu0', 'layer': 'cn'});
    await w.load();
    jobs = JobDirectory(w);
  });
  test('Discover new jobs and options, including unscoped options and unknown tools', () {
    expect(jobs.kinds, containsAll(['later', 'newJob']));
    final fresh = jobs.schema('newJob');
    expect(
      fresh['properties'].keys,
      unorderedEquals(['cycles', 'futureSwitch', 'unknown']),
    );
    expect(initialValues(fresh), {'cycles': 1});
    expect(initialValues(jobs.schema('later')), isEmpty);
    expect(() => checkInput(fresh, {'cycles': 100}), throwsFormatException);
    final tool = formForTool(w.directory['futureTool']!);
    expect(initialValues(tool), {'flag': false});
    expect(
      w.directory['futureTool']!['inputSchema']['properties'],
      contains('instance'),
    );
    w.device['layer'] = 'jp';
    expect(jobs.kinds, isNot(contains('weekly')));
    expect(
      jobs.schema('battle')['properties'],
      isNot(contains('maxStormPods')),
    );
  });
  test('Automatic phase, scan modes, mining and weekly branches do not leak hidden fields', () {
    expect(initialValues(jobs.schema('farm_rotate')), {
      'count': 1,
      'maxAP': 40,
      'maxStormPods': 0,
      'offline': false,
    });
    expect(
      jobs.schema('weekly')['properties'],
      isNot(contains('maxStormPods')),
    );
    expect(
      jobs.schema('inventory', scanMode: 'stage')['properties'],
      isNot(contains('pageLimit')),
    );
    expect(
      jobs.schema(
        'inventory',
        scanMode: 'stage',
        values: {'boxStage': 'full'},
      )['properties'],
      contains('detailLimit'),
    );
    expect(
      jobs.schema(
        'inventory',
        scanMode: 'stage',
        values: {'boxStage': 'skills'},
      )['properties'],
      contains('pageLimit'),
    );
    expect(
      jobs.schema(
        'inventory',
        scanMode: 'library',
        values: {'scope': 'servants'},
      )['properties'],
      isNot(contains('bondOnly')),
    );
    expect(
      jobs.schema('mine', oneClick: true)['properties'],
      isNot(contains('items')),
    );
    expect(
      jobs.schema('weekly')['properties'],
      isNot(contains('jpEnemyHashes')),
    );
    expect(
      jobs.schema(
        'weekly',
        values: {'weeklyStrategy': 'laplace'},
      )['properties'],
      contains('jpEnemyHashes'),
    );
  });
  test(
    'One-run limits and quick options are bound to file version and alias',
    () async {
      w.draft.project = '甲.json';
      w.forms[w.formKey('battle', quick: true)] = {'stopOnBondMax': false};
      w.setLimits(w.selected!, {'seals': 1});
      expect(w.quickRequest()['options']['limits']['seals'], 1);
      expect(w.quickRequest()['options']['stopOnBondMax'], false);
      w.projects.first['hash'] = 'other';
      expect(w.quickRequest()['options']['limits']['seals'], 0);
      expect(w.quickRequest()['options']['stopOnBondMax'], true);
      await expectLater(
        w.submit({
          'canStart': true,
          'planId': '',
          'blockers': [],
          'instance': 'mumu0',
        }, false),
        throwsFormatException,
      );
      await expectLater(
        w.submit({
          'canStart': true,
          'planId': 'plan',
          'blockers': [],
          'instance': 'mumu1',
        }, true),
        throwsFormatException,
      );
    },
  );
  test('Grand pod limits apply only to the confirmed batch', () async {
    w.draft.project = '甲.json';
    for (final kind in ['battle', 'farm_rotate']) {
      final fields = jobs.schema(kind, quick: true);
      expect(initialValues(fields)['maxStormPods'], 0);
      for (final value in [-1, 1.2, 1000]) {
        expect(
          () => checkInput(fields, {
            ...initialValues(fields),
            'maxStormPods': value,
          }),
          throwsFormatException,
        );
      }
      final quick = w.formKey(kind, quick: true),
          full = w.formKey(kind, project: w.selected);
      w.forms[quick] = {'maxStormPods': 2};
      w.forms[full] = {'count': 2, 'maxStormPods': 2};
      if (kind == 'battle') {
        expect(w.quickRequest()['options']['maxStormPods'], 2);
      }
      await w.submit({
        'kind': kind,
        if (kind == 'battle') ...w.selected!,
        'policy': {'maxStormPods': 2, 'stormPodsRequired': 2},
        'canStart': true,
        'planId': 'mock',
        'instance': 'mumu0',
        'blockers': [],
      }, kind == 'farm_rotate');
      expect(w.forms[quick], isEmpty);
      expect(w.forms[full], {'count': 2});
    }
  });
  testWidgets(
    'Grand battle preview shows the effective limit, stop and starting screen',
    (t) async {
      await t.pumpWidget(const MaterialApp(home: Scaffold()));
      final ctx = t.element(find.byType(Scaffold));
      final request = <String, dynamic>{
        'kind': 'battle',
        'options': {'stopOnBondMax': false, 'automatic': true},
      };
      final decision = confirmPreview(ctx, w, {
        'kind': 'battle',
        'policy': {'maxStormPods': 0, 'stormPodsRequired': 2},
        'blockers': ['上限不足'],
      }, request);
      await t.pumpAndSettle();
      expect(find.textContaining('本批强制消耗 2 个风暴罐，上限 0 个'), findsOneWidget);
      expect(find.text('检测到满绊时停止'), findsOneWidget);
      expect(find.textContaining('目标冠位关卡的助战选择页'), findsOneWidget);
      expect(find.text('确认启动'), findsNothing);
      expect(request['options']['stopOnBondMax'], false);
      await click(t, '返回修改');
      expect(await decision, isNull);
    },
  );
  test('Distinguish skill branches and validate nested typed arrays', () {
    Json skill(bool choose) => {
      'type': 'object',
      'additionalProperties': false,
      'properties': {
        'kind': {
          'type': 'string',
          'enum': ['skill'],
        },
        if (choose) 'choice': {'type': 'integer', 'minimum': 1, 'maximum': 3},
      },
      'required': ['kind', if (choose) 'choice'],
    };
    final variants = [skill(false), skill(true)];
    final doc = <String, dynamic>{
      'type': 'array',
      'items': {'anyOf': variants},
      'minItems': 1,
    };
    expect(variantIndex(variants, initialValues(variants.last)), 1);
    checkInput(doc, [
      {'kind': 'skill', 'choice': 2},
    ]);
    expect(
      () => checkInput(doc, [
        {'kind': 'skill', 'choice': 4},
      ]),
      throwsFormatException,
    );
    expect(() => checkInput(doc, []), throwsFormatException);
  });
  testWidgets('Generate and serialize a task without a Dart screen', (t) async {
    Json? request;
    await t.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: Builder(
            builder: (ctx) => TextButton(
              onPressed: () async {
                request = await configureJob(ctx, w, 'newJob');
              },
              child: const Text('打开'),
            ),
          ),
        ),
      ),
    );
    await click(t, '打开');
    expect(find.text('动态任务'), findsOneWidget);
    await t.enterText(find.byType(TextFormField).first, '6');
    await click(t, 'futureSwitch');
    await click(t, '预检任务');
    expect(request, {
      'kind': 'newJob',
      'options': {'cycles': 6, 'futureSwitch': false},
    });
  });
  testWidgets('Numeric union retains its selected type while empty', (t) async {
    final values = <String, dynamic>{'target': 2};
    await t.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: StatefulBuilder(
            builder: (_, update) => SchemaFields(
              {
                'properties': {
                  'target': {
                    'anyOf': [
                      {'type': 'string'},
                      {'type': 'integer'},
                    ],
                  },
                },
                'required': ['target'],
              },
              values,
              () => update(() {}),
            ),
          ),
        ),
      ),
    );
    await t.enterText(find.byType(TextFormField), '');
    await t.pumpAndSettle();
    await t.enterText(find.byType(TextFormField), '7');
    await t.pumpAndSettle();
    expect(values['target'], 7);
  });
}
