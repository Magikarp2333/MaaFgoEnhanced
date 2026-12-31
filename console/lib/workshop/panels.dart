import 'dart:convert';
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:path/path.dart' as p;
import 'package:material_ui/material_ui.dart';

import '../session.dart';
import '../tasks.dart';
import '../widgets.dart';
import 'desktop.dart';
import 'fields.dart';
import 'model.dart';

typedef Run = Future<void> Function(Future<void> Function());
typedef Draw = Widget Function(BuildContext, StateSetter, Run);

/// Keep failures, retry controls and progress inside the active dialog.
Future<T?> panel<T>(
  BuildContext context,
  String title,
  Draw draw, {
  double width = 770,
}) {
  var pending = false, error = '';
  return sheet<T>(context, title, (ctx, update) {
    Future<void> run(Future<void> Function() action) async {
      if (pending) return;
      update(() {
        pending = true;
        error = '';
      });
      try {
        await action();
      } catch (e) {
        error = message(e);
      } finally {
        if (ctx.mounted) update(() => pending = false);
      }
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (pending) const LinearProgressIndicator(),
        if (error.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: SelectableText(error, style: TextStyle(color: bad)),
          ),
        AbsorbPointer(absorbing: pending, child: draw(ctx, update, run)),
      ],
    );
  }, width: width);
}

Widget line(
  String label,
  dynamic value,
  ValueChanged<String> onChange, {
  int lines = 1,
  Key? key,
}) => TextFormField(
  key: key,
  initialValue: value?.toString() ?? '',
  decoration: InputDecoration(labelText: label),
  minLines: lines,
  maxLines: lines == 1 ? 1 : lines + 3,
  onChanged: onChange,
);
Widget stack(List<Widget> children) => Column(
  crossAxisAlignment: CrossAxisAlignment.stretch,
  spacing: 12,
  children: children,
);
Widget flow(List<Widget> children) => Wrap(
  spacing: 8,
  runSpacing: 8,
  crossAxisAlignment: WrapCrossAlignment.center,
  children: children,
);
Widget action(String title, VoidCallback? onTap, {IconData? icon}) =>
    icon == null
    ? OutlinedButton(onPressed: onTap, child: Text(title))
    : OutlinedButton.icon(
        onPressed: onTap,
        icon: Icon(icon, size: 18),
        label: Text(title),
      );
Widget group(
  String title,
  List<Widget> content, {
  bool open = false,
  String? note,
  Key? key,
}) => ExpansionTile(
  key: key,
  initiallyExpanded: open,
  tilePadding: EdgeInsets.zero,
  childrenPadding: const EdgeInsets.only(bottom: 12),
  title: Text(title, style: strong),
  subtitle: note == null ? null : Text(note, style: caption),
  children: [stack(content)],
);
List<int> numbers(String value) => value.trim().isEmpty
    ? []
    : value.trim().split(RegExp(r'[,，\s]+')).map(int.parse).toList();
Future<void> copyText(BuildContext context, String value) async {
  await Clipboard.setData(ClipboardData(text: value));
  if (context.mounted) toast(context, '已复制到剪贴板');
}

Future<File?> pickFile(
  BuildContext context,
  WorkshopModel m,
  String kind, {
  String? save,
}) async {
  final api = m.workspace.api;
  if (api is LocalSession) {
    try {
      final name = save?.replaceAll(RegExp(r'[<>:"/\\|?*\x00-\x1f]'), '_');
      final path = Platform.isMacOS
          ? await MacWorkshop.pickFile(kind, save: name)
          : await api.pickFile(kind, save: name);
      return path == null ? null : File(path);
    } on FormatException {
      /* Offer manual entry if the native picker is unavailable. */
    }
  }
  if (!context.mounted) return null;
  final path = await prompt(
    context,
    save == null ? '选择文件' : '保存文件',
    save ?? '',
    note: '输入本机文件的完整路径',
  );
  if (path == null) return null;
  final file = File(path.replaceAll('"', ''));
  if (save != null &&
      await file.exists() &&
      (!context.mounted || !await ask(context, '覆盖文件？', path, '确认覆盖'))) {
    return null;
  }
  return file;
}

Future<Uint8List?> readFile(
  BuildContext context,
  WorkshopModel m,
  String kind, {
  int mb = 16,
}) async {
  final file = await pickFile(context, m, kind);
  if (file == null) return null;
  if (await file.length() > mb * 1024 * 1024) {
    throw FormatException('文件超过 $mb MB');
  }
  return file.readAsBytes();
}

