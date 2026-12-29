import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/connection.dart';
import 'package:maafgo_enhanced/session.dart';
import 'package:maafgo_enhanced/tasks.dart';
import 'package:maafgo_enhanced/widgets.dart';
import 'package:path/path.dart' as p;

class _Readonly implements Gateway {
  final calls = <String>[];
  @override
  Future<Json> call(String method, Json args) async {
    calls.add(method);
    if (method != 'instances') throw StateError(method);
    return {
      'instances': [
        {
          'instance': 'main',
          'device': 'emulator-5554',
          'layer': 'cn',
          'status': 'idle',
        },
      ],
      'maxParallel': 1,
    };
  }

  @override
  Future<Json> catalog(Json d) async => {};
  @override
  Future<void> close() async {}
  @override
  String? portrait(int id, bool equip) => null;
}

Future<void> _tap(WidgetTester tester, Finder target) async {
  await tester.ensureVisible(target);
  await tester.pumpAndSettle();
  await tester.tap(target);
  await tester.pumpAndSettle();
}

Future<void> _click(WidgetTester t, String label) =>
    _tap(t, find.text(label).last);
Future<void> _edit(WidgetTester t, String label, String text) async {
  final target = find.byWidgetPredicate(
    (w) => w is TextField && w.decoration?.labelText == label,
  );
  await t.ensureVisible(target);
  await t.pumpAndSettle();
  await t.enterText(target, text);
  await t.pumpAndSettle();
}

