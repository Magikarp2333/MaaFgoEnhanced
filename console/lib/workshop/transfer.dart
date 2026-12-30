import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:material_ui/material_ui.dart';

import '../session.dart';
import '../widgets.dart';
import 'desktop.dart';
import 'fields.dart';
import 'model.dart';
import 'panels.dart';
import 'sequence.dart';

String describeStep(Json doc, int i) {
  final step = doc['actions'][i] as Json;
  final slot = step['svt'];
  final enemy = step['options']?['enemyTarget'],
      target = step['options']?['playerTarget'];
  final focus = enemy is int ? '敌方 #$enemy  ' : '';
  if (swaps(doc, step)) {
    final pair = swapAt(doc, i);
    return pair == null ? '换人 · 待选' : '换人 ${pair[0] + 1} ↔ ${pair[1] % 3 + 4}';
  }
  if (step['type'] == 'skill') {
    return '$focus${slot == null ? '御主' : '${slot + 1} 号位'} · 技能 ${(step['skill'] ?? 0) + 1}${target is int ? ' → ${target + 1}' : ''}';
  }
  if (step['type'] == 'attack') {
    final cards = rows(step['attacks']);
    return focus +
        (cards.isEmpty
            ? '自动出卡'
            : cards
                  .map(
                    (c) =>
                        '${c['svt'] is int ? '${c['svt'] + 1}位' : ''}${cardLabels[cardColor(c)] ?? '指令卡'}',
                  )
                  .join('  ›  '));
  }
  if (step['type'] != 'retire') return '保留动作 · ${step['type']}';
  return '${slot == null ? '' : '${slot + 1} 号位'}退场';
}

List<String> steps(Json doc) => [
  for (final (n, t) in turns(doc).indexed) ...[
    'T${n + 1}    ${[for (var i = t.start; i < t.end + (t.attack ? 1 : 0); i++) describeStep(doc, i)].join('   /   ')}',
    if (t.attack)
      for (final extra in rows(doc['actions'][t.end]['maaExtraTurns']))
        for (final s in steps({...extra, 'team': doc['team']})) '    追加   $s',
  ],
];
Widget planSummary(WorkshopModel m, Json doc) {
  final cat = m.catalog!;
  return stack([
    Text(doc['team']?['name'] ?? '未命名方案', style: heading),
    Text(
      '${turns(doc).length} 回合   ·   COST ${cat.cost(doc).value}   ·   ${cat.byMaster[masterId(doc)]?['name'] ?? '未指定御主礼装'}',
      style: caption,
    ),
    for (final (i, member) in members(doc).indexed)
      Row(
        children: [
          Text('${i + 1}'),
          space,
          Portrait(m.workspace.api, member?['svtId'], size: 38),
          space,
          Expanded(
            child: Text(
              '${isSupport(member) ? '助战  ' : ''}${cat.member(member)}  ${member?['grandSvt'] == true ? '冠位' : ''}',
            ),
          ),
          Expanded(
            child: Text(
              [
                for (int n = 1; n <= 3; n++)
                  if (ceOf(member, n) != null) cat.equip(ceOf(member, n)),
              ].join(' · '),
              style: caption,
            ),
          ),
        ],
      ),
    for (final s in steps(doc)) SelectableText(s),
  ]);
}

Future<Json?> reviewPlan(
  BuildContext context,
  WorkshopModel m,
  Json doc, {
  String title = '核对方案',
  dynamic notes,
  bool merge = false,
}) async {
  if (!doc.containsKey('team') &&
      !doc.containsKey('actions') &&
      !doc.containsKey('maaAdvancedStrategy')) {
    throw const FormatException('不是编队方案');
  }
  checkShape(doc);
  final result = await m.workspace.call('validate', {'data': doc});
  if (!context.mounted) return null;
  return sheet<Json>(
    context,
    title,
    (ctx, _) => stack([
      planSummary(m, doc),
      if (notes != null) reportView(notes),
      if (rows(result['issues']).isNotEmpty)
        group('检查结果 · ${rows(result['issues']).length}', [
          for (final issue in rows(result['issues']))
            Text('${issue['path'] ?? ''}  ${issue['message']}'),
        ], open: result['valid'] != true),
      Text(
        merge ? '应用后可撤销，未涉及的回合与成员保留。' : '导入为独立草稿，可继续调整。保存前会再次检查。',
        style: caption,
      ),
      footer(
        ctx,
        merge ? '应用到当前方案' : '导入工坊',
        merge && result['valid'] != true ? null : () => Navigator.pop(ctx, doc),
      ),
    ]),
    width: 700,
  );
}

