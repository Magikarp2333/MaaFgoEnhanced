import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:maafgo_enhanced/adb.dart';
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
Future<void> _closeSheet(WidgetTester t) =>
    _tap(t, find.byType(CloseButton).last);
Finder _field(String label) => find.byWidgetPredicate(
  (w) => w is TextField && w.decoration?.labelText == label,
);
String _value(WidgetTester t, String label) =>
    t.widget<TextField>(_field(label)).controller!.text;
bool _automatic(WidgetTester t) =>
    t.widget<SwitchListTile>(find.byType(SwitchListTile)).value;

Future<void> _edit(WidgetTester t, String label, String text) async {
  final target = _field(label);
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
    AdbQuery? queryAdb,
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
                  await editProfiles(
                    ctx,
                    workspace,
                    profile,
                    (_) async {},
                    queryAdb: queryAdb,
                  );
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

  testWidgets('Shared runtime is shown without modifying the manifest', (
    t,
  ) async {
    workspace.device['sharedRuntime'] = true;
    await start(t);
    expect(find.textContaining('配置与 BOX 单独保存'), findsOneWidget);
    expect(jsonDecode(profile.readAsStringSync()), doc);
  });

  testWidgets(
    'Closing retains the list, parallelism and unfinished edits in this workspace only',
    (t) async {
      final original = workspace;
      await start(t);
      await _click(t, '新增实例');
      await _edit(t, '实例标识', 'second');
      await _edit(t, '实例目录', 'two');
      await _click(t, '应用到列表');
      await _click(t, '1 个实例');
      await _click(t, '2 个实例');
      await _tap(t, find.byTooltip('编辑 main'));
      await _edit(t, '实例目录', 'not-applied');
      await _closeSheet(t);
      expect(
        t
            .widget<FilledButton>(find.widgetWithText(FilledButton, '预检配置'))
            .onPressed,
        isNull,
      );
      await _closeSheet(t);
      workspace = Workspace(api, true, {'instance': 'main', 'layer': 'cn'});
      await _click(t, '设置');
      expect(find.text('second'), findsNothing);
      await _closeSheet(t);

      workspace = original;
      await _click(t, '设置');
      expect(find.textContaining('已恢复暂存'), findsOneWidget);
      expect(find.text('second'), findsOneWidget);
      expect(find.text('2 个实例'), findsOneWidget);
      await _click(t, '继续编辑 main');
      expect(_value(t, '实例目录'), 'not-applied');
      await _click(t, '取消');
      expect(find.text('继续编辑 main'), findsNothing);
      expect(find.text('one'), findsOneWidget);
      expect(find.text('second'), findsOneWidget);
      await _click(t, '取消');
      await _click(t, '设置');
      expect(find.text('second'), findsNothing);
      expect(find.text('1 个实例'), findsOneWidget);
      expect(workspace.transientForms, isEmpty);
      expect(jsonDecode(profile.readAsStringSync()), doc);
      expect(api.calls, isEmpty);
    },
  );

  testWidgets(
    'Resumed ADB input is validated again and never reconnects automatically',
    (t) async {
      File(p.join(dir.path, 'adb')).writeAsStringSync('stub');
      final ops = <String>[];
      await start(
        t,
        queryAdb: ({required op, adb, device, avd}) async {
          ops.add(op);
          return {'adb': p.join(dir.path, 'adb'), 'devices': []};
        },
      );
      await _click(t, '新增实例');
      await _edit(t, '实例标识', 'main');
      await _edit(t, '实例目录', 'two');
      await _click(t, '查找模拟器');
      await _edit(t, 'ADB 可执行文件', 'adb');
      await _edit(t, '设备地址或序列号', 'emulator-5554');
      await _click(t, '自动重连');
      await _closeSheet(t);
      await _closeSheet(t);
      await _click(t, '设置');
      await _click(t, '继续新增实例');
      expect(_value(t, '设备地址或序列号'), 'emulator-5554');
      expect(_automatic(t), isTrue);
      expect(ops, ['scan', 'scan']);
      await _click(t, '应用到列表');
      expect(find.text('此标识已在使用。'), findsOneWidget);
      await _edit(t, '实例标识', 'second');
      await _click(t, '应用到列表');
      expect(find.text('继续新增实例'), findsNothing);
      expect(find.text('second'), findsOneWidget);
      expect(jsonDecode(profile.readAsStringSync()), doc);
    },
  );

  testWidgets(
    'A changed device or manifest invalidates the draft before preflight',
    (t) async {
      await start(t);
      await _tap(t, find.byTooltip('编辑 main'));
      await _edit(t, '实例目录', 'pending');
      await _click(t, '应用到列表');
      workspace.device['device'] = 'emulator-5556';
      await _click(t, '预检配置');
      expect(find.textContaining('当前设备已变化'), findsOneWidget);
      expect(dir.listSync(), hasLength(1));
      await _closeSheet(t);
      await _click(t, '设置');
      expect(find.textContaining('已跳过旧暂存'), findsOneWidget);
      expect(find.text('pending'), findsNothing);
      await _tap(t, find.byTooltip('编辑 main'));
      await _edit(t, '实例目录', 'other-edit');
      await _closeSheet(t);
      await _closeSheet(t);
      doc['instances'][0]['root'] = 'external';
      profile.writeAsStringSync(jsonEncode(doc));
      await _click(t, '设置');
      expect(find.text('external'), findsOneWidget);
      expect(find.text('继续编辑 main'), findsNothing);
      expect(workspace.transientForms, isEmpty);
      expect(jsonDecode(profile.readAsStringSync()), doc);
    },
  );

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
      await _edit(t, '实例目录', 'two');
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
  testWidgets('Mac profiles show ADB, native window and compatible channels', (
    t,
  ) async {
    await start(t, width: 1000);
    await _click(t, '新增实例');
    await _click(t, '仅预览');
    expect(find.text('MXU 桌面配对'), findsNothing);
    expect(find.text('macOS 窗口'), findsOneWidget);
    await _click(t, '安卓设备 · ADB');
    expect(find.text('原始压缩 · RawWithGzip'), findsOneWidget);
    expect(find.text('ADB Shell'), findsOneWidget);
    expect(t.takeException(), isNull);
  }, variant: TargetPlatformVariant.only(TargetPlatform.macOS));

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
    await _edit(t, '实例目录', 'second');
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

  testWidgets(
    'Discovery stages only a selected online device and one known layer',
    (t) async {
      final source = profile.readAsStringSync();
      final program = File(p.join(dir.path, 'adb'))..writeAsStringSync('stub');
      final scans = <String?>[];
      await start(
        t,
        queryAdb: ({required op, adb, device, avd}) async {
          scans.add(adb);
          return {
            'adb': program.path,
            'devices': [
              {'serial': 'usb-1', 'state': 'unauthorized'},
              {'serial': 'usb-2', 'state': 'offline'},
              {
                'serial': 'usb-3',
                'state': 'device',
                'layers': ['cn', 'jp'],
              },
              {
                'serial': 'emulator-5554',
                'name': 'Pixel_3',
                'avd': 'Pixel_3',
                'state': 'device',
                'layers': ['jp'],
                'size': '1280×720',
              },
            ],
          };
        },
      );
      expect(scans, isEmpty);
      await _click(t, '查找模拟器');
      expect(scans, [null]);
      expect(find.textContaining('1280×720'), findsOneWidget);
      await _click(t, '未授权');
      await _click(t, '离线');
      expect(_value(t, '设备地址或序列号'), isEmpty);
      await _click(t, 'usb-3');
      expect(find.text('国服'), findsOneWidget);
      await _click(t, 'Pixel_3');
      expect(_value(t, 'ADB 可执行文件'), program.path);
      expect(_value(t, '设备地址或序列号'), 'emulator-5554');
      expect(find.text('日服'), findsOneWidget);
      expect(_automatic(t), isTrue);
      expect(scans, [null]);
      await _click(t, '应用到列表');
      expect(find.textContaining('日服   ·   安卓设备'), findsOneWidget);
      await _tap(t, find.byTooltip('编辑 main'));
      expect(scans, [null, null]);
      expect(find.text('绑定模拟器  Pixel_3'), findsOneWidget);
      expect(_automatic(t), isTrue);
      await _edit(t, '设备地址或序列号', 'emulator-5556');
      expect(_automatic(t), isFalse);
      expect(find.text('绑定模拟器  Pixel_3'), findsNothing);
      expect(profile.readAsStringSync(), source);
      expect(t.takeException(), isNull);
    },
    variant: TargetPlatformVariant.only(TargetPlatform.macOS),
  );

  testWidgets('A saved manual path needs confirmation before the first scan', (
    t,
  ) async {
    final path = p.join(dir.path, 'adb');
    File(path).writeAsStringSync('stub');
    (doc['instances'].first as Json).addAll({'adb': 'adb', 'device': 'usb-1'});
    profile.writeAsStringSync(jsonEncode(doc));
    final scans = <String?>[];
    await start(
      t,
      queryAdb: ({required op, adb, device, avd}) async {
        scans.add(adb);
        return {'adb': adb ?? p.join(dir.path, 'system', 'adb'), 'devices': []};
      },
    );
    await _tap(t, find.byTooltip('编辑 main'));
    expect(_value(t, 'ADB 可执行文件'), 'adb');
    expect(_value(t, '设备地址或序列号'), 'usb-1');
    expect(_automatic(t), isFalse);
    await _click(t, '自动重连');
    expect(_automatic(t), isTrue);
    await _click(t, '使用指定 ADB');
    expect(find.textContaining(path), findsOneWidget);
    await _click(t, '取消');
    expect(scans, [null]);
    await _click(t, '使用指定 ADB');
    await _click(t, '信任并运行');
    await _click(t, '刷新设备');
    expect(scans, [null, path, path]);
    await _edit(t, 'ADB 可执行文件', 'new/adb');
    expect(_automatic(t), isFalse);
    await _click(t, '重连此设备');
    expect(find.text('信任并运行'), findsOneWidget);
    expect(scans, [null, path, path]);
    expect(t.takeException(), isNull);
  });

  testWidgets(
    'Reconnect checks the exact saved serial and AVD, leaving a changed port unselected',
    (t) async {
      final path = p.join(dir.path, 'adb');
      File(path).writeAsStringSync('stub');
      (doc['instances'].first as Json).addAll({
        'adb': path,
        'device': 'emulator-5554',
        'avd': 'Old',
        'autoReconnect': true,
      });
      profile.writeAsStringSync(jsonEncode(doc));
      final reconnects = <(String?, String?, String?)>[];
      final delayed = Completer<Json>();
      await start(
        t,
        queryAdb: ({required op, adb, device, avd}) async {
          final scan = op == 'scan';
          if (!scan) reconnects.add((adb, device, avd));
          if (reconnects.length == 3) return delayed.future;
          return {
            'adb': path,
            'devices': [
              {
                'serial': scan ? 'emulator-5556' : device,
                'state': 'device',
                'avd': !scan && reconnects.length == 1 ? 'Other' : 'Old',
              },
            ],
          };
        },
      );
      await _tap(t, find.byTooltip('编辑 main'));
      expect(_value(t, '设备地址或序列号'), 'emulator-5554');
      expect(find.textContaining('同名模拟器'), findsOneWidget);
      await _click(t, '重连此设备');
      expect(reconnects, [(path, 'emulator-5554', 'Old')]);
      expect(find.textContaining('模拟器身份不符'), findsWidgets);
      expect(_value(t, '设备地址或序列号'), 'emulator-5554');
      await _click(t, '重连此设备');
      expect(find.text('已连接 emulator-5554'), findsOneWidget);
      await _click(t, 'emulator-5556');
      expect(_value(t, '设备地址或序列号'), 'emulator-5556');
      expect(find.text('绑定模拟器  Old'), findsOneWidget);
      await _click(t, '重连此设备');
      await _edit(t, '设备地址或序列号', 'emulator-5558');
      delayed.complete({
        'adb': path,
        'devices': [
          {'serial': 'emulator-5556', 'state': 'device', 'avd': 'Old'},
        ],
      });
      await t.pumpAndSettle();
      expect(find.textContaining('已连接'), findsNothing);
      expect(_value(t, '设备地址或序列号'), 'emulator-5558');
      expect(t.takeException(), isNull);
    },
  );

  testWidgets(
    'Duplicate addresses and AVD names in other profiles stay disabled',
    (t) async {
      doc['instances'].addAll([
        {
          'alias': 'second',
          'root': 'two',
          'adb': 'adb',
          'device': 'localhost:05565',
        },
        {
          'alias': 'third',
          'root': 'three',
          'adb': 'adb',
          'device': 'emulator-5554',
          'avd': 'Pixel',
        },
      ]);
      profile.writeAsStringSync(jsonEncode(doc));
      await start(
        t,
        queryAdb: ({required op, adb, device, avd}) async => {
          'adb': p.join(dir.path, 'adb'),
          'devices': [
            {'serial': '127.0.0.1:5565', 'state': 'device'},
            {'serial': 'emulator-5556', 'avd': 'Pixel', 'state': 'device'},
          ],
        },
      );
      await _tap(t, find.byTooltip('编辑 main'));
      await _click(t, '查找模拟器');
      await _click(t, '已绑定 second');
      await _click(t, '已绑定 third');
      expect(_value(t, '设备地址或序列号'), isEmpty);
      expect(t.takeException(), isNull);
    },
  );

  testWidgets(
    'Discovery errors, empty lists and timeouts allow manual editing and retry',
    (t) async {
      final pending = Completer<Json>();
      var attempts = 0;
      await start(
        t,
        queryAdb: ({required op, adb, device, avd}) async {
          if (++attempts == 1) throw const FormatException('找不到 ADB');
          if (attempts == 2) return pending.future;
          return {'adb': p.join(dir.path, 'adb'), 'devices': []};
        },
      );
      await _click(t, '查找模拟器');
      expect(find.text('找不到 ADB'), findsOneWidget);
      await _click(t, '刷新设备');
      await _edit(t, '设备地址或序列号', 'emulator-5554');
      await t.pump(const Duration(seconds: 33));
      await t.pumpAndSettle();
      expect(find.textContaining('响应超时'), findsOneWidget);
      await _click(t, '刷新设备');
      expect(find.textContaining('未发现设备'), findsOneWidget);
      expect(_value(t, '设备地址或序列号'), 'emulator-5554');
      expect(attempts, 3);
      expect(t.takeException(), isNull);
    },
  );
}
