// Optional offline integration probe: dart test/project_catalog_probe.dart
// Uses only capabilities and the local instance's read-only catalogue.
import 'dart:io';

import 'package:maafgo_enhanced/project_schema.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';

Future<void> main(List<String> args) async {
  final api = await LocalSession.connect(args);
  try {
    final cap = await api.call('capabilities', {});
    final multi = cap['instances'] is List;
    for (final device in multi ? rows(cap['instances']) : [cap]) {
      final catalog = ProjectCatalog(Workspace(api, multi, device));
      final all = await catalog.tasks();
      int resolved = 0, total = 0;
      final types = <String>{};
      for (final task in all.where((r) => r['available'] != false)) {
        final form = ProjectForm(catalog, task);
        try {
          await form.resolve();
          for (final field in form.fields) {
            types.add(field.type);
            if (field.type == 'input' && field.inputs.isEmpty) {
              throw StateError('Missing input metadata: ${field.key}');
            }
            field.validate(form.value(field), explicit: false);
          }
          resolved++;
          total += form.fields.length;
        } catch (e) {
          throw StateError(
            'Task ${task['name']} could not be rendered: ${e.runtimeType}',
          );
        }
      }
      // Explicitly walk non-default branches with many children. This
      // materializes only an in-memory draft, not a preview or a game job.
      for (final item in all.where((s) => s['available'] != false)) {
        if (item['name'] == '技能升级' || item['name'] == '被动升级') {
          final form = ProjectForm(catalog, item);
          await form.resolve();
          final mode = form.fields.firstWhere((f) => f.skillMode).key;
          form.values[mode] = 'custom';
          await form.resolve();
          final fields = form.fields.where((f) => f.key.endsWith('等级')).length;
          if (fields != (item['name'] == '技能升级' ? 3 : 5)) {
            throw StateError('Missing skill level controls');
          }
          form.save();
        }
      }
      stdout.writeln(
        '${all.length} entries · $resolved available · $total active controls · ${types.join(', ')}',
      );
    }
  } finally {
    await api.close();
  }
}
