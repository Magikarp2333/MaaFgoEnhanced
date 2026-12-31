import 'dart:io';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../session.dart';
import '../widgets.dart';
import 'model.dart';
import '../collection.dart';

enum EntryKind { servant, equip, master }

const standardClassLabels = {
  'saber': '剑',
  'archer': '弓',
  'lancer': '枪',
  'rider': '骑',
  'caster': '术',
  'assassin': '杀',
  'berserker': '狂',
};
final standardClassNames = {
  for (final e in standardClassLabels.entries) e.key: '${e.value}阶',
};
const attributeNames = {
  'sky': '天',
  'earth': '地',
  'human': '人',
  'star': '星',
  'beast': '兽',
};

typedef Apply = void Function(void Function(Json) update);

Future<T?> sheet<T>(
  BuildContext context,
  String title,
  Widget Function(BuildContext, StateSetter) body, {
  double width = 530,
}) {
  return showDialog<T>(
    context: context,
    builder: (context) => Dialog(
      backgroundColor: surface,
      insetPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 20),
      child: ConstrainedBox(
        constraints: BoxConstraints(maxWidth: width, maxHeight: 760),
        child: Padding(
          padding: const EdgeInsets.fromLTRB(20, 12, 20, 18),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      title,
                      style: heading,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  const CloseButton(),
                ],
              ),
              const Divider(height: 20),
              Flexible(
                child: SingleChildScrollView(
                  child: StatefulBuilder(builder: body),
                ),
              ),
            ],
          ),
        ),
      ),
    ),
  );
}

Widget footer(
  BuildContext context,
  String label,
  VoidCallback? apply, {
  Widget? extra,
  VoidCallback? onCancel,
}) => Padding(
  padding: const EdgeInsets.only(top: 16),
  child: Wrap(
    alignment: WrapAlignment.end,
    spacing: 8,
    runSpacing: 4,
    children: [
      ?extra,
      TextButton(
        onPressed: onCancel ?? () => Navigator.pop(context),
        child: const Text('取消'),
      ),
      FilledButton(onPressed: apply, child: Text(label)),
    ],
  ),
);

Future<bool> ask(
  BuildContext context,
  String title,
  String detail,
  String label,
) async =>
    await sheet<bool>(
      context,
      title,
      (ctx, _) => Column(
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          Align(alignment: Alignment.centerLeft, child: Text(detail)),
          footer(ctx, label, () => Navigator.pop(ctx, true)),
        ],
      ),
    ) ??
    false;

Future<String?> prompt(
  BuildContext context,
  String title,
  String initial, {
  String? note,
  String label = '确定',
  bool multiline = false,
}) async {
  var value = initial;
  return sheet<String>(
    context,
    title,
    (ctx, update) => Column(
      crossAxisAlignment: CrossAxisAlignment.end,
      children: [
        if (note != null) ...[
          Align(
            alignment: Alignment.centerLeft,
            child: Text(note, style: caption),
          ),
          gap,
        ],
        TextFormField(
          autofocus: true,
          initialValue: initial,
          minLines: multiline ? 7 : 1,
          maxLines: multiline ? 13 : 1,
          onChanged: (v) => update(() => value = v),
          onFieldSubmitted: multiline
              ? null
              : (v) {
                  if (v.trim().isNotEmpty) Navigator.pop(ctx, v.trim());
                },
        ),
        footer(
          ctx,
          label,
          value.trim().isEmpty ? null : () => Navigator.pop(ctx, value.trim()),
        ),
      ],
    ),
    width: multiline ? 720 : 460,
  );
}

Widget chooseField<T extends Object>(
  String label,
  T current,
  Map<T, String> values,
  ValueChanged<T> onChanged,
) {
  return DropdownButtonFormField<T>(
    key: ValueKey((label, current)),
    initialValue: values.containsKey(current) ? current : null,
    decoration: InputDecoration(labelText: label),
    isExpanded: true,
    style: strong,
    items: values.entries
        .map(
          (e) => DropdownMenuItem<T>(
            value: e.key,
            child: Text(e.value, overflow: TextOverflow.ellipsis),
          ),
        )
        .toList(),
    onChanged: (v) {
      if (v != null) onChanged(v);
    },
  );
}

Widget digits(
  String label,
  dynamic initial,
  ValueChanged<int?> onChange, {
  double width = 118,
  int length = 3,
  Key? key,
}) {
  return SizedBox(
    width: width,
    child: TextFormField(
      key: key,
      initialValue: initial?.toString() ?? '',
      keyboardType: TextInputType.number,
      inputFormatters: [
        FilteringTextInputFormatter.digitsOnly,
        LengthLimitingTextInputFormatter(length),
      ],
      decoration: InputDecoration(labelText: label),
      onChanged: (v) => onChange(int.tryParse(v)),
    ),
  );
}

Widget toggle(String label, bool value, ValueChanged<bool> change) =>
    SwitchListTile.adaptive(
      title: Text(label, style: strong),
      dense: true,
      contentPadding: EdgeInsets.zero,
      value: value,
      onChanged: change,
    );

Widget mysticImage(Json? record, {double size = 46}) {
  final fallback = Icon(Icons.checkroom_rounded, size: size * .66, color: sea);
  return SizedBox.square(
    dimension: size,
    child: record?['icon'] == null
        ? fallback
        : Image.file(
            File(record!['icon']),
            fit: BoxFit.contain,
            errorBuilder: (_, _, _) => fallback,
          ),
  );
}

String classOf(Json? record) =>
    record?['className']?.toString().split('(').first ?? '';
Future<Json?> catalogPicker(
  BuildContext context,
  WorkshopModel model,
  EntryKind kind, {
  String? title,
}) => showDialog<Json>(
  context: context,
  builder: (_) => _Picker(model, kind, title),
);

class _Picker extends StatelessWidget {
  const _Picker(this.model, this.kind, this.title);
  final WorkshopModel model;
  final EntryKind kind;
  final String? title;

  @override
  Widget build(BuildContext context) {
    final catalog = model.catalog!;
    return Dialog(
      backgroundColor: surface,
      insetPadding: const EdgeInsets.all(12),
      child: Container(
        constraints: const BoxConstraints(maxWidth: 956, maxHeight: 760),
        padding: const EdgeInsets.all(16),
        child: Column(
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    title ??
                        switch (kind) {
                          EntryKind.servant => '选择从者',
                          EntryKind.equip => '选择概念礼装',
                          EntryKind.master => '选择御主礼装',
                        },
                    style: heading,
                  ),
                ),
                const CloseButton(),
              ],
            ),
            const SizedBox(height: 8),
            Expanded(
              child: CollectionBrowser(
                model: model,
                kind: kind,
                mode: CollectionMode.picker,
                records: switch (kind) {
                  EntryKind.servant => catalog.servants,
                  EntryKind.equip => catalog.equips,
                  EntryKind.master => catalog.masters,
                },
                onSelect: (row) => Navigator.pop(context, row),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
