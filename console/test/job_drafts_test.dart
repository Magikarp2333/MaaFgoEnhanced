import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/jobs.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';

import 'console_test.dart' show Agent, click;

Workspace _workspace() {
  final w = Workspace(Agent(), true, {'instance': 'mumu0', 'layer': 'cn'});
  w.projects = [
    {'name': '甲.json', 'hash': 'a'},
    {'name': '乙.json', 'hash': 'b'},
  ];
  w.draft.project = '甲.json';
  final forms = {
    'battle': {
      'project': 'required',
      'fields': ['supportRefreshInterval', 'maxStormPods', 'secretToken'],
    },
    'mine': {
      'fields': ['limit', 'oneClick', 'items'],
    },
    'tower': {
      'project': 'optional',
      'fields': ['limit'],
    },
    'weekly': {
      'fields': ['count', 'maxAP'],
    },
  };
  w.directory = {
    'preview_job': {
      'inputSchema': {
        'properties': {
          'kind': {'enum': forms.keys.toList()},
          'options': {
            'x-job-forms': forms,
            'properties': {
              for (final key in [
                'supportRefreshInterval',
                'limit',
                'count',
                'maxAP',
              ])
                key: {'type': 'integer', 'minimum': 1},
              'maxStormPods': {'type': 'integer', 'default': 0},
              'secretToken': {'type': 'string', 'writeOnly': true},
              'oneClick': {'type': 'boolean'},
              'items': {
                'type': 'array',
                'items': {'type': 'string'},
              },
            },
          },
        },
      },
    },
  };
  return w;
}

void main() {
  late Workspace w;
  late BuildContext context;
  Json? result;
  setUp(() {
    w = _workspace();
    result = null;
  });

  Future<void> open(WidgetTester t, String kind, {bool quick = false}) async {
    await t.pumpWidget(const MaterialApp(home: Scaffold()));
    context = t.element(find.byType(Scaffold));
    configureJob(context, w, kind, quick: quick).then((r) => result = r);
    await t.pumpAndSettle();
  }

  Future<void> close(WidgetTester t) async {
    await t.tap(find.byType(CloseButton));
    await t.pumpAndSettle();
  }

  String value(WidgetTester t, int n) =>
      t.widget<TextField>(find.byType(TextField).at(n)).controller!.text;

  testWidgets(
    'Closing more options keeps edits separate from applied values and permissions',
    (t) async {
      final key = w.formKey('battle', quick: true);
      w.forms[key] = {'supportRefreshInterval': 3};
      await open(t, 'battle', quick: true);
      await t.enterText(find.byType(TextField).first, '7');
      await t.enterText(find.byType(TextField).at(1), '4');
      await click(t, 'secretToken');
      await t.enterText(find.byType(TextField).last, 'private-input');
      await close(t);
      expect(result, isNull);
      expect(hasQuickDraft(w, 'battle'), isTrue);
      expect(w.transientForms.toString(), isNot(contains('private-input')));
      expect(w.quickRequest()['options']['supportRefreshInterval'], 3);
      expect(w.quickRequest()['options'], isNot(contains('maxStormPods')));
      await open(t, 'battle', quick: true);
      expect(find.textContaining('已恢复暂存'), findsOneWidget);
      expect(value(t, 0), '7');
      expect(value(t, 1), '4');
      expect(w.quickRequest()['options'], isNot(contains('maxStormPods')));
      await click(t, '放弃暂存');
      expect(value(t, 0), '3');
      expect(value(t, 1), '0');
      expect(hasQuickDraft(w, 'battle'), isFalse);
      expect(w.transientForms, isEmpty);
      await t.enterText(find.byType(TextField).first, '5');
      await close(t);
      await open(t, 'battle', quick: true);
      await click(t, '应用参数');
      expect(result, {'supportRefreshInterval': 5});
      expect(w.quickRequest()['options']['supportRefreshInterval'], 5);
      expect(w.transientForms, isEmpty);
    },
  );

  testWidgets(
    'Unfinished numbers and item lists survive dismissal; cancel discards',
    (t) async {
      await open(t, 'mine');
      await t.enterText(find.byType(TextField).first, '');
      await click(t, '素材图标名');
      await t.enterText(find.byType(TextField).last, 'first,second');
      await t.tapAt(const Offset(2, 2));
      await t.pumpAndSettle();
      expect(w.forms, isEmpty);
      await open(t, 'mine');
      expect(value(t, 0), '');
      expect(value(t, 1), 'first, second');
      await click(t, '预检任务');
      expect(find.textContaining('请检查'), findsOneWidget);
      expect(w.forms, isEmpty);
      await click(t, '取消');
      expect(w.transientForms, isEmpty);
      await open(t, 'mine');
      expect(value(t, 0), '1');
      expect(find.byType(TextField), findsOneWidget);
      await click(t, '一键领取');
      await close(t);
      await open(t, 'mine');
      expect(find.text('素材图标名'), findsNothing);
      await click(t, '预检任务');
      expect(result?['options'], {'oneClick': true, 'limit': 1});
      expect(w.transientForms, isEmpty);
    },
  );

  testWidgets(
    'Project drafts are versioned and clearing one leaves others intact',
    (t) async {
      await open(t, 'battle', quick: true);
      await click(t, '每隔几场刷新助战');
      await t.enterText(find.byType(TextField).first, '9');
      await close(t);
      w.projects.first['hash'] = 'new';
      await open(t, 'battle', quick: true);
      expect(find.text('放弃暂存'), findsNothing);
      await click(t, '取消');
      w.projects.first['hash'] = 'a';
      await open(t, 'battle', quick: true);
      expect(value(t, 0), '9');
      await close(t);
      await open(t, 'weekly');
      await t.enterText(find.byType(TextField).first, '10');
      expect(find.byType(TextField), findsOneWidget);
      await click(t, '自然 AP 上限');
      await t.enterText(find.byType(TextField).last, '400');
      await close(t);
      clearJobDrafts(w, 'battle', project: w.projects.last);
      expect(w.transientForms.length, 2);
      clearJobDrafts(w, 'battle', project: w.projects.first);
      expect(w.transientForms.length, 1);
      await open(t, 'weekly');
      expect(value(t, 0), '10');
      expect(value(t, 1), '400');
      await close(t);
      clearJobDrafts(w, 'weekly');
      expect(w.transientForms, isEmpty);
    },
  );

  testWidgets(
    'Optional project selection is restored only while its version exists',
    (t) async {
      await open(t, 'tower');
      await click(t, '选用方案（可选）');
      await click(t, '乙');
      await click(t, '确认选用');
      await t.enterText(find.byType(TextField).first, '5');
      await close(t);
      await open(t, 'tower');
      expect(find.text('乙'), findsOneWidget);
      expect(value(t, 0), '5');
      await close(t);
      w.projects.last['hash'] = 'changed';
      await open(t, 'tower');
      expect(find.text('选用方案（可选）'), findsOneWidget);
      expect(value(t, 0), '1');
      await click(t, '取消');
      expect(w.forms, isEmpty);
    },
  );

  testWidgets(
    'A scope change during editing cannot publish or reinsert stale inputs',
    (t) async {
      await open(t, 'weekly');
      await t.enterText(find.byType(TextField).first, '7');
      w.inventory = {
        'account': {'tag': 'other'},
      };
      w.resetInputs();
      await click(t, '预检任务');
      expect(find.textContaining('账号或设备已变化'), findsOneWidget);
      await close(t);
      expect(w.forms, isEmpty);
      expect(w.transientForms, isEmpty);
    },
  );
}
