import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:maafgo_enhanced/jobs.dart';
import 'package:maafgo_enhanced/schema_form.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';
import 'package:maafgo_enhanced/utilities.dart';

import 'console_test.dart' show Agent;

/// Optional integration check. Read only tools/list and capabilities, close
/// the real host, then render every form against an in-memory test gateway.
void main() {
  testWidgets('Walk real live metadata offline, do not submit', (t) async {
    final api = Agent();
    final w = Workspace(api, true, {'instance': 'mumu0', 'layer': 'cn'});
    await w.load();
    await t.runAsync(() async {
      final local = await LocalSession.connect([]);
      try {
        w.directory = await local.toolSchemas();
        final cap = await local.call('capabilities', {});
        w.runtime = cap['instances'] == null
            ? cap
            : await local.call('capabilities', {
                'instance': rows(cap['instances']).first['instance'],
              });
      } finally {
        await local.close();
      }
    });
    final routes = {...dedicatedRoutes, ...utilityNames};
    expect(w.directory, isNotEmpty);
    expect(
      routes.keys,
      containsAll(w.directory.keys),
      reason: 'Add a Chinese label or dedicated destination for new tools',
    );
    final dir = JobDirectory(w);
    expect(dir.kinds, isNotEmpty);
    expect(dir.kinds.toSet(), dir.forms.keys.toSet());
    for (final width in [360.0, 1180.0]) {
      t.view.devicePixelRatio = 1;
      t.view.physicalSize = Size(width, 760);
      late BuildContext ctx;
      await t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: Builder(
              builder: (context) {
                ctx = context;
                return const SizedBox();
              },
            ),
          ),
        ),
      );
      Future<void> close() async {
        await t.pumpAndSettle();
        expect(t.takeException(), isNull);
        Navigator.pop(ctx);
        await t.pumpAndSettle();
      }

      for (final k in dir.kinds.where((k) => k != 'project')) {
        configureJob(ctx, w, k);
        await close();
      }
      for (final k in utilityNames.keys.where(w.directory.containsKey)) {
        final schema = formForTool(w.directory[k]!);
        schemaDialog(ctx, k, schema, initialValues(schema));
        await close();
      }
    }
    expect(api.log.where((e) => e.$1.startsWith('start')), isEmpty);
  });
}