Json screenshotTeam(Catalog cat, List<Json> slots, int? master) {
  if (slots.length != 6 ||
      slots.where((s) => s['support'] == true).length > 1) {
    throw const FormatException('请核对六个位置，最多一位助战');
  }
  final Json doc = {
    'team': <String, dynamic>{'name': '截图导入编队'},
    'actions': [],
  };
  for (final (i, s) in slots.indexed) {
    final id = s['servantId'], ce = s['equipId'], friend = s['support'] == true;
    if (id != null && !cat.byId.containsKey(id)) {
      throw FormatException('请重新选择第 ${i + 1} 位从者');
    }
    if (ce != null && cat.byCe[ce]?['recognizable'] != true) {
      throw FormatException('第 ${i + 1} 位礼装缺少识别资源');
    }
    if (id == null && ce != null && !friend) {
      throw FormatException('请补选第 ${i + 1} 位从者，或设为助战');
    }
    setMember(
      doc,
      i,
      id == null && !friend
          ? null
          : {
              'supportType': friend ? 'friend' : 'none',
              'svtId': ?id,
              if (ce != null) 'equip1': {'id': ce},
            },
    );
  }
  if (members(doc).every((s) => s == null)) {
    throw const FormatException('请至少选择一位从者或指定助战礼装');
  }
  if (master != null) {
    if (!cat.byMaster.containsKey(master)) {
      throw const FormatException('请选择有效的御主礼装');
    }
    doc['team']['mysticCode'] = {'mysticCodeId': master};
  }
  return doc;
}

Future<Json?> recognize(
  BuildContext context,
  WorkshopModel m,
  Uint8List bytes,
) async {
  final r = await m.tool('recognize', {'bytes': base64Encode(bytes)});
  if (!context.mounted) return null;
  if (r['kind'] == 'share') {
    return reviewPlan(
      context,
      m,
      r['data'],
      title: '恢复一图流',
      notes: r['warnings'],
    );
  }
  if (r['kind'] == 'chaldea') {
    final id = r['teamId'];
    if (!RegExp(r'^\d+$').hasMatch('$id')) {
      throw const FormatException('无效分享 ID');
    }
    if (!await ask(context, '识别到 Chaldea 分享', '从 Chaldea 获取队伍 #$id？', '联网读取')) {
      return null;
    }
    final v = await m.tool('importSource', {
      'source': 'https://link.chaldea.center/laplace/share?id=$id',
    });
    if (v['teamId'] != id) throw const FormatException('分享编号与图片不一致');
    return context.mounted
        ? reviewPlan(context, m, v['data'], title: '核对分享 #$id')
        : null;
  }
  final slots = rows(r['slots']), cat = m.catalog!;
  int? master = r['mysticCode']?['id'];
  await m.loadDetails();
  if (!context.mounted) return null;
  return panel<Json>(
    context,
    '核对截图识别结果',
    (ctx, update, run) => stack([
      Image.memory(bytes, height: 164, fit: BoxFit.contain),
      if (r['warnings'] != null) reportView(r['warnings']),
      for (final (i, s) in slots.indexed)
        flow([
          Text('${i + 1}', style: strong),
          action(cat.byId[s['servantId']]?['name'] ?? '选择从者', () async {
            final v = await catalogPicker(ctx, m, EntryKind.servant);
            if (v != null && ctx.mounted) {
              update(() => s['servantId'] = v['id']);
            }
          }),
          action(cat.equip(s['equipId']), () async {
            final v = await catalogPicker(ctx, m, EntryKind.equip);
            if (v != null && ctx.mounted) update(() => s['equipId'] = v['id']);
          }),
          if (s['equipId'] != null)
            IconButton(
              tooltip: '清除礼装',
              onPressed: () => update(() => s['equipId'] = null),
              icon: const Icon(Icons.close),
            ),
          FilterChip(
            label: const Text('助战'),
            selected: s['support'] == true,
            onSelected: (v) => update(() {
              for (final slot in slots) {
                slot['support'] = v && slot == s;
              }
            }),
          ),
          TextButton(
            onPressed: () => update(() => s.clear()),
            child: const Text('清空'),
          ),
        ]),
      flow([
        action(cat.byMaster[master]?['name'] ?? '选择御主礼装', () async {
          final v = await catalogPicker(ctx, m, EntryKind.master);
          if (v != null && ctx.mounted) update(() => master = v['id']);
        }),
        TextButton(
          onPressed: () => update(() => master = null),
          child: const Text('清除御主礼装'),
        ),
      ]),
      footer(
        ctx,
        '导入工坊',
        () => run(() async {
          final doc = screenshotTeam(cat, slots, master);
          Navigator.pop(ctx, doc);
        }),
      ),
    ]),
  );
}

