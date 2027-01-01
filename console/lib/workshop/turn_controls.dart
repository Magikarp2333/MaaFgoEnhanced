import 'dart:io';

import 'package:material_ui/material_ui.dart';

import '../session.dart';
import '../widgets.dart';
import 'fields.dart';
import 'model.dart';
import 'sequence.dart';

Map<int, Color> get cardInk => {
  0: darkMode.value ? const Color(0xffd5aafa) : const Color(0xff7948a3),
  1: darkMode.value ? const Color(0xff89bfff) : const Color(0xff2463ad),
  2: darkMode.value ? const Color(0xffff9c99) : const Color(0xffad383b),
  3: good,
  -1: muted,
};

String actorLabel(Catalog cat, Actor actor, int pos) =>
    '${pos + 1} · ${cat.member(actor.member)}${isSupport(actor.member) ? '（助战）' : ''}';

/// The slot is its current position. The binding stays with the original
/// participant, even when an identical borrowed servant is present.
Widget actorChoices(
  WorkshopModel model,
  List<Actor?> actors,
  Iterable<int> slots,
  int selected,
  ValueChanged<int> pick,
  String role,
) {
  final cat = model.catalog!;
  return Row(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      for (final index in slots) ...[
        if (index != slots.first) const SizedBox(width: 6),
        Expanded(
          child: Builder(
            builder: (_) {
              final actor = actors[index]!;
              final label = actorLabel(cat, actor, index);
              return Tooltip(
                message: label,
                child: Tile(
                  key: ValueKey('$role-$index'),
                  tap: () => pick(index),
                  selected: selected == index,
                  border: true,
                  padding: 6,
                  child: Column(
                    children: [
                      Portrait(model.workspace.api, actor.id, size: 42),
                      const SizedBox(height: 4),
                      Text(
                        '${index + 1} 号位${isSupport(actor.member) ? ' · 助战' : ''}',
                        style: caption.copyWith(color: sea),
                        textAlign: TextAlign.center,
                      ),
                      Text(
                        cat.member(actor.member),
                        style: strong,
                        textAlign: TextAlign.center,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ],
                  ),
                ),
              );
            },
          ),
        ),
      ],
    ],
  );
}

/// Show the party immediately before this turn's attack, after any swaps.
class TurnPad extends StatelessWidget {
  const TurnPad(
    this.model,
    this.actors,
    this.master,
    this.used,
    this.onSkill,
    this.onNp, {
    super.key,
  });
  final WorkshopModel model;
  final List<Actor?> actors;
  final int? master;
  final Set<(int, int)> used;
  final void Function(int, int) onSkill;
  final ValueChanged<int>? onNp;

  Widget skillButton(int owner, int number, Json? info) {
    final swap = owner < 0 && number == 2 && swapCodes.contains(master);
    final slot = owner < 0 ? -1 : actors[owner]!.slot;
    final added = used.contains((slot, number));
    final title = swap ? '换人' : info?['name'] ?? '技能 ${number + 1}';
    final detail = [
      '${owner < 0 ? '御主' : '${owner + 1} 号位'} · 技能 ${number + 1}  $title',
      if (info?['detail'] != null) info!['detail'],
      if (added) '本回合已编排，点击可确认再次使用',
    ].join('\n');
    Widget fallback() => Icon(
      swap ? Icons.swap_horiz : Icons.auto_awesome_outlined,
      color: sea,
      size: 24,
    );
    final path = info?['icon'];
    return Expanded(
      child: Tooltip(
        message: detail,
        child: Tile(
          key: ValueKey('turn-skill-$owner-$number'),
          tap: () => onSkill(owner, number),
          selected: added,
          border: true,
          padding: 4,
          child: Column(
            children: [
              SizedBox.square(
                dimension: 33,
                child: path is String
                    ? Image.file(
                        File(path),
                        fit: BoxFit.contain,
                        errorBuilder: (_, _, _) => fallback(),
                      )
                    : fallback(),
              ),
              Row(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  if (added)
                    Icon(Icons.check_circle_rounded, color: sea, size: 14),
                  Flexible(
                    child: Text(
                      swap
                          ? '换人'
                          : added
                          ? ' ${number + 1}'
                          : '技能 ${number + 1}',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: caption.copyWith(
                        fontSize: 12,
                        color: added ? sea : ink,
                      ),
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget memberPad(int owner, double width) {
    final cat = model.catalog!;
    final actor = owner < 0 ? null : actors[owner];
    final m = actor?.member;
    final record = owner < 0 ? cat.byMaster[master] : cat.byId[actor?.id];
    final title = owner < 0
        ? '御主 · ${record?['name'] ?? '礼装'}'
        : actorLabel(cat, actor!, owner);
    final td = m?['tdId'];
    final variant = td == null
        ? null
        : rows(record?['npVariants']).where((n) => n['id'] == td).firstOrNull;
    final base = td == null || td == record?['tdId'];
    final np = variant?['name'] ?? (base ? (record?['np']) : null);
    final tint =
        cardInk[colorIndex(
          variant?['cardType'] ?? (base ? (record?['npColor']) : null),
        )] ??
        cardInk[0]!;
    return SizedBox(
      width: width,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          ConstrainedBox(
            constraints: const BoxConstraints(minHeight: 44),
            child: Row(
              children: [
                if (owner < 0)
                  mysticImage(record, size: 34)
                else
                  Portrait(model.workspace.api, actor?.id, size: 34),
                const SizedBox(width: 6),
                Expanded(
                  child: Tooltip(
                    message: title,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          owner < 0
                              ? '御主'
                              : '${owner + 1} 号位${isSupport(m) ? ' · 助战' : ''}',
                          style: caption.copyWith(
                            color: isSupport(m) ? sea : muted,
                          ),
                        ),
                        Text(
                          owner < 0
                              ? (record?['name'] ?? '御主礼装')
                              : cat.member(m),
                          style: strong,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                      ],
                    ),
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 6),
          Row(
            children: [
              for (int n = 0; n < 3; n++) ...[
                if (n > 0) const SizedBox(width: 4),
                skillButton(
                  owner,
                  n,
                  cat.skill(m, n, master: owner < 0 ? master : null),
                ),
              ],
            ],
          ),
          const SizedBox(height: 6),
          if (owner >= 0 && onNp != null)
            Tooltip(
              message: '追加到出卡顺序 · ${np ?? '宝具'}',
              child: Tile(
                key: ValueKey('turn-np-$owner'),
                tap: () => onNp!(owner),
                color: tint.withValues(alpha: .10),
                padding: 8,
                child: Text(
                  '宝具 · ${np ?? '加入出卡'}',
                  style: strong.copyWith(color: tint),
                  textAlign: TextAlign.center,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
            ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final slots = [
      for (int i = 0; i < 3; i++)
        if (actors[i]?.id != null) i,
      if (master != null) -1,
    ];
    if (slots.isEmpty) return Text('在编队页选好从者或御主礼装，就能在这里点选技能。', style: caption);
    return LayoutBuilder(
      builder: (_, size) {
        final columns = size.maxWidth >= 780
            ? 4
            : size.maxWidth >= 575 && slots.length == 3
            ? 3
            : size.maxWidth >= 374
            ? 2
            : 1;
        final width = (size.maxWidth - 14 * (columns - 1)) / columns;
        return Wrap(
          spacing: 14,
          runSpacing: 14,
          children: [for (final slot in slots) memberPad(slot, width)],
        );
      },
    );
  }
}
