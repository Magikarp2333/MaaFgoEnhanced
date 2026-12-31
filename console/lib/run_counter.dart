import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import 'widgets.dart';

class RunCounter extends StatefulWidget {
  const RunCounter({
    super.key,
    this.label = '场次上限',
    required this.value,
    required this.onChanged,
  });
  final String label;
  final int value;
  final ValueChanged<int> onChanged;
  @override
  State<RunCounter> createState() => _RunCounterState();
}

class _RunCounterState extends State<RunCounter> {
  int get value => widget.value;
  void onChanged(int n) => widget.onChanged(n);
  late final controller = TextEditingController(text: '$value');
  @override
  void dispose() {
    controller.dispose();
    super.dispose();
  }

  @override
  void didUpdateWidget(RunCounter oldWidget) {
    super.didUpdateWidget(oldWidget);
    if ((int.tryParse(controller.text) ?? 0) != value) {
      controller.text = '$value';
    }
  }

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, c) => Row(
      children: [
        Expanded(child: Text(widget.label, style: strong)),
        if (c.maxWidth > 385)
          for (final n in [1, 3, 5, 10])
            Padding(
              padding: const EdgeInsets.only(right: 6),
              child: Tile(
                selected: n == value,
                padding: 0,
                border: n != value,
                tap: () => onChanged(n),
                child: SizedBox(
                  width: 34,
                  height: 34,
                  child: Center(
                    child: Text(
                      '$n',
                      style: strong.copyWith(color: n == value ? sea : muted),
                    ),
                  ),
                ),
              ),
            ),
        const SizedBox(width: 6),
        Container(
          decoration: BoxDecoration(
            border: Border.all(color: edge),
            borderRadius: small,
          ),
          child: Row(
            children: [
              IconButton(
                tooltip: '减少场次',
                visualDensity: VisualDensity.compact,
                onPressed: value > 1 ? () => onChanged(value - 1) : null,
                icon: const Icon(Icons.remove_rounded, size: 18),
              ),
              SizedBox(
                width: 46,
                child: TextFormField(
                  controller: controller,
                  keyboardType: TextInputType.number,
                  textAlign: TextAlign.center,
                  style: strong.copyWith(
                    color: value < 1 || value > 999 ? bad : ink,
                  ),
                  decoration: const InputDecoration.collapsed(hintText: '场次'),
                  inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                  onTapOutside: (_) => FocusScope.of(context).unfocus(),
                  onEditingComplete: () => FocusScope.of(context).unfocus(),
                  onChanged: (text) => onChanged(int.tryParse(text) ?? 0),
                ),
              ),
              IconButton(
                tooltip: '增加场次',
                visualDensity: VisualDensity.compact,
                onPressed: value < 999 ? () => onChanged(value + 1) : null,
                icon: const Icon(Icons.add_rounded, size: 18),
              ),
            ],
          ),
        ),
      ],
    ),
  );
}
