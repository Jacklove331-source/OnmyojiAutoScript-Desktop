import 'package:flutter/material.dart';

class TelemetrySummaryItem {
  final String instance;
  final String task;
  final String status;
  final int runs;
  final double averageSeconds;

  const TelemetrySummaryItem({
    required this.instance,
    required this.task,
    required this.status,
    required this.runs,
    required this.averageSeconds,
  });

  factory TelemetrySummaryItem.fromJson(Map<String, dynamic> json) =>
      TelemetrySummaryItem(
        instance: json['instance']?.toString() ?? '',
        task: json['task']?.toString() ?? '',
        status: json['status']?.toString() ?? '',
        runs: (json['runs'] as num?)?.toInt() ?? 0,
        averageSeconds: (json['average_seconds'] as num?)?.toDouble() ?? 0.0,
      );
}

class DiagnosticBundleItem {
  final String bundleId;
  final String instance;
  final String task;
  final String level;
  final String reason;
  final String createdIso;
  final int frameCount;

  const DiagnosticBundleItem({
    required this.bundleId,
    required this.instance,
    required this.task,
    required this.level,
    required this.reason,
    required this.createdIso,
    required this.frameCount,
  });

  factory DiagnosticBundleItem.fromJson(Map<String, dynamic> json) =>
      DiagnosticBundleItem(
        bundleId: json['bundle_id']?.toString() ?? '',
        instance: json['instance']?.toString() ?? '',
        task: json['task']?.toString() ?? '',
        level: json['level']?.toString() ?? '',
        reason: json['reason']?.toString() ?? '',
        createdIso: json['created_iso']?.toString() ?? '',
        frameCount: (json['frames'] as List?)?.length ?? 0,
      );
}

/// Read-only desktop dashboard for Runtime 2.0 task telemetry & recovery diagnostics.
class RuntimeDiagnosticsView extends StatelessWidget {
  final List<TelemetrySummaryItem> telemetry;
  final List<DiagnosticBundleItem> diagnostics;
  final VoidCallback? onRefresh;

  const RuntimeDiagnosticsView({
    super.key,
    required this.telemetry,
    required this.diagnostics,
    this.onRefresh,
  });

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Runtime 2.0 遥测与 AI 修复诊断'),
        actions: [
          if (onRefresh != null)
            IconButton(
              onPressed: onRefresh,
              icon: const Icon(Icons.refresh),
              tooltip: '刷新统计与诊断',
            ),
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          const Text('任务执行统计',
              style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
          const SizedBox(height: 8),
          if (telemetry.isEmpty)
            const Card(
              child: Padding(
                padding: EdgeInsets.all(12),
                child: Text('暂无任务遥测记录（可在后端开启 OAS_RUNTIME_TELEMETRY=1 采集）'),
              ),
            )
          else
            ...telemetry.map(
              (item) => Card(
                child: ListTile(
                  title: Text('${item.instance} / ${item.task}'),
                  subtitle: Text(
                      '状态: ${item.status} · 次数: ${item.runs} · 平均耗时: ${item.averageSeconds.toStringAsFixed(1)}s'),
                ),
              ),
            ),
          const SizedBox(height: 16),
          const Text('分级 AI 修复诊断包 (L3)',
              style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
          const SizedBox(height: 8),
          if (diagnostics.isEmpty)
            const Card(
              child: Padding(
                padding: EdgeInsets.all(12),
                child: Text('暂无分级 AI 修复诊断包'),
              ),
            )
          else
            ...diagnostics.map(
              (b) => Card(
                child: ListTile(
                  title: Text('[${b.level}] ${b.instance} / ${b.task}'),
                  subtitle: Text(
                      '${b.createdIso} · 原因: ${b.reason} · 现场帧: ${b.frameCount}'),
                ),
              ),
            ),
        ],
      ),
    );
  }
}
