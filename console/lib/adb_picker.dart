import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:path/path.dart' as p;

import 'adb.dart';
import 'session.dart';
import 'widgets.dart';
import 'workshop/fields.dart';
import 'workshop/panels.dart';

const _states = {
  'device': '在线',
  'offline': '离线',
  'unauthorized': '未授权',
  'missing': '未发现',
  'mismatch': '身份不符',
  'unknown': '状态未知',
};

/// Only an explicit selection changes the profile. Listing devices (including
/// reopening an existing binding) always starts with system discovery.
class AdbPicker extends StatefulWidget {
  const AdbPicker({
    required this.query,
    required this.adb,
    required this.device,
    required this.avd,
    required this.owner,
    required this.select,
    super.key,
  });

  final AdbQuery query;
  final String adb, device;
  final String? avd;
  final String? Function(String serial, String? avd) owner;
  final void Function(String adb, Json device) select;

  @override
  State<AdbPicker> createState() => _AdbPickerState();
}

class _AdbPickerState extends State<AdbPicker> {
  String? _program, _message;
  bool _busy = false, _warning = false, _custom = false;
  List<Json> _devices = [];

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _query();
    });
  }

  @override
  void didUpdateWidget(AdbPicker old) {
    super.didUpdateWidget(old);
    if (widget.adb != old.adb ||
        widget.device != old.device ||
        widget.avd != old.avd) {
      _message = null;
    }
  }

  Future<void> _query({bool custom = false, bool reconnect = false}) async {
    if (_busy) return;
    final path = custom || reconnect ? widget.adb : null;
    final serial = widget.device;
    final avd = widget.avd;
    bool changed() =>
        !mounted ||
        (path != null && path != widget.adb) ||
        (reconnect && (serial != widget.device || avd != widget.avd));
    if (path != null && path != _program) {
      final trusted = await ask(
        context,
        '使用指定的 ADB？',
        '将运行下面的本地程序。请核对完整路径并确认来源可信。\n\n$path',
        '信任并运行',
      );
      if (!trusted || changed()) return;
    }
    setState(() {
      _busy = true;
      _warning = false;
      _message = reconnect ? '正在重连 $serial…' : '正在查找 ADB 设备…';
      if (!reconnect) {
        _devices = [];
        _program = null;
      }
    });
    try {
      final response = await widget
          .query(
            op: reconnect ? 'reconnect' : 'scan',
            adb: path,
            device: reconnect ? serial : null,
            avd: reconnect ? avd : null,
          )
          .timeout(const Duration(seconds: 32));
      if (changed()) return;
      final program = response['adb'];
      if (program is! String || !p.isAbsolute(program)) {
        throw const FormatException(
          '未找到 ADB。请安装 Android Platform Tools 或填写可信路径。',
        );
      }
      final found = rows(response['devices']);
      if (reconnect) {
        if (found.length != 1 || found.single['serial'] != serial) {
          throw const FormatException('未找到指定设备。地址变化时请刷新并重新选择。');
        }
        final result = Json.of(found.single);
        if (result['state'] == 'device' &&
            avd != null &&
            avd != result['avd']) {
          result['state'] = 'mismatch';
        }
        if (_program == program) {
          final index = _devices.indexWhere((d) => d['serial'] == serial);
          if (index < 0) {
            _devices.add(result);
          } else if (_devices[index]['state'] != 'device' ||
              result['state'] != 'device') {
            _devices[index] = result;
          }
        }
        if (result['state'] != 'device') {
          throw FormatException(_problem(result['state']));
        }
        _message = '已连接 $serial';
      } else {
        _custom = custom;
        _program = program;
        _devices = found.toList();
        _message = found.isEmpty ? '未发现设备。请启动模拟器并开启 ADB 调试，或手动填写端口后重连。' : null;
      }
    } catch (e) {
      if (changed()) return;
      _warning = true;
      _message = switch (e) {
        TimeoutException() => 'ADB 响应超时，请检查模拟器后重试。',
        FormatException() => e.message,
        _ => 'ADB 查询失败，请检查路径和模拟器后重试。',
      };
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  String _problem(Object? state) => switch (state) {
    'unauthorized' => '未授权。请在设备上允许 USB 调试后刷新。',
    'offline' => '设备离线，请启动模拟器后重试。',
    'mismatch' => '模拟器身份不符，已保留原绑定。请核对设备后重新选择。',
    _ => '未找到指定设备。地址变化时请刷新并重新选择。',
  };

  Widget _device(Json row) {
    final serial = row['serial'] as String, avd = row['avd'] as String?;
    final state = row['state'];
    final owner = widget.owner(serial, avd);
    final selected =
        serial == widget.device &&
        _program == widget.adb &&
        (widget.avd == null || widget.avd == avd);
    final layers = row['layers'] as List? ?? const [];
    final name = row['name'] ?? avd ?? serial;
    return Tile(
      selected: selected,
      border: true,
      tap: _busy || owner != null || state != 'device'
          ? null
          : () {
              widget.select(_program!, row);
            },
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Wrap(
            spacing: 8,
            runSpacing: 4,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Text(name, style: strong),
              Pill(
                _states[state] ?? '状态未知',
                color: state == 'device' ? good : amber,
              ),
              if (selected) Icon(Icons.check_circle_outline, color: sea),
            ],
          ),
          if (name != serial) Text(serial, style: caption),
          if (owner != null) Text('已绑定 $owner', style: caption),
          if (owner == null &&
              avd != null &&
              avd == widget.avd &&
              serial != widget.device)
            Text(
              '同名模拟器的地址已变化。核对后重新选择并确认保存。',
              style: caption.copyWith(color: amber),
            ),
          if (serial == widget.device &&
              widget.avd != null &&
              avd != widget.avd &&
              state == 'device')
            Text('此地址的模拟器与原绑定不符，请核对设备。', style: caption.copyWith(color: amber)),
          Text(
            [
              if (avd != null && avd != name) avd,
              if (row['size'] != null) row['size'],
              if (layers.contains('cn')) '国服',
              if (layers.contains('jp')) '日服',
              if (layers.isEmpty && state == 'device') '未识别区服',
              if (state != 'device') _problem(state),
            ].join('   ·   '),
            style: caption,
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final manual = widget.adb.isNotEmpty;
    final bound = manual && widget.device.isNotEmpty;
    final custom = _custom && _program == widget.adb;
    return stack([
      flow([
        action(
          '刷新设备',
          _busy ? null : () => _query(custom: custom),
          icon: Icons.refresh,
        ),
        if (custom) action('查找系统 ADB', _busy ? null : () => _query()),
        if (manual && widget.adb != _program)
          action('使用指定 ADB', _busy ? null : () => _query(custom: true)),
        if (bound)
          action(
            '重连此设备',
            _busy || widget.owner(widget.device, widget.avd) != null
                ? null
                : () => _query(reconnect: true),
            icon: Icons.link,
          ),
      ]),
      if (_message != null)
        Text(
          _message!,
          style: caption.copyWith(color: _warning ? amber : muted),
        ),
      if (_program != null) SelectableText('探测路径  $_program', style: caption),
      if (_devices.isNotEmpty) ...[
        Text('选择在线设备后自动填写路径和地址。请核对区服与实例。', style: caption),
        for (final device in _devices) _device(device),
      ],
    ]);
  }
}
