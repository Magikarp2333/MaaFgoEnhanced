import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';
import 'package:path/path.dart' as p;

bool get usesCommand => defaultTargetPlatform == TargetPlatform.macOS;

SingleActivator workshopShortcut(
  LogicalKeyboardKey key, {
  bool shift = false,
}) => SingleActivator(
  key,
  meta: usesCommand,
  control: !usesCommand,
  shift: shift,
);

/// Accept the same single local file types on both runners. In particular,
/// Windows UNC paths and network URLs must not reach the file reader.
bool validBoxDrop(String path, {required bool macOS}) {
  if (path.contains('\x00')) return false;
  final absolute = macOS
      ? path.startsWith('/') && !path.startsWith('//')
      : RegExp(r'^[a-zA-Z]:[\\/]').hasMatch(path);
  if (!absolute || path.endsWith('/')) return false;
  final paths = macOS ? p.posix : p.windows;
  return const {
    '.json',
    '.txt',
    '.gz',
    '.gzip',
  }.contains(paths.extension(path).toLowerCase());
}

/// Keep Flutter platform channels out of the standalone Dart catalogue probe.
abstract final class MacWorkshop {
  static const _channel = MethodChannel('maafgo/workshop');

  static Future<T?> _call<T>(String method, [Object? args]) async {
    try {
      return await _channel.invokeMethod<T>(method, args);
    } on MissingPluginException {
      throw const FormatException('当前应用未提供本机工坊服务。请重新构建 Mac 控制台。');
    } on PlatformException catch (error) {
      throw FormatException(error.message ?? '无法完成本机工坊操作。');
    }
  }

  static Future<String?> pickFile(String kind, {String? save}) =>
      _call<String>('pickFile', {'kind': kind, 'save': ?save});

  static Future<Uint8List> pasteImage() async {
    final data = await _call<Uint8List>('pasteImage');
    if (data == null || data.isEmpty) {
      throw const FormatException('请先复制一张图片。');
    }
    if (data.length > 16 * 1024 * 1024) {
      throw const FormatException('剪贴板图片超过 16 MB。');
    }
    return data;
  }

  static Future<void> copyImage(Uint8List png) => _call<void>('copyImage', png);
}
