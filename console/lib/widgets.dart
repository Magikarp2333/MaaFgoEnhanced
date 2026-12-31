import 'dart:io';

import 'package:material_ui/material_ui.dart';

import 'session.dart';
import 'tasks.dart';

final darkMode = ValueNotifier<bool>(false);
Color get surface => darkMode.value ? const Color(0xff1b2937) : Colors.white;
Color get ink =>
    darkMode.value ? const Color(0xffe3ecf6) : const Color(0xff192d42);
Color get muted =>
    darkMode.value ? const Color(0xffabc0d4) : const Color(0xff617489);
Color get edge =>
    darkMode.value ? const Color(0xff334557) : const Color(0xffe1e9f0);
Color get sea =>
    darkMode.value ? const Color(0xff67d8cd) : const Color(0xff007f83);
Color get foam =>
    darkMode.value ? const Color(0xff183f45) : const Color(0xffe0f6f3);
Color get sky =>
    darkMode.value ? const Color(0xff101c28) : const Color(0xfff4f7fb);
Color get good =>
    darkMode.value ? const Color(0xff62d7b4) : const Color(0xff128463);
Color get bad =>
    darkMode.value ? const Color(0xffff9191) : const Color(0xffbf464a);
Color get amber =>
    darkMode.value ? const Color(0xffffc078) : const Color(0xffa76013);
const fonts = [
  'Microsoft YaHei UI',
  'PingFang SC',
  'Noto Sans CJK SC',
  'sans-serif',
];
TextStyle get heading =>
    TextStyle(fontSize: 18, fontWeight: FontWeight.w700, color: ink);
TextStyle get caption => TextStyle(fontSize: 13, color: muted);
TextStyle get strong => TextStyle(
  fontFamilyFallback: fonts,
  fontSize: 14,
  fontWeight: FontWeight.w600,
  color: ink,
);
const gap = SizedBox(height: 16), space = SizedBox(width: 10);
const radius = BorderRadius.all(Radius.circular(16));
const small = BorderRadius.all(Radius.circular(10));

ThemeData consoleTheme() => ThemeData(
  colorScheme:
      ColorScheme.fromSeed(
        seedColor: sea,
        brightness: darkMode.value ? Brightness.dark : Brightness.light,
      ).copyWith(
        primary: sea,
        onPrimary: darkMode.value ? sky : Colors.white,
        surface: surface,
        onSurface: ink,
        outlineVariant: edge,
        secondaryContainer: foam,
        onSecondaryContainer: sea,
      ),
  scaffoldBackgroundColor: sky,
  fontFamilyFallback: fonts,
  splashFactory: NoSplash.splashFactory,
  dividerColor: edge,
  iconTheme: IconThemeData(size: 20, color: muted),
  tooltipTheme: const TooltipThemeData(
    waitDuration: Duration(milliseconds: 380),
  ),
  filledButtonTheme: FilledButtonThemeData(
    style: FilledButton.styleFrom(
      shape: const RoundedRectangleBorder(borderRadius: small),
      minimumSize: const Size(80, 46),
      textStyle: const TextStyle(
        fontFamilyFallback: fonts,
        fontSize: 15,
        fontWeight: FontWeight.w600,
      ),
    ),
  ),
  inputDecorationTheme: InputDecorationThemeData(
    filled: true,
    fillColor: surface,
    isDense: true,
    contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 15),
    border: const OutlineInputBorder(borderRadius: small),
    enabledBorder: OutlineInputBorder(
      borderRadius: small,
      borderSide: BorderSide(color: edge),
    ),
    focusedBorder: OutlineInputBorder(
      borderRadius: small,
      borderSide: BorderSide(color: sea, width: 1.4),
    ),
    hintStyle: caption,
  ),
);

class Panel extends StatelessWidget {
  const Panel(this.child, {super.key, this.padding = 20});
  final Widget child;
  final double padding;
  @override
  Widget build(BuildContext context) => Container(
    width: double.infinity,
    padding: EdgeInsets.all(padding),
    decoration: BoxDecoration(
      color: surface,
      borderRadius: radius,
      border: Border.all(color: edge),
      boxShadow: const [
        BoxShadow(
          color: Color(0x050c3c55),
          blurRadius: 12,
          offset: Offset(0, 3),
        ),
      ],
    ),
    child: Material(type: MaterialType.transparency, child: child),
  );
}

