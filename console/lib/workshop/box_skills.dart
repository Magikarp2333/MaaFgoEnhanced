import 'dart:io';

import 'package:material_ui/material_ui.dart';

import '../session.dart';
import '../widgets.dart';
import 'model.dart';

/// BOX overrides are atomic per skill group. Unobserved levels must never be
/// converted to zero, which means the skill is known to be locked.
typedef SkillEdit = ({List<int>? levels, bool valid, bool restore});

class BoxSkills extends StatefulWidget {
  const BoxSkills(
    this.catalog,
    this.row,
    this.field,
    this.onChanged, {
    super.key,
  });
  final Catalog? catalog;
  final Json row;
  final String field;
  final ValueChanged<SkillEdit> onChanged;

  @override
  State<BoxSkills> createState() => _BoxSkillsState();
}

class _BoxSkillsState extends State<BoxSkills> {
  bool get append => widget.field == 'appendLvs';
  int get count => append ? 5 : 3;
  bool get manual =>
      (widget.row['manual'] as List? ?? []).contains(widget.field);
  late final List<String> original = List.generate(
    count,
    (i) =>
        (widget.row['values'][widget.field] as List?)
            ?.elementAtOrNull(i)
            ?.toString() ??
        '',
  );
  late final cells = [
    for (final value in original) TextEditingController(text: value),
  ];
  bool restore = false;
  int? badPaste;

  @override
  void dispose() {
    for (final c in cells) {
      c.dispose();
    }
    super.dispose();
  }

  Json? skill(int index) {
    final id = widget.row['id'];
    if (append) {
      return rows(widget.catalog?.byId[id]?['appendSkills'])
          .where((s) => s['num'] == index + 1)
          .firstOrNull;
    }
    return widget.catalog?.skill({
      'svtId': id,
      'skillIds': widget.row['skillIds'],
    }, index);
  }

  bool get changed =>
      cells.indexed.any((e) => e.$2.text.trim() != original[e.$1]);

  String? error(int i) {
    if (!changed) return null;
    final text = cells[i].text.trim();
    if (text.isEmpty) return '待填';
    if (!RegExp(r'^(?:[0-9]|10)$').hasMatch(text)) return '0–10';
    return null;
  }

  void notify() {
    final valid = restore || !cells.indexed.any((e) => error(e.$1) != null);
    widget.onChanged((
      restore: restore,
      valid: valid,
      levels: valid && !restore && changed
          ? [for (final c in cells) int.parse(c.text.trim())]
          : null,
    ));
  }

  void change(int index, String text) {
    final parts = text.trim().split(RegExp(r'\s*[/／,，]\s*|\s+'));
    setState(() {
      if (parts.length == count) {
        for (final (i, level) in parts.indexed) {
          cells[i].text = level;
        }
        badPaste = null;
      } else if (parts.length > 1) {
        badPaste = index;
      } else if (badPaste == index) {
        badPaste = null;
      }
    });
    notify();
  }

  Widget cell(int i) {
    final record = skill(i);
    final icon = record?['icon'];
    final label = '${append ? '追加' : '技能'} ${i + 1}';
    return Tooltip(
      message: record?['name'] ?? label,
      child: SizedBox(
        width: 76,
        child: Column(
          children: [
            if (icon is String)
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: Image.file(
                  File(icon),
                  width: 32,
                  height: 32,
                  errorBuilder: (_, _, _) => const SizedBox.shrink(),
                ),
              ),
            TextField(
              key: ValueKey('${widget.field}-$i'),
              controller: cells[i],
              keyboardType: TextInputType.number,
              textAlign: TextAlign.center,
              onTap: () => cells[i].selection = TextSelection(
                baseOffset: 0,
                extentOffset: cells[i].text.length,
              ),
              decoration: InputDecoration(
                floatingLabelBehavior: FloatingLabelBehavior.always,
                labelText: label,
                hintText: '未知',
                errorText: error(i),
                contentPadding: const EdgeInsets.symmetric(
                  horizontal: 8,
                  vertical: 13,
                ),
              ),
              onChanged: (v) => change(i, v),
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final title = append ? '追加技能' : '技能';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Wrap(
          crossAxisAlignment: WrapCrossAlignment.center,
          spacing: 6,
          children: [
            Text(title, style: strong),
            if (changed && !restore)
              TextButton(
                onPressed: () {
                  setState(() {
                    for (final (i, c) in cells.indexed) {
                      c.text = original[i];
                    }
                    badPaste = null;
                  });
                  notify();
                },
                child: const Text('还原本组'),
              ),
            if (manual)
              TextButton(
                onPressed: () {
                  setState(() => restore = !restore);
                  notify();
                },
                child: Text(restore ? '撤销' : '恢复识别'),
              ),
          ],
        ),
        if (restore)
          Text('$title · 将恢复自动识别', style: caption)
        else ...[
          const SizedBox(height: 10),
          Wrap(
            spacing: 8,
            runSpacing: 14,
            children: [for (int i = 0; i < count; i++) cell(i)],
          ),
          if (badPaste != null)
            Text('请一次粘贴 $count 个等级，或逐格填写。', style: caption.copyWith(color: bad))
          else if (changed && cells.any((c) => c.text.trim().isEmpty))
            Text(
              '手动修正需填完 $count 格。还原本组可保留原记录。',
              style: caption.copyWith(color: bad),
            ),
        ],
      ],
    );
  }
}