/// Same 1200 px, integer-module format as the original workshop decoder.
Future<Uint8List> sharePng(WorkshopModel m, Json packet) async {
  final codes = rows(packet['markers']), cat = m.catalog!, doc = m.document;
  final lines = <String>[];
  for (final line in steps(doc)) {
    var part = '';
    for (final segment in line.split('   /   ')) {
      if (part.length + segment.length > 42 && part.isNotEmpty) {
        lines.add(part);
        part = '      ';
      }
      part += part.trim().isEmpty ? segment : '   /   $segment';
    }
    lines.add(part);
  }
  final footerY = 466 + lines.length * 56;
  final height = footerY + ((codes.length + 1) ~/ 2) * 548 + 42;
  if (height > 16666) throw const FormatException('图片过长，请改用 JSON 导出');
  final recorder = ui.PictureRecorder(), canvas = Canvas(recorder);
  void rect(double x, double y, double w, double h, Color color) =>
      canvas.drawRect(
        Rect.fromLTWH(x, y, w, h),
        Paint()
          ..isAntiAlias = false
          ..color = color,
      );
  void text(
    String value,
    double x,
    double y,
    double size,
    double width, {
    Color color = const Color(0xff183442),
  }) {
    final p = TextPainter(
      text: TextSpan(
        text: value,
        style: TextStyle(
          fontSize: size,
          color: color,
          fontWeight: FontWeight.w600,
          fontFamilyFallback: const [
            'Microsoft YaHei',
            'PingFang SC',
            'Noto Sans CJK SC',
          ],
        ),
      ),
      maxLines: 1,
      ellipsis: '…',
      textDirection: TextDirection.ltr,
    )..layout(maxWidth: width);
    p.paint(canvas, Offset(x, y));
    p.dispose();
  }

  void marker(Json item, int x, int y, int px) {
    final rows = item['matrix'] as List;
    final left = x - rows.length * px ~/ 2, top = y - rows.length * px ~/ 2;
    rect(
      left - 4.0 * px,
      top - 4.0 * px,
      (rows.length + 8.0) * px,
      (rows.length + 8.0) * px,
      Colors.white,
    );
    for (final (r, line) in rows.indexed) {
      for (int c = 0; c < line.length; c++) {
        if (line[c] == '1') {
          rect(
            (left + c * px).toDouble(),
            (top + r * px).toDouble(),
            px.toDouble(),
            px.toDouble(),
            Colors.black,
          );
        }
      }
    }
  }

  rect(0, 0, 1200, height.toDouble(), Colors.white);
  rect(0, 0, 1200, 190, const Color(0xffe0f6f3));
  text(
    'MaaFgo   /   ENHANCED',
    42,
    22,
    22,
    850,
    color: const Color(0xff007f83),
  );
  text(m.title, 40, 61, 39, 908);
  text(
    '${turns(doc).length} 回合     ·     COST ${cat.cost(doc).value}     ·     ${cat.byMaster[masterId(doc)]?['name'] ?? '未指定御主礼装'}',
    42,
    129,
    24,
    898,
  );
  marker(packet['anchor'], 1080, 95, 5);
  for (final (i, member) in members(doc).indexed) {
    final x = 40.0 + i * 188;
    text(
      '${i + 1}   ${isSupport(member)
          ? '助战'
          : i < 3
          ? '前排'
          : '后备'}',
      x,
      208,
      21,
      174,
      color: const Color(0xff007f83),
    );
    final id = member?['svtId'];
    final path = id is int ? m.workspace.api.portrait(id, false) : null;
    if (path != null) {
      final codec = await ui.instantiateImageCodec(
        await File(path).readAsBytes(),
        targetWidth: 106,
      );
      final img = (await codec.getNextFrame()).image;
      canvas.drawImage(img, Offset(x, 248), Paint());
      img.dispose();
      codec.dispose();
    }
    text(cat.member(member), x, 363, 22, 174);
    if (ceOf(member) != null) {
      text(
        cat.equip(ceOf(member)),
        x,
        402,
        19,
        174,
        color: const Color(0xff617489),
      );
    }
  }
  for (final (i, s) in lines.indexed) {
    if (i.isEven) rect(28, 450 + i * 56.0, 1144, 56, const Color(0xffe0f6f3));
    text(s, 44, 460 + i * 56.0, 22, 1104);
  }
  for (final (i, code) in codes.indexed) {
    marker(
      code,
      300 + 600 * (i % 2),
      footerY + 274 + 548 * (i ~/ 2),
      packet['modulePixels'],
    );
  }
  text(
    'MaaFgo Enhanced   ·   在编队工坊中导入原图即可恢复完整方案',
    40,
    height - 42.0,
    20,
    1100,
    color: const Color(0xff617489),
  );
  final pic = recorder.endRecording(), image = await pic.toImage(1200, height);
  final data = await image.toByteData(format: ui.ImageByteFormat.png);
  image.dispose();
  pic.dispose();
  return data!.buffer.asUint8List();
}

