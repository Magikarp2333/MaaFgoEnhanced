import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:maafgo_enhanced/adb.dart';
import 'package:maafgo_enhanced/session.dart';

import 'console_test.dart' show Agent, start;

const serial = 'emulator-5554';
const avdName = 'Test-1';
Json reply(String state, {String? name = avdName, String address = serial}) => {
  'devices': [
    {'serial': address, 'state': state, 'avd': name},
  ],
};

AdbLink binding(AdbQuery query, {bool automatic = true}) => AdbLink(
  query,
  adb: '/test/adb',
  serial: serial,
  avd: avdName,
  automatic: automatic,
);

class BoundAgent extends Agent implements AdbConnections {
  BoundAgent(this.link);
  final AdbLink link;
  @override
  AdbLink? linkFor(Json device) => device['instance'] == 'mumu0' ? link : null;
}

void main() {
  test(
    'One transport request for simultaneous checks, no fallback device',
    () async {
      final result = Completer<Json>();
      var calls = 0;
      final link = binding(({required op, adb, device, avd}) {
        calls++;
        expect(
          [op, adb, device, avd],
          ['reconnect', '/test/adb', serial, avdName],
        );
        return result.future;
      });
      expect(link.due(DateTime.now()), isTrue);
      final first = link.reconnect();
      final second = link.reconnect();
      expect(identical(first, second), isTrue);
      expect(link.due(DateTime.now()), isFalse);
      result.complete(reply('device'));
      await first;
      expect(calls, 1);
      expect(link.online, isTrue);
      expect(link.due(DateTime.now()), isFalse);
      expect(link.due(DateTime.now().add(const Duration(seconds: 13))), isTrue);
    },
  );

  test(
    'Unknown identity, missing device and failed checks never report online',
    () async {
      var response = reply('device', name: 'Other');
      final link = binding(({required op, adb, device, avd}) async => response);
      for (final bad in [
        response,
        reply('device', name: null),
        reply('device', address: 'emulator-5556'),
      ]) {
        response = bad;
        await link.reconnect();
        expect(link.state, 'mismatch');
      }
      for (final state in ['missing', 'offline', 'unauthorized', 'unknown']) {
        response = reply(state);
        await link.reconnect();
        expect(link.state, state);
        expect(link.online, isFalse);
      }
      expect(
        link.due(DateTime.now().add(const Duration(seconds: 40))),
        isFalse,
      );
      expect(link.due(DateTime.now().add(const Duration(seconds: 61))), isTrue);
      response = {};
      await link.reconnect();
      expect(link.state, 'error');
      response = reply('device');
      await link.reconnect();
      expect(link.online, isTrue);
      expect(link.due(DateTime.now().add(const Duration(seconds: 13))), isTrue);
    },
  );

  testWidgets(
    'Startup checks opted-in idle device, manual retry preserves tasks',
    (t) async {
      var checks = 0;
      final agent = BoundAgent(
        binding(({required op, adb, device, avd}) async {
          return reply(++checks == 1 ? 'missing' : 'device');
        }),
      );
      await start(t, agent);
      expect(find.text('未发现设备'), findsOneWidget);
      expect(find.text(avdName), findsOneWidget);
      await t.tap(find.byTooltip('重连当前 ADB 设备'));
      await t.pumpAndSettle();
      expect(find.text('ADB 在线'), findsOneWidget);
      expect(checks, 2);
      expect(agent.log.where((e) => e.$1 == 'start_job'), isEmpty);
    },
  );

  testWidgets('Never automatically reconnect during a task or without opt-in', (
    t,
  ) async {
    var checks = 0;
    Future<Json> query({
      required String op,
      String? adb,
      String? device,
      String? avd,
    }) async {
      checks++;
      return reply('device');
    }

    final manual = binding(query, automatic: false);
    expect(manual.due(DateTime.now()), isFalse);
    final agent = BoundAgent(binding(query))..busy = true;
    await start(t, agent);
    await t.pump(const Duration(seconds: 8));
    expect(checks, 0);
    agent.busy = false;
    await t.pump(const Duration(seconds: 4));
    await t.pumpAndSettle();
    expect(checks, 1);
  });
}
