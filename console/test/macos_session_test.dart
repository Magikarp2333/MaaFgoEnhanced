import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:maafgo_enhanced/connection.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:path/path.dart' as p;

// Exercise process paths without an SDK, a live backend or the user's HOME.
const _python = r'''#!/bin/sh
set -eu
payload="$(dirname "$(dirname "$0")")"
helper="$payload/console/macos_data.py"
if [ "$1" = -I ]; then
  [ "$2" = -B ] && [ "$3" = "$helper" ] || exit 1
  if [ ! -s "$helper" ]; then
    echo "迁移失败" >&2
    exit 1
  fi
  cat "$helper"
  exit 0
fi
[ "$PWD" = "$(cat "$helper")" ] || exit 1
[ "$4" = "$payload/console/stdio_host.py" ] || exit 1
if [ "$#" = 8 ]; then
  [ "$5" = --instances ] && [ -s "$6" ] && [ "$7" = --print-config ] || exit 1
  exit 0
fi
if [ -f config/gui-instances.json ]; then
  [ "$5" = --instances ] && [ "$6" = "$PWD/config/gui-instances.json" ] || exit 1
else
  [ "$#" = 4 ] || exit 1
fi
read -r request
echo '{"id":1,"result":{"serverInfo":{"name":"maafgo-enhanced"}}}'
cat >/dev/null
''';

void main() {
  if (!Platform.isMacOS) return;
  late Directory temp, data;
  late File helper;

  String executable(String name) =>
      p.join(temp.path, name, 'Contents', 'MacOS', 'MaaFgoConsole');

  setUp(() async {
    temp = Directory(
      Directory.systemTemp.createTempSync().resolveSymbolicLinksSync(),
    );
    data = Directory(
      p.join(temp.path, 'Application Support', 'MaaFgo Enhanced'),
    )..createSync(recursive: true);
    final root = p.join(
      temp.path,
      '测试应用.app',
      'Contents',
      'Resources',
      'MaaFgo',
    );
    helper = File(p.join(root, 'console', 'macos_data.py'))
      ..createSync(recursive: true)
      ..writeAsStringSync(data.path);
    final python = File(p.join(root, 'python', 'python3'))
      ..createSync(recursive: true)
      ..writeAsStringSync(_python);
    expect((await Process.run('/bin/chmod', ['700', python.path])).exitCode, 0);
  });
  tearDown(() => temp.deleteSync(recursive: true));

  test(
    'Save the first binding outside the app and reopen it after moving the app',
    () async {
      final first = await LocalSession.connect(
        [],
        executable: executable('测试应用.app'),
      );
      final file = first.manifest!;
      expect(file.path, p.join(data.path, 'config', 'gui-instances.json'));
      expect(file.existsSync(), isFalse);
      final doc = {
        'instances': [
          {'alias': 'local', 'root': data.path},
          {'alias': 'second', 'root': '../Instances/second'},
        ],
      };
      expect(
        await saveProfiles(
          file,
          null,
          doc,
          first.validateManifest,
          () async => true,
        ),
        isTrue,
      );
      await first.close();

      Directory(p.join(temp.path, '测试应用.app'))
          .renameSync(p.join(temp.path, '新版.app'));
      final next = await LocalSession.connect(
        [],
        executable: executable('新版.app'),
      );
      expect(next.manifest!.path, file.path);
      expect(jsonDecode(next.manifest!.readAsStringSync()), doc);
      await next.close();
    },
  );

  test(
    'Migration errors stop launch without selecting another project',
    () async {
      helper.writeAsStringSync('');
      await expectLater(
        LocalSession.connect([], executable: executable('测试应用.app')),
        throwsA(
          isA<FormatException>().having((e) => e.message, 'message', '迁移失败'),
        ),
      );
      helper.deleteSync();
      await expectLater(
        LocalSession.connect([], executable: executable('测试应用.app')),
        throwsFormatException,
      );
      expect(data.listSync(), isEmpty);
    },
  );
}
