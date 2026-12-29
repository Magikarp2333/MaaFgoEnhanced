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

class RunTile extends StatelessWidget {
  const RunTile(this.item, {super.key});
  final Json item;
  @override
  Widget build(BuildContext context) {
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
      tap: () => showDialog<void>(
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
              if (item['requested'] != null)
                Text('已完成  ${item['completed'] ?? '—'} / ${item['requested']}'),
              if (item['stopReason'] != null)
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
  const FilterField(this.hint, this.onChanged, {super.key});
  final String hint;
  final ValueChanged<String> onChanged;
  @override
  Widget build(BuildContext context) => TextField(
    onChanged: onChanged,
    decoration: InputDecoration(
      prefixIcon: const Icon(Icons.search_rounded),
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
