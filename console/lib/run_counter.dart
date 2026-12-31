import 'package:material_ui/material_ui.dart';

import 'run_target.dart';
import 'widgets.dart';

class RunCounter extends StatefulWidget {
  const RunCounter({
    super.key,
    this.label = '场次上限',
    required this.target,
    required this.onChanged,
    this.remainder,
  });
  final String label;
  final RunTarget target;
  final BigInt? remainder;
  final ValueChanged<String> onChanged;
  int get value => target.batch;

  @override
  State<RunCounter> createState() => _RunCounterState();
}

class _RunCounterState extends State<RunCounter> {
  late final controller = TextEditingController(text: widget.target.text);
  final focus = FocusNode();

  @override
  void dispose() {
    focus.dispose();
    controller.dispose();
    super.dispose();
  }

  @override
  void didUpdateWidget(RunCounter oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (controller.text != widget.target.text) {
      controller.text = widget.target.text;
    }
  }

  @override
  Widget build(BuildContext context) {
    final target = widget.target, n = target.total;
    final error = !target.valid;
    void change(BigInt next) => widget.onChanged('$next');
    final input = Container(
      decoration: BoxDecoration(
        color: surface,
        border: Border.all(color: error ? bad : sea),
        borderRadius: small,
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          IconButton(
            tooltip: '减少场次',
            visualDensity: VisualDensity.compact,
            onPressed: n > BigInt.one ? () => change(n - BigInt.one) : null,
            icon: const Icon(Icons.remove_rounded, size: 18),
          ),
          SizedBox(
            width: 76,
            child: TextFormField(
              key: const ValueKey('run-target'),
              controller: controller,
              focusNode: focus,
              keyboardType: TextInputType.number,
              textAlign: TextAlign.center,
              style: strong.copyWith(color: error ? bad : ink, fontSize: 16),
              decoration: const InputDecoration.collapsed(hintText: '输入场次'),
              selectAllOnFocus: true,
              onTapOutside: (_) => focus.unfocus(),
              onEditingComplete: focus.unfocus,
              // Keep a pasted decimal or negative number visibly invalid.
              // Stripping punctuation could turn 1.5 into a 15-run order.
              onChanged: widget.onChanged,
            ),
          ),
          IconButton(
            tooltip: '增加场次',
            visualDensity: VisualDensity.compact,
            onPressed:
                target.allowBatches || n < BigInt.from(RunTarget.batchSize)
                ? () => change(n + BigInt.one)
                : null,
            icon: const Icon(Icons.add_rounded, size: 18),
          ),
        ],
      ),
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        LayoutBuilder(
          builder: (context, c) {
            final title = Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(widget.label, style: strong),
                Text('可直接输入', style: caption),
              ],
            );
            if (c.maxWidth < 250) {
              return Wrap(spacing: 8, runSpacing: 6, children: [title, input]);
            }
            return Row(
              children: [
                Expanded(child: title),
                if (c.maxWidth >= 410)
                  for (final v in [1, 3, 5, 10])
                    Padding(
                      padding: const EdgeInsets.only(right: 6),
                      child: Tile(
                        selected: n == BigInt.from(v),
                        padding: 0,
                        border: true,
                        tap: () => widget.onChanged('$v'),
                        child: SizedBox(
                          width: 34,
                          height: 34,
                          child: Center(
                            child: Text(
                              '$v',
                              style: strong.copyWith(
                                color: n == BigInt.from(v) ? sea : muted,
                              ),
                            ),
                          ),
                        ),
                      ),
                    ),
                input,
              ],
            );
          },
        ),
        if (widget.remainder != null)
          Align(
            alignment: Alignment.centerLeft,
            child: TextButton(
              onPressed: () => change(widget.remainder!),
              child: Text(
                '上批已完成 ${RunTarget.batchSize} 场 · 填入剩余 ${widget.remainder} 场',
              ),
            ),
          )
        else if (error)
          Text(
            target.allowBatches ? '请输入正整数场次' : '请输入 1 到 999 之间的整数',
            style: caption.copyWith(color: bad),
          )
        else if (target.exceedsBatch)
          Text(
            '本批最多 ${target.batch} 场。完成后剩余 ${target.remaining} 场，需另行预检，不会自动续跑。',
            style: caption.copyWith(color: amber),
          ),
      ],
    );
  }
}
