import 'package:material_ui/material_ui.dart';

import 'widgets.dart';
import 'workshop/panels.dart' show action, flow, group, stack;

enum UpdatePhase {
  idle,
  checking,
  current,
  available,
  downloading,
  preparing,
  waiting,
  installing,
  error,
  unavailable,
}

class UpdatePanel extends StatelessWidget {
  const UpdatePanel({
    super.key,
    required this.version,
    required this.channel,
    required this.message,
    required this.automatic,
    required this.phase,
    this.newVersion,
    this.notes,
    this.size,
    this.progress,
    required this.onCheck,
    required this.onInstall,
    required this.onCancel,
    required this.onAutomatic,
    required this.onChannel,
  });

  final String version, channel, message;
  final bool automatic;
  final UpdatePhase phase;
  final String? newVersion, notes;
  final int? size;
  final double? progress;
  final VoidCallback onCheck, onInstall, onCancel;
  final ValueChanged<bool> onAutomatic;
  final ValueChanged<String> onChannel;

  String get status => message.isNotEmpty
      ? message
      : switch (phase) {
          UpdatePhase.idle || UpdatePhase.available => '',
          UpdatePhase.checking => '正在检查更新…',
          UpdatePhase.current => '已是最新版本',
          UpdatePhase.downloading => '正在下载更新…',
          UpdatePhase.preparing => '正在准备安装…',
          UpdatePhase.waiting => '等待任务结束，空闲后将自动安装并重启。',
          UpdatePhase.installing => '正在安装更新，即将重启…',
          UpdatePhase.error => '更新失败，请重新检查。',
          UpdatePhase.unavailable => '此版本不支持自动更新。',
        };

  @override
  Widget build(BuildContext context) {
    final canCheck = switch (phase) {
      UpdatePhase.idle ||
      UpdatePhase.current ||
      UpdatePhase.available ||
      UpdatePhase.error => true,
      _ => false,
    };
    final canCancel =
        phase == UpdatePhase.downloading ||
        phase == UpdatePhase.preparing ||
        phase == UpdatePhase.waiting;
    final fraction = phase == UpdatePhase.downloading
        ? progress?.clamp(0.0, 1.0)
        : null;
    final showRelease =
        newVersion?.isNotEmpty == true &&
        (phase == UpdatePhase.available ||
            canCancel ||
            phase == UpdatePhase.installing);
    return Panel(
      stack([
        flow([
          Text('软件更新', style: heading),
          if (version.isNotEmpty) Text('当前版本 $version', style: caption),
        ]),
        if (phase != UpdatePhase.unavailable) ...[
          SwitchListTile.adaptive(
            title: Text('自动检查更新', style: strong),
            subtitle: Text('发现新版本时提醒，确认后才会下载。', style: caption),
            dense: true,
            contentPadding: EdgeInsets.zero,
            value: automatic,
            onChanged: canCheck ? onAutomatic : null,
          ),
          flow([
            Text('更新渠道', style: strong),
            for (final option in const {
              'stable': '稳定版',
              'preview': '预览版',
            }.entries)
              ChoiceChip(
                label: Text(option.value),
                selected: channel == option.key,
                onSelected: canCheck
                    ? (selected) {
                        if (selected) onChannel(option.key);
                      }
                    : null,
              ),
          ]),
        ],
        if (showRelease)
          flow([
            Text('新版本 $newVersion', style: strong.copyWith(color: sea)),
            if (size != null && size! > 0)
              Text(
                '${(size! / 1000000).toStringAsFixed(1)} MB',
                style: caption,
              ),
          ]),
        if (phase == UpdatePhase.checking ||
            phase == UpdatePhase.downloading ||
            phase == UpdatePhase.preparing ||
            phase == UpdatePhase.installing)
          LinearProgressIndicator(value: fraction, borderRadius: small),
        if (status.isNotEmpty)
          flow([
            Text(
              status,
              style: caption.copyWith(
                color: switch (phase) {
                  UpdatePhase.current => good,
                  UpdatePhase.error => bad,
                  UpdatePhase.waiting => amber,
                  _ => muted,
                },
              ),
            ),
            if (fraction != null)
              Text('${(fraction * 100).floor()}%', style: strong),
          ]),
        if (canCheck || canCancel)
          flow([
            if (phase == UpdatePhase.available && showRelease)
              FilledButton.icon(
                onPressed: onInstall,
                icon: const Icon(Icons.download_rounded),
                label: const Text('下载并在空闲时重启'),
              ),
            if (canCheck) action('检查更新', onCheck, icon: Icons.refresh_rounded),
            if (canCancel) action('取消更新', onCancel, icon: Icons.close_rounded),
          ]),
        if (showRelease && notes?.trim().isNotEmpty == true)
          group('更新日志', [
            SelectableText(notes!.trim(), style: caption),
          ], key: ValueKey(newVersion)),
      ]),
    );
  }
}