class Tile extends StatelessWidget {
  const Tile({
    required this.child,
    super.key,
    required this.tap,
    this.selected = false,
    this.border = false,
    this.padding = 12,
    this.color,
  });
  final Widget child;
  final VoidCallback? tap;
  final bool selected, border;
  final double padding;
  final Color? color;
  @override
  Widget build(BuildContext context) => Semantics(
    button: true,
    selected: selected,
    enabled: tap != null,
    child: Material(
      color: color ?? (selected ? foam : Colors.transparent),
      shape: RoundedRectangleBorder(
        borderRadius: small,
        side: border
            ? BorderSide(
                color: selected ? sea : edge,
                width: selected ? 1.4 : 1,
              )
            : BorderSide.none,
      ),
      child: InkWell(
        onTap: tap,
        borderRadius: small,
        hoverColor: sea.withValues(alpha: .055),
        child: Padding(padding: EdgeInsets.all(padding), child: child),
      ),
    ),
  );
}

class Pill extends StatelessWidget {
  const Pill(this.label, {super.key, this._color, this.dot = false});
  final String label;
  final Color? _color;
  Color get color => _color ?? good;
  final bool dot;
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 4),
    decoration: BoxDecoration(
      color: Color.alphaBlend(color.withValues(alpha: .1), surface),
      borderRadius: BorderRadius.circular(20),
    ),
    child: Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        if (dot) ...[
          Icon(Icons.circle, size: 7, color: color),
          const SizedBox(width: 5),
        ],
        Text(
          label,
          style: TextStyle(
            fontSize: 12,
            fontWeight: FontWeight.w600,
            color: color,
          ),
        ),
      ],
    ),
  );
}

class Portrait extends StatelessWidget {
  const Portrait(
    this.api,
    this.id, {
    super.key,
    this.size = 38,
    this.equip = false,
  });
  final Gateway api;
  final int? id;
  final double size;
  final bool equip;
  @override
  Widget build(BuildContext context) {
    final path = id == null ? null : api.portrait(id!, equip);
    final fallback = ColoredBox(
      color: sky,
      child: Icon(
        equip ? Icons.photo_outlined : Icons.person_outline,
        size: size * .6,
      ),
    );
    return SizedBox.square(
      dimension: size,
      child: ClipRRect(
        borderRadius: BorderRadius.circular(7),
        child: path == null
            ? fallback
            : Image.file(
                File(path),
                fit: BoxFit.cover,
                cacheWidth: (size * 2).ceil(),
                errorBuilder: (_, _, _) => fallback,
              ),
      ),
    );
  }
}

class Faces extends StatelessWidget {
  const Faces(this.api, this.project, {super.key});
  final Gateway api;
  final Json project;
  @override
  Widget build(BuildContext context) {
    final ids = (project['servants'] as List? ?? [])
        .whereType<int>()
        .take(3)
        .toList();
    if (ids.isEmpty) return Icon(Icons.description_outlined, color: sea);
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        for (final id in ids)
          Padding(
            padding: const EdgeInsets.only(right: 3),
            child: Portrait(api, id, size: 32),
          ),
      ],
    );
  }
}

String clockText(dynamic seconds) {
  if (seconds is! num) return '时间未知';
  final d = DateTime.fromMillisecondsSinceEpoch((seconds * 1000).round());
  String two(int n) => n.toString().padLeft(2, '0');
  return '${two(d.month)}/${two(d.day)}  ${two(d.hour)}:${two(d.minute)}';
}

String elapsed(Json data) {
  final begin = data['startedAt'], end = data['endedAt'];
  if (begin is! num || end is! num || end < begin) return '';
  final s = (end - begin).round();
  return s >= 60 ? '${s ~/ 60} 分 ${s % 60} 秒' : '$s 秒';
}

