import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:maafgo_enhanced/workshop/desktop.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('BOX drops accept local files for the active desktop only', () {
    for (final extension in ['json', 'TXT', 'gz', 'GZip']) {
      final posix = '/Users/test/我的 方案.$extension';
      final windows = 'D:\\BOX\\我的 方案.$extension';
      expect(validBoxDrop(posix, macOS: true), isTrue);
      expect(validBoxDrop(windows, macOS: false), isTrue);
      expect(validBoxDrop(posix, macOS: false), isFalse);
      expect(validBoxDrop(windows, macOS: true), isFalse);
    }
    for (final input in [
      '',
      'a.json',
      '../a.txt',
      'https://host/input.json',
      'file:///a.json',
      '//server/file.json',
      r'\\server\box\file.json',
      '/tmp/foo.json/',
      '/tmp/abc\x00.json',
      '/tmp/file.json.exe',
      r'D:\BOX\sample.png',
    ]) {
      for (final mac in [true, false]) {
        expect(validBoxDrop(input, macOS: mac), isFalse, reason: input);
      }
    }
  });

  testWidgets(
    'Workshop shortcuts follow the desktop modifier and preserve Shift',
    (tester) async {
      final isMac = defaultTargetPlatform == TargetPlatform.macOS;
      for (final shift in [true, false]) {
        final key = workshopShortcut(LogicalKeyboardKey.keyS, shift: shift);
        expect(key.meta, isMac);
        expect(key.control, !isMac);
        expect(key.shift, shift);
      }
    },
    variant: TargetPlatformVariant({
      TargetPlatform.windows,
      TargetPlatform.macOS,
    }),
  );

  const channel = MethodChannel('maafgo/workshop');
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  tearDown(() => messenger.setMockMethodCallHandler(channel, null));

  test(
    'Native picker forwards the suggested name and preserves cancellation',
    () async {
      final calls = <MethodCall>[];
      messenger.setMockMethodCallHandler(channel, (call) async {
        calls.add(call);
        return calls.length == 1 ? null : '/tmp/我的队伍.json';
      });
      expect(await MacWorkshop.pickFile('capture'), isNull);
      expect(
        await MacWorkshop.pickFile('json', save: '我的队伍.json'),
        '/tmp/我的队伍.json',
      );
      expect(calls.map((call) => call.method), ['pickFile', 'pickFile']);
      expect(calls.first.arguments, {'kind': 'capture'});
      expect(calls.last.arguments, {'kind': 'json', 'save': '我的队伍.json'});
    },
  );

  test('Image bytes stay binary on the Mac channel', () async {
    final data = Uint8List.fromList([137, 80, 78, 71]);
    messenger.setMockMethodCallHandler(channel, (call) async {
      if (call.method == 'pasteImage') {
        expect(call.arguments, isNull);
        return data;
      }
      expect(call.method, 'copyImage');
      expect(call.arguments, isA<Uint8List>());
      expect(call.arguments, data);
      return null;
    });
    expect(await MacWorkshop.pasteImage(), data);
    await MacWorkshop.copyImage(data);
  });

  test(
    'Empty paste and declined clipboard access remain recoverable',
    () async {
      messenger.setMockMethodCallHandler(channel, (_) async => Uint8List(0));
      await expectLater(MacWorkshop.pasteImage(), throwsFormatException);
      messenger.setMockMethodCallHandler(channel, (_) async {
        throw PlatformException(code: 'clipboard', message: '没有可用图片');
      });
      await expectLater(
        MacWorkshop.pasteImage(),
        throwsA(
          isA<FormatException>().having((e) => e.message, 'message', '没有可用图片'),
        ),
      );
    },
  );
}