Future<void> writeFile(
  BuildContext context,
  WorkshopModel m,
  String kind,
  List<int> bytes, {
  String? suggestedName,
}) async {
  final file = await pickFile(
    context,
    m,
    kind,
    save: suggestedName ?? '${m.title}.$kind',
  );
  if (file == null) return;
  if (!file.path.toLowerCase().endsWith('.$kind')) {
    throw FormatException('请选择 .$kind 文件');
  }
  final root = m.workspace.device['projectRoot'];
  if (root is String) {
    final base = await Directory(root).resolveSymbolicLinks();
    final target = await file.exists()
        ? await file.resolveSymbolicLinks()
        : p.join(
            await file.parent.resolveSymbolicLinks(),
            p.basename(file.path),
          );
    if (p.isWithin(p.join(base, 'config'), target)) {
      throw const FormatException('请选择配置目录之外的位置导出。更新工坊方案请使用“保存”，以保留版本检查和备份。');
    }
  }
  await file.writeAsBytes(bytes, flush: true);
  if (context.mounted) toast(context, '已保存至 ${file.path}');
}

const labels = {
  'servants': '从者',
  'equips': '概念礼装',
  'mysticCodes': '御主礼装',
  'lv': '等级',
  'level': '等级',
  'limitCount': '再临',
  'tdLv': '宝具等级',
  'skillLvs': '技能',
  'appendLvs': '追加技能',
  'atkFou': '攻击芙芙',
  'hpFou': '生命芙芙',
  'limitBreak': '满破',
  'skills': '技能',
  'warnings': '提醒',
  'errors': '错误',
  'summary': '摘要',
  'details': '明细',
  'status': '状态',
  'source': '来源',
  'name': '名称',
  'count': '数量',
  'missing': '缺失',
  'available': '可用',
  'complete': '完整',
  'manual': '手动修正',
  'total': '总计',
  'reason': '原因',
  'targets': '目标',
  'required': '必需',
  'updatedAt': '更新时间',
  'items': '物品',
  'drops': '掉落',
  'cost': '费用',
  'turns': '回合数',
  'region': '区服',
  'slot': '位置',
  'description': '说明',
  'rarity': '星级',
  'message': '提示',
  'policy': '资源额度',
  'templates': '模板',
  'recovery': '异常恢复',
  'account': '账号',
  'changes': '变化',
  'blockers': '阻止原因',
  'valid': '校验通过',
  'remaining': '剩余',
  'questId': '关卡 ID',
  'phase': '阶段',
  'mode': '模式',
  'fields': '字段',
  'unknown': '未知',
  'enabled': '启用',
  'observed': '已识别',
  'values': '当前值',
  'training': '练度',
  'score': '评分',
  'refills': '补充 AP',
  'refillReserves': '保留苹果',
  'stormPodExchange': '风暴罐兑换上限',
  'stormPodsBought': '已确认兑换风暴罐',
  'manaPrismsSpent': '已消耗绿方块',
  'stormPodsRemaining': '风暴罐库存',
  'stormShopRemaining': '商店余量',
  'stormPending': '待核实的兑换数量',
  'maxManaPrisms': '绿方块消耗上限',
  'stormPodsRequired': '本批风暴罐用量',
  'maxStormPods': '风暴罐消耗上限',
  'apRequired': '本批 AP 上限',
  'grandBondForecast': '本批冠位羁绊预估',
  'unknownCapSlots': '距满绊点数未知的位置',
  'frontSupportPercent': '前排助战加成百分比',
  'firstEffective': '首场有效羁绊',
  'firstRun': '首场羁绊',
  'bondBase': '基础羁绊',
  'runs': '场次',
  'gross': '总羁绊',
  'effective': '有效羁绊',
  'overflow': '溢出羁绊',
  'flameLimits': '位置上限',
  'flames': '梦火目标',
  'seals': '令咒',
  'gold': '金苹果',
  'silver': '银苹果',
  'blue': '蓝苹果',
  'copper': '铜苹果',
  'colorful': '圣晶石',
};
String pretty(dynamic value) =>
    const JsonEncoder.withIndent('  ').convert(value);
Widget reportView(dynamic value, {int level = 0}) {
  if (value is List && value.every((v) => v is! Map && v is! List)) {
    return SelectableText(value.isEmpty ? '暂无记录' : value.join('  ·  '));
  }
  if (value is! Map && value is! List) {
    return SelectableText(
      value == true
          ? '是'
          : value == false
          ? '否'
          : '${value ?? '—'}',
    );
  }
  final data = value is List ? value.asMap() : value as Map;
  if (data.isEmpty) return Text('暂无记录', style: caption);
  return Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      for (final e in data.entries)
        if (e.value is Map || e.value is List)
          ExpansionTile(
            tilePadding: EdgeInsets.zero,
            childrenPadding: const EdgeInsets.only(left: 12),
            title: Text(
              '${labels[e.key] ?? (e.key is int ? '第 ${e.key + 1} 项' : e.key)}  ·  ${e.value.length}',
              style: strong,
            ),
            children: [
              Builder(builder: (_) => reportView(e.value, level: level + 1)),
            ],
          )
        else
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 4),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(
                  flex: 2,
                  child: Text(labels[e.key] ?? '${e.key}', style: caption),
                ),
                Expanded(flex: 3, child: reportView(e.value)),
              ],
            ),
          ),
    ],
  );
}

Future<void> reportDialog(BuildContext context, String title, dynamic data) =>
    sheet<void>(context, title, (_, _) => reportView(data), width: 740);