/// A pause file only requests a pause. The runner acknowledges it in the
/// battle loop or between project steps. Neither receipt survives a run change.
class LiveRun {
  LiveRun(Workspace w, {this.refreshedAt, bool offline = false})
    : device = w.device,
      data =
          w.progress['runId'] == w.device['runId'] &&
              (w.progress['instance'] == null ||
                  w.progress['instance'] == w.alias)
          ? w.progress
          : const {},
      stale =
          offline ||
          refreshedAt != null &&
              DateTime.now().difference(refreshedAt) >
                  const Duration(seconds: 12);

  final Json device, data;
  final DateTime? refreshedAt;
  final bool stale;

  bool get ending =>
      device['status'] == 'stopping' ||
      device['cleanupPending'] == true ||
      data['status'] == 'stopping' ||
      data['cleanupPending'] == true ||
      const {'completed', 'failed', 'stopped'}.contains(data['status']);
  bool get unavailable => stale || device['runId'] == null || data.isEmpty;
  bool get requested => data['pauseRequested'] == true;
  bool get acknowledged =>
      data['progress']?['paused'] == true ||
      data['progress']?['stepPaused'] == true;
  bool get canPause => !const {'formation', 'inventory'}.contains(data['kind']);
  bool get resuming => !requested && acknowledged;
  String get button => requested
      ? acknowledged
            ? '继续'
            : '撤回暂停请求'
      : '暂停';
  String get label {
    if (ending) return '正在结束任务';
    if (unavailable) return stale ? '状态已过期' : '正在核对任务状态';
    if (requested) return acknowledged ? '已暂停' : '等待安全暂停点';
    if (resuming) return '正在继续任务';
    if (device['status'] == 'running' && data['kind'] == 'battle') {
      return '正在战斗';
    }
    return stateOf(device);
  }

  String get refreshNote {
    final time = refreshedAt;
    if (time == null) return '尚未取得本次任务的状态，请等待刷新';
    return '最后刷新 ${clockText(time.millisecondsSinceEpoch / 1000)}:${time.second.toString().padLeft(2, '0')} · 请等待最新回执';
  }
}

/// A run list flattens progress, while status and history details nest it.
class StormProgress extends StatelessWidget {
  const StormProgress(this.run, {this.compact = false, super.key});
  final Json run;
  final bool compact;

  static const reasons = {
    'storm_depleted': '风暴罐已用完，商店已售罄',
    'storm_limit': '已达到本批风暴罐兑换上限',
    'storm_prisms_low': '绿方块不足，已停止兑换',
    'storm_ap_low': 'AP 不足，已停止兑换',
    'storm_check_failed': '风暴罐核验失败，请核对库存和商店余量',
    'storm_exchange_unconfirmed': '兑换结果待核实',
  };

  static bool applies(Json run) {
    final Json p = run['progress'] ?? run;
    return run.containsKey('stormPodExchange') ||
        p.containsKey('stormPodsBought') ||
        p.containsKey('stormPending') ||
        reasons.containsKey(p['stopReason'] ?? run['stopReason']);
  }

  @override
  Widget build(BuildContext context) {
    final Json p = run['progress'] ?? run;
    final done = p['completed'] ?? run['completed'] ?? '—';
    final limit = run['stormPodExchange'];
    final reason = p['stopReason'] ?? run['stopReason'];
    final pending = p['stormPending'] ?? 0;
    String stock(String field) => p[field] == null ? '未知' : '${p[field]} 个';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          '自动清罐 · 已完成 $done 场 · 上限 ${run['requested'] ?? '—'} 场',
          style: compact ? caption : strong,
        ),
        if (!compact) ...[
          Text(
            '已确认兑换 ${p['stormPodsBought'] ?? '—'} 个'
            '${limit == null ? '' : '（上限 $limit 个）'} · 已消耗 ${p['manaPrismsSpent'] ?? '—'} 绿方块',
            style: caption,
          ),
          Text(
            '风暴罐库存 ${stock('stormPodsRemaining')} · 商店余量 ${stock('stormShopRemaining')}',
            style: caption,
          ),
        ],
        if (pending > 0 || reason == 'storm_exchange_unconfirmed')
          Text(
            '${pending > 0 ? '$pending 个风暴罐' : ''}兑换结果待核实，请勿重试。请核对库存和绿方块余额。',
            style: strong.copyWith(color: bad),
          )
        else if (reason != null)
          Text('停止原因  ${reasons[reason] ?? reason}', style: caption),
      ],
    );
  }
}

