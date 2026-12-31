import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:path/path.dart' as p;
import 'package:flutter_test/flutter_test.dart';
import 'package:maafgo_enhanced/desktop_updates.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/update_panel.dart';

class _Status implements Gateway {
  _Status(this.answers);
  final Map<String, Json> answers;
  @override
  Future<Json> call(String name, Json args) async {
    expect(args, isEmpty);
    return answers[name]!;
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

void main() {
  const first = {
    'instance': 'a',
    'projectRoot': '/a',
    'device': 'a',
    'status': 'idle',
  };
  const second = {
    'instance': 'b',
    'projectRoot': '/b',
    'window': 1,
    'status': 'completed',
  };
  test('fresh status protects active work and blocks unknown states', () async {
    for (final state in <Json>[
      {},
      {'status': 'starting'},
      {'status': 'running'},
      {'status': 'stopping'},
      {'status': 'unreachable'},
      {'status': 'unconfirmed'},
      for (final field in [
        'cleanupPending',
        'externalBusy',
        'lockUnavailable',
        'farmRunning',
      ])
        {'status': 'completed', field: true},
    ]) {
      expect(
        await idleProfiles(_Status({'status': state}), [first], false),
        isNull,
      );
    }
    expect(
      await idleProfiles(
        _Status({
          'status': {'status': 'stopped'},
        }),
        [first],
        false,
      ),
      [
        {'projectRoot': '/a', 'device': 'a', 'window': null},
      ],
    );
  });

  test(
    'a single queued or active job on any instance defers restart',
    () async {
      for (final queue in <Json>[
        {},
        {'active': []},
        {
          'queued': [],
          'active': [{}],
        },
        {
          'queued': [{}],
          'active': [],
        },
      ]) {
        expect(
          await idleProfiles(_Status({'queue_status': queue}), [
            first,
            second,
          ], true),
          isNull,
        );
      }
      Future<List<Json>?> check(List<Json> profiles) => idleProfiles(
        _Status({
          'queue_status': {'queued': [], 'active': []},
          'instances': {'instances': profiles},
        }),
        [first, second],
        true,
      );
      expect(await check([first]), isNull);
      expect(
        await check([
          first,
          {
            ...second,
            'ticket': {'status': 'queued'},
          },
        ]),
        isNull,
      );
      expect(
        await check([
          first,
          {...second, 'status': 'running'},
        ]),
        isNull,
      );
      expect(await check([first, second]), hasLength(2));
    },
  );

  test(
    'preferences persist outside the app, pending version reconciles',
    () async {
      final folder = Directory.systemTemp.createTempSync('update-settings-');
      addTearDown(() => folder.deleteSync(recursive: true));
      final config = Directory(p.join(folder.path, 'data', 'config'))
        ..createSync(recursive: true);
      final file = File(p.join(config.path, 'desktop-updates.json'));
      file.writeAsStringSync('{"automatic":false}');
      final app = Directory(p.join(folder.path, 'app'))..createSync();
      final metadata = File(p.join(app.path, 'desktop-version.json'))
        ..writeAsStringSync('{"version":"0.1.10"}');
      DesktopUpdates open() {
        final updates = DesktopUpdates(() async => null);
        addTearDown(updates.dispose);
        updates.start(app.path, config.parent.path);
        return updates;
      }

      final updates = open();
      expect(updates.phase, UpdatePhase.idle);
      updates.configure(source: 'preview');
      expect(open().channel, 'preview');
      final settings = jsonDecode(file.readAsStringSync()) as Json;
      expect(settings['automatic'], isFalse);
      expect(metadata.readAsStringSync(), '{"version":"0.1.10"}');
      file.writeAsStringSync(jsonEncode({...settings, 'pending': '0.1.11'}));
      expect(open().phase, UpdatePhase.error);
      expect(
        jsonDecode(file.readAsStringSync()).containsKey('pending'),
        isFalse,
      );
    },
    skip: !Platform.isMacOS && !Platform.isWindows,
  );

  test('the detached helper requires explicit consent and an idle permit before exit', () async {
    final root = Directory.systemTemp.createTempSync('desktop-protocol-');
    addTearDown(() => root.deleteSync(recursive: true));
    Directory(p.join(root.path, 'python')).createSync();
    Link(p.join(root.path, 'python', 'python3')).createSync('/usr/bin/python3');
    Directory(p.join(root.path, 'console')).createSync();
    Directory(p.join(root.path, 'config')).createSync();
    File(p.join(root.path, 'config', 'desktop-updates.json'))
        .writeAsStringSync('{"automatic":false}');
    File(p.join(root.path, 'desktop-version.json'))
        .writeAsStringSync('{"version":"0.1.10"}');
    File(p.join(root.path, 'console', 'desktop_update.py'))
        .writeAsStringSync(r'''
import json, sys
if sys.argv[1]=="check":
    print(json.dumps({"event":"checked","release":{"meta":{"version":"0.1.11"},"sha256":"expected"}}))
else:
    assert sys.argv[1:4] == ["install","stable","expected"]
    print('{"event":"ready"}',flush=True)
    line=sys.stdin.readline()
    if line:
        assert json.loads(line)["command"] == "install"
        print('{"event":"armed"}',flush=True)
        assert sys.stdin.readline().strip() == "exit"
''');
    var idle = false, exited = false;
    final waiting = Completer<void>();
    final updates = DesktopUpdates(() async {
      if (!idle) {
        waiting.complete();
        return null;
      }
      return UpdatePermit([first], [], () {}, () async {
        exited = true;
      });
    });
    addTearDown(updates.dispose);
    updates.start(root.path, root.path);
    await updates.check();
    expect(updates.phase, UpdatePhase.available);
    final pending = updates.install();
    await waiting.future.timeout(const Duration(seconds: 10));
    expect(updates.phase, UpdatePhase.waiting);
    expect(exited, isFalse);
    updates.cancel();
    await pending;
    expect(exited, isFalse);
    idle = true;
    await updates.install();
    expect(updates.phase, UpdatePhase.installing);
    expect(exited, isTrue);
  }, skip: !Platform.isMacOS);
}