void main() {
  late Directory dir;
  late File profile;
  late _Readonly api;
  late Workspace workspace;
  late Json doc;
  setUp(() {
    dir = Directory.systemTemp.createTempSync('maafgo-connection-');
    profile = File(p.join(dir.path, 'gui-instances.json'));
    doc = {
      'instances': [
        <String, dynamic>{'alias': 'main', 'root': 'one', 'layer': 'cn'},
      ],
      'maxParallel': 1,
    };
    profile.writeAsStringSync(jsonEncode(doc));
    api = _Readonly();
    workspace = Workspace(api, true, {'instance': 'main', 'layer': 'cn'});
  });
  tearDown(() => dir.deleteSync(recursive: true));

  test(
    'Validation runs on a separate file before confirmation and conflict check',
    () async {
      final source = profile.readAsStringSync();
      const newer = 'edited externally';
      final next = <String, dynamic>{...doc, 'maxParallel': 1};
      var validations = 0;
      Future<void> validate(File tmp) async {
        expect(tmp.parent.path, dir.path);
        expect(tmp.path, isNot(profile.path));
        expect(jsonDecode(await tmp.readAsString()), next);
        expect(profile.readAsStringSync(), source);
        validations++;
      }

      expect(
        await saveProfiles(profile, source, next, validate, () async {
          expect(validations, 1);
          return false;
        }),
        isFalse,
      );
      expect(profile.readAsStringSync(), source);
      expect(dir.listSync().length, 1);
      await expectLater(
        saveProfiles(profile, source, next, validate, () async {
          profile.writeAsStringSync(newer);
          return true;
        }),
        throwsFormatException,
      );
      expect(profile.readAsStringSync(), newer);
      expect(dir.listSync().length, 1);
    },
  );

  test(
    'Refused or unavailable bindings do not overwrite a valid profile',
    () async {
      final source = profile.readAsStringSync();
      bool asked = false;
      Future<bool> confirm() async {
        asked = true;
        return true;
      }

      await expectLater(
        saveProfiles(
          profile,
          source,
          doc,
          (_) async => throw const FormatException('invalid profile'),
          confirm,
        ),
        throwsFormatException,
      );
      doc['instances'][0]['adb'] = 'missing/adb.exe';
      await expectLater(
        saveProfiles(profile, source, doc, (_) async {}, confirm),
        throwsFormatException,
      );
      expect(asked, isFalse);
      expect(profile.readAsStringSync(), source);
      expect(dir.listSync().length, 1);
    },
  );

  test('Valid changes replace only private manifest after approval', () async {
    final source = profile.readAsStringSync();
    doc['instances'].add(<String, dynamic>{
      'alias': 'second',
      'root': 'two',
      'layer': 'jp',
      'desktop': true,
    });
    doc['maxParallel'] = 2;
    final result = await saveProfiles(
      profile,
      source,
      doc,
      (_) async {},
      () async => true,
    );
    expect(result, isTrue);
    expect(jsonDecode(profile.readAsStringSync()), doc);
    expect(dir.listSync().length, 1);
  });

  Future<void> start(
    WidgetTester t, {
    bool external = false,
    double width = 360,
  }) async {
    t.view.devicePixelRatio = 1;
    t.view.physicalSize = Size(width, 800);
    addTearDown(t.view.reset);
    await t.pumpWidget(
      MaterialApp(
        theme: consoleTheme(),
        home: Scaffold(
          body: Builder(
            builder: (ctx) => TextButton(
              onPressed: () async {
                if (external) {
                  await editConnection(ctx, workspace);
                } else {
                  await editProfiles(ctx, workspace, profile, (_) async {});
                }
              },
              child: const Text('设置'),
            ),
          ),
        ),
      ),
    );
    await _click(t, '设置');
  }

  testWidgets(
    'External profiles are read-only and use public worker metadata',
    (t) async {
      await start(t, external: true);
      expect(find.text('连接设置 · 只读'), findsOneWidget);
      expect(find.text('新增实例'), findsNothing);
      expect(api.calls, ['instances']);
      expect(t.takeException(), isNull);
    },
  );
  testWidgets(
    'Desktop pairing, profile addition, parallelism and removal are staged',
    (t) async {
      await start(t);
      final source = profile.readAsStringSync();
      await _click(t, '新增实例');
      await _edit(t, '实例标识', 'main');
      await _edit(t, '增强版工程目录', 'two');
      await _click(t, '应用到列表');
      expect(find.text('此标识已在使用。'), findsOneWidget);
      await _edit(t, '实例标识', 'second');
      await _click(t, '仅预览');
      await _click(t, 'MXU 桌面配对');
      await _click(t, '国服');
      await _click(t, '日服');
      await _click(t, '应用到列表');
      expect(find.text('second'), findsOneWidget);
      expect(find.textContaining('日服   ·   MXU'), findsOneWidget);
      await _click(t, '1 个实例');
      await _click(t, '2 个实例');
      await _tap(t, find.byTooltip('移除 second'));
      await _click(t, '移除记录');
      expect(find.text('second'), findsNothing);
      expect(find.text('1 个实例'), findsOneWidget);
      await _click(t, '取消');
      expect(profile.readAsStringSync(), source);
      expect(t.takeException(), isNull);
    },
  );
  testWidgets('ADB controller fields and normalized duplicate detection', (
    t,
  ) async {
    File(p.join(dir.path, 'adb.exe')).writeAsStringSync('stub');
    (doc['instances'][0] as Json).addAll({
      'adb': 'adb.exe',
      'device': '127.0.0.1:1234',
      'capture': 'MinicapStream',
      'input': 'Maatouch',
    });
    profile.writeAsStringSync(jsonEncode(doc));
    await start(t, width: 920);
    await _tap(t, find.byTooltip('编辑 main'));
    expect(find.text('Minicap 视频流'), findsOneWidget);
    expect(find.text('Maatouch'), findsOneWidget);
    await _click(t, '取消');
    await _click(t, '新增实例');
    await _edit(t, '实例标识', 'two');
    await _edit(t, '增强版工程目录', 'second');
    await _click(t, '仅预览');
    await _click(t, '安卓设备 · ADB');
    await _edit(t, 'ADB 可执行文件', 'adb.exe');
    await _edit(t, '设备地址或序列号', 'localhost:01234');
    await _click(t, '应用到列表');
    expect(find.textContaining('其他实例已绑定'), findsOneWidget);
    await _edit(t, '设备地址或序列号', 'emulator-5554');
    await _click(t, '应用到列表');
    expect(find.textContaining('emulator-5554'), findsOneWidget);
    expect(t.takeException(), isNull);
  });
}