class RunTile extends StatelessWidget {
  const RunTile(this.item, {this.onOpen, super.key});
  final Json item;
  final VoidCallback? onOpen;
  @override
  Widget build(BuildContext context) {
    final storm = StormProgress.applies(item);
    final ok = item['status'] == 'completed',
        failed = item['status'] == 'failed';
    final color = ok
        ? good
        : failed
        ? bad
        : amber;
    final info = [
      clockText(item['startedAt']),
      if (elapsed(item) != '') elapsed(item),
    ].join('   ·   ');
    return Tile(
      padding: 8,
      tap:
          onOpen ??
          () => showDialog<void>(
            context: context,
            builder: (context) => AlertDialog(
              title: Text(kindName(item['kind'])),
              scrollable: true,
              content: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(titleOf(item), style: strong),
                  gap,
                  Pill(labelOf(item['status']), color: color),
                  gap,
                  Text(info),
                  if (storm)
                    StormProgress(item)
                  else if (item['requested'] != null)
                    Text(
                      '已完成  ${item['completed'] ?? '—'} / ${item['requested']}',
                    ),
                  if (!storm && item['stopReason'] != null)
                    Text('停止原因  ${item['stopReason']}'),
                  const Divider(height: 28),
                  Text('运行编号', style: caption),
                  SelectableText(item['runId'] ?? '—'),
                ],
              ),
              actions: [
                TextButton(
                  onPressed: () => Navigator.pop(context),
                  child: const Text('关闭'),
                ),
              ],
            ),
          ),
      child: Row(
        children: [
          Container(
            width: 36,
            height: 36,
            decoration: BoxDecoration(
              color: color.withValues(alpha: .09),
              shape: BoxShape.circle,
            ),
            child: Icon(
              ok
                  ? Icons.check_rounded
                  : failed
                  ? Icons.priority_high_rounded
                  : Icons.schedule_rounded,
              color: color,
              size: 21,
            ),
          ),
          space,
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  titleOf(item),
                  style: strong,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
                const SizedBox(height: 5),
                Text(
                  info,
                  style: caption.copyWith(fontSize: 12),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
                if (storm) StormProgress(item, compact: true),
              ],
            ),
          ),
          space,
          Text(
            labelOf(item['status']),
            style: caption.copyWith(color: color, fontWeight: FontWeight.w600),
          ),
        ],
      ),
    );
  }
}

class Blank extends StatelessWidget {
  const Blank(this.text, {super.key, this.icon = Icons.inbox_outlined});
  final String text;
  final IconData icon;
  @override
  Widget build(BuildContext context) => Center(
    child: Padding(
      padding: const EdgeInsets.symmetric(vertical: 38, horizontal: 12),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 32, color: muted),
          gap,
          Text(text, style: caption, textAlign: TextAlign.center),
        ],
      ),
    ),
  );
}

class FilterField extends StatelessWidget {
  const FilterField(
    this.hint,
    this.onChanged, {
    this.controller,
    this.onClear,
    super.key,
  });
  final String hint;
  final ValueChanged<String> onChanged;
  final TextEditingController? controller;
  final VoidCallback? onClear;
  @override
  Widget build(BuildContext context) => TextField(
    controller: controller,
    onChanged: onChanged,
    decoration: InputDecoration(
      prefixIcon: const Icon(Icons.search_rounded),
      suffixIcon: onClear == null
          ? null
          : IconButton(
              tooltip: '清除筛选',
              onPressed: onClear,
              icon: const Icon(Icons.clear),
            ),
      hintText: hint,
    ),
  );
}

void toast(BuildContext context, String text) {
  ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(
      SnackBar(content: Text(text), behavior: SnackBarBehavior.floating),
    );
}
