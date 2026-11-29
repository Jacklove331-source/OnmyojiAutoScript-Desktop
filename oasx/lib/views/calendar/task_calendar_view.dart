import 'dart:async';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:oasx/config/theme.dart';

class TaskCalendarView extends StatefulWidget {
  const TaskCalendarView(
      {super.key,
      required this.server,
      required this.config,
      this.client,
      this.onConfigure});
  final String server;
  final String config;
  final Dio? client;
  final ValueChanged<String>? onConfigure;
  @override
  State<TaskCalendarView> createState() => _TaskCalendarViewState();
}

class _TaskCalendarViewState extends State<TaskCalendarView> {
  late final Dio _client;
  Map<String, dynamic>? _report;
  String? _error;
  bool _loading = false,
      _week = true,
      _rewardsOnly = false,
      _showDisabled = false;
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
  void didUpdateWidget(TaskCalendarView old) {
    super.didUpdateWidget(old);
    if (old.config == widget.config && old.server == widget.server) return;
    _generation++;
    _cancel?.cancel();
    _poll?.cancel();
    _report = null;
    _error = null;
    _loading = false;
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
      final base = widget.server.replaceAll(RegExp(r'/+$'), '');
      final response = await _client.get<dynamic>(
          '$base/calendar/${Uri.encodeComponent(widget.config)}',
          options: Options(
              headers: {'Cache-Control': 'no-cache'},
              validateStatus: (code) => code == 200 || code == 404),
          cancelToken: cancel);
      if (!mounted || generation != _generation) return;
      if (response.statusCode == 404) {
        setState(() => _error = '服务端尚未加载日程表，更新并重新加载服务端后查看');
      } else {
        final data = response.data;
        if (data is! Map ||
            data['config'] != widget.config ||
            data['rows'] is! List ||
            data['days'] is! List ||
            (data['days'] as List).length != 7) {
          throw const FormatException('Invalid calendar report');
        }
        if (!(data['days'] as List).every((d) => d is String && RegExp(r'^\d{4}-\d{2}-\d{2}$').hasMatch(d) && DateTime.tryParse(d) != null) || data['summary'] is! Map || data['today'] is! String) {
          throw const FormatException('Invalid calendar dates');
        }
        setState(() {
          _report = Map<String, dynamic>.from(data);
          _error = null;
        });
      }
    } on DioException catch (error) {
      if (mounted &&
          generation == _generation &&
          !CancelToken.isCancel(error)) {
        setState(() => _error = '日程同步暂不可用，正在重试；已有勾选为上次同步记录');
      }
    } catch (_) {
      if (mounted && generation == _generation) {
        setState(() => _error = '日程数据暂不可用，正在重试');
      }
    } finally {
      if (mounted && generation == _generation) {
        setState(() => _loading = false);
        _poll = Timer(const Duration(seconds: 5), _refresh);
      }
    }
  }

  List<Map> _list(dynamic value) =>
      value is List ? value.whereType<Map>().toList() : [];
  int _number(dynamic value) => value is num ? value.toInt() : 0;

  @override
  Widget build(BuildContext context) {
    final tone = OasTone.of(context);
    final report = _report;
    final summary =
        report?['summary'] is Map ? report!['summary'] as Map : const {};
    final rows = _list(report?['rows'])
        .where((row) =>
            (_showDisabled || row['enabled'] == true) &&
            (!_rewardsOnly || _list(row['rewards']).isNotEmpty))
        .toList();
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Wrap(
          spacing: 12,
          runSpacing: 10,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            SegmentedButton<bool>(
                segments: const [
                  ButtonSegment(value: false, label: Text('今日')),
                  ButtonSegment(value: true, label: Text('本周'))
                ],
                selected: {
                  _week
                },
                onSelectionChanged: (value) =>
                    setState(() => _week = value.first)),
            if (report != null)
              Text('${report['week_start']} — ${report['week_end']}',
                  style: TextStyle(color: tone.inkSoft)),
            OutlinedButton.icon(
                onPressed: _loading ? null : _refresh,
                icon: const Icon(Icons.refresh, size: 18),
                label: const Text('刷新')),
            if (_loading)
              const SizedBox(
                  width: 17,
                  height: 17,
                  child: CircularProgressIndicator(strokeWidth: 2)),
          ]),
      const SizedBox(height: 12),
      if (_error != null)
        Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: Text(_error!, style: TextStyle(color: tone.vermilion))),
      if (report == null)
        Expanded(
            child: Center(
                child: Text(_error == null ? '正在读取任务完成记录…' : '尚未取得可用的日程记录')))
      else ...[
        Wrap(spacing: 12, runSpacing: 8, children: [
          _summary(
              '已完成',
              '${_number(summary['completed'])} / ${_number(summary['enabled'])}',
              tone.jade),
          _summary('勾玉相关待办', '${_number(summary['jade_remaining'])} 项',
              const Color(0xffa87825)),
          _summary('蓝票相关待办', '${_number(summary['ticket_remaining'])} 项',
              const Color(0xff4679a6)),
        ]),
        const SizedBox(height: 10),
        Wrap(
            spacing: 14,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              FilterChip(
                  label: const Text('只看勾玉 / 蓝票'),
                  selected: _rewardsOnly,
                  onSelected: (v) => setState(() => _rewardsOnly = v)),
              FilterChip(
                  label: const Text('显示未启用'),
                  selected: _showDisabled,
                  onSelected: (v) => setState(() => _showDisabled = v)),
              Text('每日看今日，周常看本周；完成后自动勾选',
                  style: TextStyle(color: tone.inkSoft, fontSize: 12)),
            ]),
        const SizedBox(height: 10),
        Expanded(
            child: rows.isEmpty
                ? const Center(child: Text('当前筛选下没有任务'))
                : SingleChildScrollView(
                    child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                        for (final period in ['daily', 'weekly'])
                          if (rows.any((r) => r['period'] == period)) ...[
                            Padding(
                                padding:
                                    const EdgeInsets.symmetric(vertical: 9),
                                child: Text(period == 'daily' ? '每日任务' : '每周任务',
                                    style: TextStyle(
                                        fontSize: 17,
                                        fontWeight: FontWeight.w600,
                                        color: tone.ink))),
                            _table(
                                rows
                                    .where((r) => r['period'] == period)
                                    .toList(),
                                report),
                          ],
                      ]))),
        const SizedBox(height: 8),
        Text('${report['note']}\n同步时间：${report['generated_at']}',
            style: TextStyle(color: tone.inkSoft, fontSize: 11)),
      ],
    ]);
  }

  Widget _summary(String label, String value, Color color) => Container(
      constraints: const BoxConstraints(minWidth: 160),
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
      decoration: BoxDecoration(
          color: color.withOpacity(.08),
          borderRadius: BorderRadius.circular(9),
          border: Border.all(color: color.withOpacity(.25))),
      child: Row(mainAxisSize: MainAxisSize.min, children: [
        Text(label, style: TextStyle(color: color, fontSize: 12)),
        const SizedBox(width: 16),
        Text(value,
            style: TextStyle(
                color: color, fontSize: 19, fontWeight: FontWeight.w600))
      ]));

  Widget _table(List<Map> rows, Map report) {
    final tone = OasTone.of(context);
    final days = (report['days'] as List).map((d) => d.toString()).toList();
    final shown = _week ? days : [report['today'].toString()];
    const weekdays = ['一', '二', '三', '四', '五', '六', '日'];
    return DecoratedBox(
        decoration: BoxDecoration(
            border: Border.all(color: tone.line),
            borderRadius: BorderRadius.circular(8)),
        child: SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: DataTable(
              headingRowHeight: 46,
              dataRowMinHeight: 66,
              dataRowMaxHeight: 78,
              columnSpacing: _week ? 17 : 30,
              horizontalMargin: 15,
              columns: [
                const DataColumn(label: Text('任务 / 奖励来源')),
                for (final d in shown)
                  DataColumn(
                      label: Text(_week
                          ? '周${weekdays[days.indexOf(d)]}\n${d.substring(5)}'
                          : rows.first['period'] == 'weekly' ? '本周状态' : '今日状态')),
                const DataColumn(label: Text('本周执行')),
                const DataColumn(label: Text('下次安排'))
              ],
              rows: [
                for (final row in rows)
                  DataRow(cells: [
                    DataCell(
                        SizedBox(
                            width: 245,
                            child: Column(
                                mainAxisAlignment: MainAxisAlignment.center,
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Row(children: [
                                    Flexible(
                                        child: Text(row['name'].toString(),
                                            style: TextStyle(
                                                fontWeight: FontWeight.w600,
                                                color: row['enabled'] == true
                                                    ? tone.ink
                                                    : tone.inkSoft))),
                                    if (row['enabled'] != true)
                                      Text(' · 未启用',
                                          style: TextStyle(
                                              color: tone.inkSoft,
                                              fontSize: 10))
                                  ]),
                                  const SizedBox(height: 6),
                                  Wrap(
                                      spacing: 5,
                                      runSpacing: 3,
                                      children: _list(row['rewards'])
                                          .map(_badge)
                                          .toList()),
                                ])),
                        onTap: widget.onConfigure == null
                            ? null
                            : () =>
                                widget.onConfigure!(row['command'].toString())),
                    for (final day in shown)
                      DataCell(_cell(
                          _dayCell(row, day),
                          day,
                          report['today'].toString())),
                    DataCell(Text('${_number(row['week_count'])} 次',
                        style: TextStyle(color: tone.inkSoft))),
                    DataCell(Text(
                        row['next_run'].toString().replaceFirst('T', ' '),
                        style: TextStyle(color: tone.inkSoft, fontSize: 11))),
                  ])
              ],
            )));
  }

  Widget _badge(Map reward) {
    final blue = reward['currency'] == 'ticket';
    final color = blue ? const Color(0xff4679a6) : const Color(0xffa87825);
    final suffix = {
          'conditional': ' · 可能',
          'exchange': ' · 兑换',
          'purchase': ' · 购买'
        }[reward['kind']] ??
        '';
    return Tooltip(
        message: reward['detail'].toString(),
        child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
            decoration: BoxDecoration(
                color: color.withOpacity(.12),
                borderRadius: BorderRadius.circular(5),
                border: Border.all(color: color.withOpacity(.35))),
            child: Text('${blue ? '蓝票' : '勾玉'}$suffix',
                style: TextStyle(
                    color: color, fontSize: 10, fontWeight: FontWeight.w600))));
  }

  Map? _dayCell(Map row, String day) {
    final cells = _list(row['days']);
    if (!_week && row['period'] == 'weekly') {
      final completed = cells.where((c) => c['done'] == true).toList();
      if (completed.isNotEmpty) return completed.last;
    }
    return cells.where((c) => c['date'] == day).firstOrNull;
  }

  Widget _cell(Map? cell, String day, String today) {
    final tone = OasTone.of(context);
    if (cell?['done'] == true) {
      return Tooltip(
          message:
              'OAS成功完成\n${cell?['finished_at']}\n${cell?['source'] == 'log' ? '历史日志核验' : '实时完成回执'}',
          child: Icon(Icons.check_box_rounded,
              key: ValueKey('completed-$day'), color: tone.jade, size: 24));
    }
    final state = cell?['last_state'];
    if (state == 'failed' || state == 'deferred' || state == 'cancelled') {
      return Tooltip(
          message: state == 'failed' ? '最近执行未成功，未勾选' : '已延期或中断，未勾选',
          child: Icon(Icons.pending_outlined, color: tone.vermilion, size: 21));
    }
    if (state == 'running' || state == 'unconfirmed') {
      return Tooltip(
          message: '尚无明确成功回执，未勾选',
          child: Icon(Icons.hourglass_empty, color: tone.gold, size: 20));
    }
    if (day.compareTo(today) > 0) {
      return Text('—', style: TextStyle(color: tone.inkSoft));
    }
    return Icon(Icons.check_box_outline_blank,
        color: tone.inkSoft.withOpacity(.45), size: 22);
  }

  @override
  void dispose() {
    _generation++;
    _poll?.cancel();
    _cancel?.cancel();
    if (widget.client == null) _client.close();
    super.dispose();
  }
}
