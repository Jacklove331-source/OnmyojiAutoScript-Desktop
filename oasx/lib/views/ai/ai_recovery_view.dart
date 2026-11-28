import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:get/get.dart';
import 'package:oasx/component/oas_panel.dart';
import 'package:oasx/config/theme.dart';

/// Read-only account-scoped summaries. Opening this view never invokes AI.
class AiRecoveryView extends StatefulWidget {
  const AiRecoveryView(
      {super.key,
      required this.server,
      required this.config,
      this.compact = false,
      this.onOpen,
      this.client});

  final String server;
  final String config;
  final bool compact;
  final VoidCallback? onOpen;
  final Dio? client;

  @override
  State<AiRecoveryView> createState() => _AiRecoveryViewState();
}

class _AiRecoveryViewState extends State<AiRecoveryView> {
  late final Dio _client;
  Map<String, dynamic>? _report;
  DateTime? _updated;
  String? _error;
  bool _loading = false;
  int _generation = 0;
  Timer? _poll;
  CancelToken? _cancel;

  @override
  void initState() {
    super.initState();
    _client = widget.client ??
        Dio(BaseOptions(
            connectTimeout: const Duration(seconds: 3),
            receiveTimeout: const Duration(seconds: 6)));
    _refresh();
  }

  @override
  void didUpdateWidget(AiRecoveryView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.server == widget.server &&
        oldWidget.config == widget.config) {
      return;
    }
    _generation++;
    _cancel?.cancel();
    _poll?.cancel();
    _loading = false;
    _report = null;
    _updated = null;
    _error = null;
    _refresh();
  }

  Future<void> _refresh() async {
    if (!mounted || _loading) return;
    _poll?.cancel();
    final generation = _generation;
    final cancel = CancelToken();
    _cancel = cancel;
    setState(() => _loading = true);
    try {
      final server = widget.server.replaceAll(RegExp(r'/+$'), '');
      final response = await _client.get<dynamic>('$server/ai/health',
          queryParameters: {'config': widget.config},
          options: Options(
              headers: {'Cache-Control': 'no-cache'},
              validateStatus: (code) => code == 200 || code == 404),
          cancelToken: cancel);
      if (!mounted || generation != _generation) return;
      if (response.statusCode == 404) {
        setState(() => _error = '服务端尚未提供自愈状态，更新服务端后可查看');
      } else {
        final data = response.data;
        if (data is! Map ||
            data['config'] != widget.config ||
            data['enabled'] is! bool) {
          throw const FormatException('Invalid account health report');
        }
        setState(() {
          _report = Map<String, dynamic>.from(data);
          _updated = DateTime.now();
          _error = null;
        });
      }
    } on DioException catch (error) {
      if (mounted &&
          generation == _generation &&
          !CancelToken.isCancel(error)) {
        setState(() => _error = '暂时无法读取自愈状态，正在重试');
      }
    } catch (_) {
      if (mounted && generation == _generation) {
        setState(() => _error = '自愈数据暂不可用，正在重试');
      }
    } finally {
      if (mounted && generation == _generation) {
        setState(() => _loading = false);
        _poll = Timer(const Duration(seconds: 15), _refresh);
      }
    }
  }

  Map _map(dynamic value) => value is Map ? value : const {};
  List<Map> _list(dynamic value) =>
      value is List ? value.whereType<Map>().toList() : [];
  int _count(dynamic value) => value is num ? value.toInt() : 0;
  String _number(dynamic value) => _count(value).toString();

  String get _status {
    if (_error != null) return '状态未更新';
    if (_report == null) return '正在读取';
    if (_report!['enabled'] != true) return '自愈未启用';
    if (_report!['has_key'] != true) return '等待配置凭据';
    return _report!['mode'] == 'auto' ? '自动恢复已启用' : '观察模式';
  }

  String get _statusHint {
    if (_error != null) return _error!;
    if (_report == null) return '正在读取当前账号的自愈记录';
    if (_report!['enabled'] != true) return '当前账号不会由 AI 接管异常';
    if (_report!['has_key'] != true) return '尚未具备模型调用条件';
    return _report!['mode'] == 'auto'
        ? '异常触发后尝试恢复，完成后验证任务是否继续'
        : '仅分析异常并记录建议，不自动操作游戏';
  }

  String _time(dynamic value) {
    if (value is num && value.isFinite && value >= 0 && value < 253402300800) {
      final date = DateTime.fromMillisecondsSinceEpoch((value * 1000).round());
      return date.toLocal().toString().split('.').first;
    }
    return value is String ? value : '时间未记录';
  }

  String _message(dynamic value) {
    final text = value?.toString() ?? '';
    return text
        .replaceAll('page_not_freshly_recognized', '未能重新识别当前页面')
        .replaceAll('no_observable_progress', '尚未确认任务继续推进');
  }

  @override
  Widget build(BuildContext context) {
    final tone = OasTone.of(context);
    final report = _report;
    final color = _error != null
        ? tone.vermilion
        : report?['enabled'] == true &&
                report?['has_key'] == true &&
                report?['mode'] == 'auto'
            ? tone.jade
            : tone.gold;
    final status =
        Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Row(children: [
        Icon(Icons.circle, size: 8, color: color),
        const SizedBox(width: 8),
        Expanded(
            child: Text(_status,
                style: TextStyle(
                    fontSize: widget.compact ? 17 : 21,
                    fontWeight: FontWeight.w600,
                    color: tone.ink))),
        if (!widget.compact)
          Text(widget.config, style: TextStyle(color: tone.gold)),
      ]),
      const SizedBox(height: 8),
      Text(_statusHint, style: TextStyle(color: tone.inkSoft, fontSize: 12)),
      if (_updated != null) ...[
        const SizedBox(height: 7),
        Text(
            '${_error == null ? '更新于' : '保留上次数据'} ${_time(_updated!.millisecondsSinceEpoch / 1000).substring(11)}',
            style: TextStyle(fontSize: 11, color: tone.inkDim)),
      ],
    ]);
    if (widget.compact) {
      return Tooltip(
          message: _statusHint,
          child: OutlinedButton.icon(
              onPressed: widget.onOpen,
              style: OutlinedButton.styleFrom(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 12, vertical: 8)),
              icon: Icon(Icons.health_and_safety_outlined,
                  size: 21, color: color),
              label: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('AI 自愈 · $_status',
                        style: TextStyle(fontSize: 12, color: tone.ink)),
                    if (report != null)
                      Text(
                          '验证恢复 ${_number(report['verified_recoveries'])} · 待处理 ${_number(report['pending_repairs'])}  ›',
                          style: TextStyle(fontSize: 11, color: tone.inkDim)),
                  ])));
    }
    return SingleChildScrollView(
        child:
            Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      OasPanel(
          title: '自愈状态',
          icon: Icons.health_and_safety_outlined,
          trailing: TextButton.icon(
              onPressed: _loading ? null : _refresh,
              icon: const Icon(Icons.refresh, size: 17),
              label: Text(_loading ? '读取中' : '刷新状态')),
          child: status),
      if (report != null) ...[
        const SizedBox(height: 14),
        LayoutBuilder(builder: (context, constraints) {
          final columns = constraints.maxWidth >= 740 ? 4 : 2;
          final width = (constraints.maxWidth - (columns - 1) * 12) / columns;
          return Wrap(
              spacing: 12,
              runSpacing: 12,
              children: [
                _metric('24 小时接管', _number(report['incidents']), '异常处置记录',
                    Icons.troubleshoot),
                _metric('验证恢复', _number(report['verified_recoveries']),
                    '已通过恢复验证', Icons.verified_outlined),
                _metric('待处理问题', _number(report['pending_repairs']), '按问题合并去重',
                    Icons.build_circle_outlined),
                _metric(
                    '今日调用',
                    _number(
                        _map(_map(report['budget'])['state'])['calls_today']),
                    '含失败请求和重试',
                    Icons.auto_awesome_outlined),
              ].map((child) => SizedBox(width: width, child: child)).toList());
        }),
        const SizedBox(height: 14),
        _repairs(report),
        const SizedBox(height: 14),
        _failures(report),
        const SizedBox(height: 14),
        _details(report),
      ],
    ]));
  }

  Widget _metric(String label, String value, String hint, IconData icon) {
    final tone = OasTone.of(context);
    return Container(
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
            color: tone.surface,
            border: Border.all(color: tone.line),
            borderRadius: BorderRadius.circular(8)),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Icon(icon, color: tone.gold, size: 18),
            const SizedBox(width: 7),
            Expanded(
                child: Text(label,
                    style: TextStyle(color: tone.inkSoft, fontSize: 12)))
          ]),
          const SizedBox(height: 8),
          Text(value,
              style: TextStyle(
                  fontFamily: 'Georgia', fontSize: 31, color: tone.ink)),
          Text(hint, style: TextStyle(color: tone.inkDim, fontSize: 11)),
        ]));
  }

  Widget _repairs(Map report) {
    final tone = OasTone.of(context);
    final items = _list(report['repair_requests']);
    return OasPanel(
        title: '待处理问题',
        icon: Icons.build_circle_outlined,
        trailing: Text('${_number(report['pending_repairs'])} 项',
            style: TextStyle(color: tone.gold)),
        child: items.isEmpty
            ? Text(
                _count(report['pending_repairs']) == 0 ? '暂无待处理问题' : '问题详情暂未返回',
                style: TextStyle(color: tone.inkDim))
            : Column(
                children: items
                    .map((item) => Padding(
                        padding: const EdgeInsets.symmetric(vertical: 9),
                        child: Row(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Icon(Icons.error_outline,
                                  color: tone.vermilion, size: 19),
                              const SizedBox(width: 10),
                              Expanded(
                                  child: Column(
                                      crossAxisAlignment:
                                          CrossAxisAlignment.start,
                                      children: [
                                    Text(
                                        '${(item['task']?.toString() ?? '未知任务').tr} · ${_anomaly(item['anomaly'])}',
                                        style: TextStyle(
                                            color: tone.ink,
                                            fontWeight: FontWeight.w600)),
                                    const SizedBox(height: 5),
                                    SelectableText(_message(item['message']),
                                        style: TextStyle(
                                            color: tone.inkSoft, fontSize: 12)),
                                    const SizedBox(height: 5),
                                    Text(
                                        '${_time(item['updated_at'])} · 累计 ${_number(item['occurrences'])} 次',
                                        style: TextStyle(
                                            color: tone.inkDim, fontSize: 11)),
                                  ])),
                            ])))
                    .toList()));
  }

  String _anomaly(dynamic value) => switch (value) {
        'device_stuck' => '画面长时间未变化',
        'unknown_page' => '页面无法识别',
        'task_timeout' => '任务超时',
        'click_loop' => '重复点击未推进',
        _ => '异常待适配',
      };

  Widget _failures(Map report) {
    final tone = OasTone.of(context);
    final items = _list(report['recent_failures']).reversed.take(6).toList();
    return OasPanel(
        title: '最近未恢复记录',
        icon: Icons.history,
        child: items.isEmpty
            ? Text('近 24 小时没有失败或待人工处置记录', style: TextStyle(color: tone.inkDim))
            : Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: items
                    .map((item) => Padding(
                        padding: const EdgeInsets.symmetric(vertical: 8),
                        child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                  '${_time(item['time'])} · ${item['outcome'] == 'needs_human' ? '需要人工处理' : '恢复未通过'}',
                                  style: TextStyle(
                                      color: tone.vermilion, fontSize: 12)),
                              const SizedBox(height: 4),
                              SelectableText(_message(item['message']),
                                  style: TextStyle(
                                      color: tone.inkSoft, fontSize: 12)),
                            ])))
                    .toList()));
  }

  Widget _details(Map report) {
    final tone = OasTone.of(context);
    final budget = _map(report['budget']);
    final state = _map(budget['state']);
    final limits = _map(budget['limits']);
    final spent = state['cost_today'];
    return OasPanel(
        title: '预算与学习',
        icon: Icons.auto_stories_outlined,
        child: Wrap(spacing: 28, runSpacing: 12, children: [
          Text(
              '今日估算费用 ¥${spent is num ? spent.toStringAsFixed(4) : '—'} / ¥${limits['per_day_cny'] ?? '—'}',
              style: TextStyle(color: tone.inkSoft)),
          Text(
              '今日调用 ${_number(state['calls_today'])} / ${_number(limits['per_day_calls'])}',
              style: TextStyle(color: tone.inkSoft)),
          Text('可靠经验 ${_number(_map(report['knowledge'])['reliable'])}',
              style: TextStyle(color: tone.inkSoft)),
          Text(
              '已验证模板 ${_number(_map(report['templates'])['verified_click_plans'])}',
              style: TextStyle(color: tone.inkSoft)),
          if (_count(report['legacy_recoveries_need_review']) > 0)
            Text(
                '另有 ${_number(report['legacy_recoveries_need_review'])} 条旧恢复记录待复核',
                style: TextStyle(color: tone.gold)),
        ]));
  }

  @override
  void dispose() {
    _generation++;
    _poll?.cancel();
    _cancel?.cancel();
    if (widget.client == null) _client.close(force: true);
    super.dispose();
  }
}
