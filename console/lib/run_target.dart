/// A task-centre goal can span multiple independently approved engine jobs.
/// Only [batch] crosses the agent boundary. Keep the raw input for drafts.
class RunTarget {
  RunTarget(this.text, {this.allowBatches = true});

  static const batchSize = 999;
  final String text;
  final bool allowBatches;
  late final BigInt total = RegExp(r'^[0-9]+$').hasMatch(text)
      ? BigInt.parse(text, radix: 10)
      : BigInt.zero;
  bool get exceedsBatch => total > BigInt.from(batchSize);
  bool get valid => total > BigInt.zero && (allowBatches || !exceedsBatch);
  int get batch => !valid
      ? 0
      : exceedsBatch
      ? batchSize
      : total.toInt();
  BigInt get remaining => total - BigInt.from(batch);
  String get previewLabel => valid && exceedsBatch ? '预检本批 $batch 场' : '预检任务';
}