String offlinePlan(Json doc) {
  if (doc['team'] is! Json) throw const FormatException('请先在工坊中设置队伍');
  return 'data=G${base64Url.encode(gzip.encode(utf8.encode(jsonEncode(doc)))).replaceAll('=', '')}';
}

Future<Json?> transfer(BuildContext context, WorkshopModel m, String op) async {
  if (op == 'offline') {
    final value = offlinePlan(m.document);
    try {
      await copyText(context, value);
    } catch (_) {
      if (context.mounted) await reportDialog(context, '复制离线方案', value);
    }
  } else if (op == 'original') {
    await writeFile(context, m, 'json', m.original!);
  } else if (op == 'pasteImage') {
    final data = Platform.isMacOS
        ? await MacWorkshop.pasteImage()
        : base64Decode((await m.tool('pasteImage'))['bytes']);
    if (context.mounted) return recognize(context, m, data);
  } else if (op == 'share') {
    final png = await sharePng(m, await m.tool('share', {'data': m.document}));
    if (context.mounted) {
      await sheet<void>(
        context,
        '一图流 · 包含完整方案',
        (ctx, _) => stack([
          if (Platform.isWindows || Platform.isMacOS)
            action('复制图片', () async {
              try {
                if (Platform.isMacOS) {
                  await MacWorkshop.copyImage(png);
                } else {
                  await m.tool('copyImage', {'bytes': base64Encode(png)});
                }
                if (ctx.mounted) toast(ctx, '图片已复制');
              } catch (e) {
                if (ctx.mounted) await reportDialog(ctx, '复制失败', e.toString());
              }
            }, icon: Icons.copy),
          action(
            '保存 PNG',
            () => writeFile(ctx, m, 'png', png),
            icon: Icons.download,
          ),
          Image.memory(png),
        ]),
        width: 800,
      );
    }
  } else if (op == 'saveJson' || op == 'saveBbc') {
    final data = op == 'saveJson'
        ? m.document
        : (await m.exportBbc())['config'];
    if (data == null) throw const FormatException('无法转换当前方案');
    if (context.mounted) {
      await writeFile(context, m, 'json', utf8.encode(pretty(data)));
    }
  } else if (op == 'install') {
    final status = (await m.loadDetails())['supportExtension'];
    if (!context.mounted ||
        !await ask(
          context,
          '助战礼装扩展',
          '已安装 ${status['installed']} 项。请选择本地 ZIP，校验后安装至当前实例。',
          '选择并安装',
        ) ||
        !context.mounted) {
      return null;
    }
    final data = await readFile(context, m, 'zip', mb: 64);
    if (data == null) return null;
    final result = await m.tool('installSupport', {
      'bytes': base64Encode(data),
    });
    await m.reloadCatalog();
    if (context.mounted) await reportDialog(context, '扩展安装结果', result);
  } else {
    final image = op == 'image';
    final data = await readFile(context, m, image ? 'image' : 'json');
    if (data == null || !context.mounted) return null;
    if (image) return recognize(context, m, data);
    final raw = (await m.tool('importJson', {
      'bytes': base64Encode(data),
    }))['data'];
    final doc = op == 'fileBbc'
        ? (await m.workspace.call('import_bbc', {'config': raw}))['data']
        : raw;
    if (doc is! Json) throw const FormatException('请选择方案 JSON');
    if (context.mounted) {
      final result = await reviewPlan(
        context,
        m,
        doc,
        notes: doc['_conversionWarnings'],
      );
      if (result != null) {
        m.pendingOriginal = data;
        if (op == 'fileBbc') m.pendingBbc = raw;
      }
      return result;
    }
  }
  return null;
}
