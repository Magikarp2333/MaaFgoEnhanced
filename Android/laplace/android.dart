// A single, local replay per FlutterEngine. The host only sends a JSON snapshot.
import 'dart:convert';
import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';
import 'main.dart' show simulate;

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  const channel = MethodChannel('maafgo/laplace');
  String result;
  try {
    final input = await channel.invokeMethod<Uint8List>('job');
    if (input == null) throw const FormatException();
    final job = jsonDecode(utf8.decode(input)) as Map<String, dynamic>;
    final request = job['request'] as Map<String, dynamic>;
    if (request['protocol'] != 4 ||
        !const {'probe', 'manual'}.contains(request['mode'])) {
      throw const FormatException();
    }
    final root = await channel.invokeMethod<String>('temporaryRoot');
    if (root == null || root.isEmpty) throw const FormatException();
    result = jsonEncode(await simulate(job, temporaryRoot: root));
  } catch (_) {
    // A JSON parser error may contain part of the input. Never send that to logs.
    result = jsonEncode({
      'protocol': 4,
      'success': false,
      'message': '请选择协议 4 本地回放任务，支持 manual 或 probe 模式。',
    });
  }
  await channel.invokeMethod<void>('result', result);
}
