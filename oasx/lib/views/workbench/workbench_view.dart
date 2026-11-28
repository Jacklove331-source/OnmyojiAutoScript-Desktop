import 'dart:convert';
import 'dart:io';

import 'package:dio/dio.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';

import 'package:oasx/config/theme.dart';
import 'package:oasx/views/workbench/paz_catalog_view.dart';

/// 工作台（平安志）：在桌面端读取本地档案和分析结果。
class WorkbenchView extends StatefulWidget {
  const WorkbenchView({super.key, required this.server, this.client});

  final String server;
  final Dio? client;

  @override
  State<WorkbenchView> createState() => _WorkbenchViewState();
}

class _WorkbenchViewState extends State<WorkbenchView> {
  static const List<String> _sections = <String>[
    '概览',
    '御魂分析',
    '面板计算',
    '头尾脚',
    '活动每周',
    '式神录',
    '资产',
    '碎片',
    '寮·数据域',
    '数据与档案',
    '任务记录',
    '速度模拟',
    '小工具',
  ];

  // 只列后端 Standards() 里真有的口径；`builtin.score.effective-attributes`
  // 在 catalog 里没有实现（/workbench/souls 会 500 KeyError），不做假按钮。
  static const List<(String, String)> _standards = <(String, String)>[
    ('低度', 'builtin.score.low'),
    ('中度', 'builtin.owner.default-manual'),
    ('高度', 'builtin.score.high'),
  ];

  late final Dio _dio = widget.client ?? Dio(BaseOptions(
    baseUrl: widget.server,
    connectTimeout: const Duration(seconds: 4),
    receiveTimeout: const Duration(seconds: 60),
    responseType: ResponseType.plain,
  ));

  final ScrollController _scroll = ScrollController();
  final List<GlobalKey> _anchors =
      List<GlobalKey>.generate(_sections.length, (int i) => GlobalKey());

  bool _busy = false;
  bool _actionBusy = false;
  String? _error;
  DateTime? _syncedAt;
  bool _fromCache = false;
  int _failedCount = 0;
  int _requestCount = 0;

  Map<String, dynamic>? _overview;
  Map<String, dynamic>? _souls;
  Map<String, dynamic>? _roster;
  Map<String, dynamic>? _headTail;
  Map<String, dynamic>? _activities;
  Map<String, dynamic>? _trend;
  Map<String, dynamic>? _shards;
  Map<String, dynamic>? _matrix;
  Map<String, dynamic>? _guild;
  Map<String, dynamic>? _domains;
  Map<String, dynamic>? _panelResult;
  Map<String, dynamic>? _profiles;
  Map<String, dynamic>? _tasks;
  Map<String, dynamic>? _instances;
  Map<String, dynamic>? _speedResult;
  String? _locationStatus;

  String _standard = 'builtin.score.low';
  String _shardQuery = '';
  String _shardTarget = '';
  String _rarity = '全部';
  int _shardRequest = 0;
  int _profileRevision = 0;

  final TextEditingController _metricCtrl =
      TextEditingController(text: '攻击 × 暴伤');
  final TextEditingController _shardCtrl = TextEditingController();
  final TextEditingController _rosterCtrl = TextEditingController();
  final TextEditingController _shikigamiCtrl = TextEditingController();
  final TextEditingController _minSpeedCtrl = TextEditingController();
  final TextEditingController _speedCtrl = TextEditingController();
  final TextEditingController _teamCtrl = TextEditingController();

  static final _snapshots = <String, Map<String, Map<String, dynamic>>>{};
  static final _snapshotTimes = <String, DateTime>{};
  Map<String, Map<String, dynamic>> get _snap =>
      _snapshots.putIfAbsent(widget.server, () => {});
  bool get _canAct => !_busy && !_actionBusy;

  @override
  void initState() {
    super.initState();
    _restoreSnapshot();
    _loadAll();
  }

  void _restoreSnapshot() {
    if (_snap.isEmpty) return;
    String std() => Uri.encodeQueryComponent(_standard);
    _overview = _snap['/workbench/overview'];
    _souls = _snap['/workbench/souls?standard=${std()}'];
    _roster = _snap['/workbench/roster'];
    _headTail = _snap['/workbench/headtail'];
    _activities = _snap['/workbench/activities?limit=40'];
    _trend = _snap['/workbench/monitor/trend?days=14'];
    _shards = _snap['/workbench/shards?q='];
    _matrix = _snap['/workbench/shards/matrix?name='];
    _guild = _snap['/workbench/guild'];
    _domains = _snap['/workbench/domains'];
    _profiles = _snap['/workbench/profiles'];
    _tasks = _snap['/workbench/tasks'];
    _instances = _snap['/workbench/instances'];
    if (_snap.isNotEmpty) {
      _fromCache = true;
      _syncedAt = _snapshotTimes[widget.server];
    }
  }

  @override
  void dispose() {
    _metricCtrl.dispose();
    _shardCtrl.dispose();
    _rosterCtrl.dispose();
    _shikigamiCtrl.dispose();
    _minSpeedCtrl.dispose();
    _speedCtrl.dispose();
    _teamCtrl.dispose();
    _scroll.dispose();
    if (widget.client == null) _dio.close(force: true);
    super.dispose();
  }

  Future<Map<String, dynamic>> _get(String path, {bool cache = true}) async {
    final revision = _profileRevision;
    final r = await _dio.get<String>(path, options: Options(responseType: ResponseType.plain));
    final out = _responseMap(r.data);
    if (mounted && cache && revision == _profileRevision) _snap[path] = out;
    return out;
  }

  Map<String, dynamic> _responseMap(String? value) {
    final Object? decoded = jsonDecode(value ?? '');
    if (decoded is! Map<String, dynamic>) {
      throw const FormatException('OAS 返回的不是数据对象');
    }
    return decoded;
  }

  Future<Map<String, dynamic>> _post(String path, Object data) async {
    final response = await _dio.post<String>(
      path,
      data: data,
      options: Options(contentType: 'application/json', responseType: ResponseType.plain),
    );
    return _responseMap(response.data);
  }

  String _requestError(Object error) {
    if (error is DioException) {
      final data = error.response?.data;
      if (data is String) {
        try {
          final body = _responseMap(data);
          return _s(body['error'] ?? body['reason'] ?? body['detail'] ?? '操作失败');
        } on FormatException {
          return 'OAS 返回错误（${error.response?.statusCode}）';
        }
      }
      return '无法连接 OAS';
    }
    return error is FormatException ? error.message : error.toString();
  }

  void _notify(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
  }

  Future<void> _runAction(Future<void> Function() action) async {
    if (!_canAct) return;
    setState(() => _actionBusy = true);
    try {
      await action();
    } catch (error) {
      _notify(_requestError(error));
    } finally {
      if (mounted) setState(() => _actionBusy = false);
    }
  }

  Future<void> _loadAll() async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    int failed = 0;
    Future<void> grab(Future<void> Function() fn) async {
      try {
        await fn();
      } catch (_) {
        failed++;
      }
    }

    final String q = Uri.encodeQueryComponent(_shardQuery);
    final String std = Uri.encodeQueryComponent(_standard);
    final String target = Uri.encodeQueryComponent(_shardTarget);
    final requests = <Future<void>>[
      grab(() async => _overview = await _get('/workbench/overview')),
      grab(() async => _souls = await _get('/workbench/souls?standard=$std')),
      grab(() async => _roster = await _get('/workbench/roster')),
      grab(() async => _headTail = await _get('/workbench/headtail')),
      grab(() async => _activities = await _get('/workbench/activities?limit=40')),
      grab(() async => _trend = await _get('/workbench/monitor/trend?days=14')),
      grab(() async => _shards = await _get('/workbench/shards?q=$q', cache: q.isEmpty)),
      grab(() async => _matrix = await _get('/workbench/shards/matrix?name=$target', cache: target.isEmpty)),
      grab(() async => _guild = await _get('/workbench/guild')),
      grab(() async => _domains = await _get('/workbench/domains')),
      grab(() async => _profiles = await _get('/workbench/profiles')),
      grab(() async => _tasks = await _get('/workbench/tasks')),
      grab(() async => _instances = await _get('/workbench/instances')),
    ];
    await Future.wait(requests);

    if (!mounted) return;
    setState(() {
      _busy = false;
      _requestCount = requests.length;
      _failedCount = failed;
      if (failed == 0) {
        _syncedAt = DateTime.now();
        _snapshotTimes[widget.server] = _syncedAt!;
        _fromCache = false;
      } else if (failed < requests.length || _snap.isNotEmpty) {
        _fromCache = true;
      } else {
        _error = '连不上 OAS（${widget.server}）';
      }
    });
  }

  Future<void> _reloadSouls() async {
    final standard = _standard;
    final revision = _profileRevision;
    setState(() => _souls = _snap['/workbench/souls?standard=${Uri.encodeQueryComponent(standard)}']);
    try {
      final Map<String, dynamic> d = await _get(
          '/workbench/souls?standard=${Uri.encodeQueryComponent(standard)}');
      if (!mounted || standard != _standard || revision != _profileRevision) return;
      setState(() => _souls = d);
    } catch (error) {
      if (standard == _standard) _notify(_requestError(error));
    }
  }

  Future<void> _reloadShards() async {
    if (!_canAct) return;
    final request = ++_shardRequest;
    setState(() => _matrix = null);
    try {
      final String q = Uri.encodeQueryComponent(_shardQuery);
      final String target = Uri.encodeQueryComponent(_shardTarget);
      final values = await Future.wait([
        _get('/workbench/shards?q=$q', cache: q.isEmpty),
        _get('/workbench/shards/matrix?name=$target', cache: target.isEmpty),
      ]);
      if (!mounted || request != _shardRequest) return;
      setState(() {
        _shards = values[0];
        _matrix = values[1];
      });
    } catch (error) {
      if (request == _shardRequest) _notify(_requestError(error));
    }
  }

  Future<void> _runPanel() => _runAction(() async {
        final name = _shikigamiCtrl.text.trim();
        if (name.isEmpty) throw const FormatException('请填写式神名或编号');
        final minSpeed = _minSpeedCtrl.text.trim();
        setState(() => _panelResult = null);
        final r = await _post('/workbench/panel/optimize', {
          'name': name,
          'metric': _metricCtrl.text.trim(),
          if (minSpeed.isNotEmpty)
            'constraints': {'speed': [_positiveNumber(minSpeed), null]},
        });
        if (mounted) setState(() => _panelResult = r);
      });

  double _positiveNumber(String value) {
    final result = double.tryParse(value);
    if (result == null || !result.isFinite || result < 0) {
      throw const FormatException('速度必须是非负数');
    }
    return result;
  }

  void _checkMutation(Map<String, dynamic> result) {
    if (result['ok'] != true) {
      throw FormatException(_s(result['error'] ?? result['reason'] ?? '操作失败'));
    }
  }

  Future<void> _switchProfile(String path, Object data) async {
    _checkMutation(await _post(path, data));
    if (!mounted) return;
    setState(() {
      _profileRevision++;
      _shardRequest++;
      _snap.clear();
      _snapshotTimes.remove(widget.server);
      _syncedAt = null;
      _fromCache = false;
      _overview = _souls = _roster = _headTail = _trend = null;
      _shards = _matrix = _guild = _tasks = _profiles = null;
      _panelResult = _speedResult = null;
    });
    await _loadAll();
  }

  Future<void> _importArchive() => _runAction(() async {
        final selected = await FilePicker.platform.pickFiles(
            type: FileType.custom, allowedExtensions: ['json']);
        final path = selected?.files.single.path;
        if (path == null || !mounted) return;
        final contents = await File(path).readAsString();
        await _switchProfile('/workbench/profiles/import',
            jsonDecode(contents.replaceFirst('\uFEFF', '')) as Object);
        _notify('已导入档案');
      });

  Future<void> _exportArchive() => _runAction(() async {
        final data = await _get('/workbench/profiles/export', cache: false);
        if (!mounted) return;
        final path = await FilePicker.platform.saveFile(
            dialogTitle: '导出工作台档案',
            fileName: 'workbench-profile.json',
            type: FileType.custom,
            allowedExtensions: ['json']);
        if (path == null) return;
        await File(path).writeAsString(const JsonEncoder.withIndent('  ').convert(data));
        _notify('已导出档案');
      });

  Future<void> _syncArchive(List<dynamic> available) => _runAction(() async {
        final profiles = available.map(_map).where((p) => p['has_snapshot'] != false).toList();
        if (profiles.isEmpty) throw const FormatException('平安志没有可同步的角色快照');
        final String? id = profiles.length == 1
            ? _s(profiles.single['id'])
            : await showDialog<String>(
                context: context,
                builder: (context) => SimpleDialog(
                  title: const Text('选择要同步的角色'),
                  children: [
                    for (final p in profiles)
                      SimpleDialogOption(
                        onPressed: () => Navigator.pop(context, _s(p['id'])),
                        child: Text(_profileLabel(p)),
                      ),
                  ],
                ),
              );
        if (id == null || !mounted) return;
        await _switchProfile('/workbench/profiles/sync', {'id': id});
        _notify('已同步平安志快照');
      });

  String _profileLabel(Map<String, dynamic> profile) {
    final server = _s(profile['server']);
    return server.isEmpty ? _s(profile['name']) : '${profile['name']} · $server';
  }

  Future<void> _sample() => _runAction(() async {
        _checkMutation(await _post('/workbench/monitor/sample', {'standard': _standard}));
        if (!mounted) return;
        await _loadAll();
        _notify('已记录监控采样');
      });

  Future<void> _draft(String kind) => _runAction(() async {
        _checkMutation(await _post('/workbench/tasks/draft', {'kind': kind, 'standard': _standard}));
        if (!mounted) return;
        await _loadAll();
        _notify('已保存任务草稿');
      });

  Future<void> _previewSpeed() => _runAction(() async {
        final speed = _speedCtrl.text.trim();
        final team = _teamCtrl.text.split(RegExp(r'[，,\s]+')).where((s) => s.isNotEmpty).toList();
        final data = await _post('/workbench/speed-preview', {
          'name': _shikigamiCtrl.text.trim(),
          if (speed.isNotEmpty) 'speed': _positiveNumber(speed),
          'team': [
            for (var i = 0; i < team.length; i++)
              {'name': '队友 ${i + 1}', 'speed': _positiveNumber(team[i])},
          ],
        });
        if (mounted) setState(() => _speedResult = data);
      });

  void _jump(int i) {
    final BuildContext? ctx = _anchors[i].currentContext;
    if (ctx == null) return;
    Scrollable.ensureVisible(ctx,
        duration: const Duration(milliseconds: 320),
        curve: Curves.easeOutCubic,
        alignment: 0.02);
  }

  // ── 骨架 ────────────────────────────────────────────────────

  @override
  Widget build(BuildContext context) {
    final OasTone t = OasTone.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Padding(
          padding: const EdgeInsets.only(bottom: 10),
          child: Row(
            children: <Widget>[
              _statusPill(t),
              const Spacer(),
              if (_fromCache && _syncedAt != null)
                Padding(
                  padding: const EdgeInsets.only(right: 10),
                  child: Text(
                    '缓存于 ${_hhmm(_syncedAt!)}',
                    style: TextStyle(color: t.gold, fontSize: 12),
                  ),
                ),
              if (_error != null)
                Padding(
                  padding: const EdgeInsets.only(right: 10),
                  child: Text(_error!,
                      style: TextStyle(color: t.vermilion, fontSize: 12)),
                ),
              OutlinedButton.icon(
                onPressed: _canAct ? _loadAll : null,
                icon: const Icon(Icons.refresh, size: 16),
                label: Text(_busy ? '刷新中…' : '刷新'),
              ),
            ],
          ),
        ),
        _chipBar(t),
        const SizedBox(height: 4),
        Expanded(
          // 常驻各段，顶部导航可以直接定位锚点。
          child: SingleChildScrollView(
            controller: _scroll,
            padding: const EdgeInsets.only(bottom: 24),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                _anchor(0, _overviewSection(t)),
                _anchor(1, _soulsSection(t)),
                _anchor(2, _panelSection(t)),
                _anchor(3, _headTailSection(t)),
                _anchor(4, _activitiesSection(t)),
                _anchor(5, _rosterSection(t)),
                _anchor(6, _assetsSection(t)),
                _anchor(7, _shardsSection(t)),
                _anchor(8, _guildSection(t)),
                _anchor(9, _profilesSection(t)),
                _anchor(10, _tasksSection(t)),
                _anchor(11, _speedSection(t)),
                _anchor(12, _toolsSection(t)),
              ],
            ),
          ),
        ),
      ],
    );
  }

  Widget _anchor(int i, Widget child) => Column(
        key: _anchors[i],
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[child],
      );

  Widget _statusPill(OasTone t) {
    final bool ok = _error == null && !_fromCache;
    final Color c = ok ? t.jade : (_fromCache ? t.gold : t.vermilion);
    final String text = _busy
        ? '同步中…'
        : (_error != null
            ? '未连接'
            : (_fromCache
                ? (_failedCount == _requestCount ? '离线缓存' : '部分离线 · $_failedCount 项')
                : 'OAS · ${widget.server.replaceFirst('http://', '')}'));
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
      decoration: BoxDecoration(
        color: c.withOpacity(0.10),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: c.withOpacity(0.4)),
      ),
      child: Row(children: <Widget>[
        Container(
            width: 6,
            height: 6,
            decoration: BoxDecoration(color: c, shape: BoxShape.circle)),
        const SizedBox(width: 6),
        Text(text, style: TextStyle(fontSize: 11.5, color: c)),
      ]),
    );
  }

  String _hhmm(DateTime x) =>
      '${x.hour.toString().padLeft(2, '0')}:${x.minute.toString().padLeft(2, '0')}';

  Widget _chipBar(OasTone t) {
    return SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      child: Row(children: <Widget>[
        for (int i = 0; i < _sections.length; i++)
          Padding(
            padding: const EdgeInsets.only(right: 8),
            child: OutlinedButton(
              onPressed: () => _jump(i),
              style: OutlinedButton.styleFrom(
                padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 0),
                minimumSize: const Size(0, 32),
                side: BorderSide(color: t.line),
                foregroundColor: t.inkSoft,
              ),
              child: Text(_sections[i], style: const TextStyle(fontSize: 12.5)),
            ),
          ),
      ]),
    );
  }

  Widget _panel(OasTone t, String title,
      {String? trailing, EdgeInsets? padding, required Widget child}) {
    return Container(
      width: double.infinity,
      padding: padding ?? const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: t.surface,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: t.line),
      ),
      child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            if (title.isNotEmpty) ...<Widget>[
              Row(children: <Widget>[
                Text(title, style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600, color: t.ink)),
                const Spacer(),
                if (trailing != null)
                  Flexible(
                    child: Text(trailing,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(fontSize: 11.5, color: t.inkDim)),
                  ),
              ]),
              const SizedBox(height: 8),
            ],
            child,
          ]),
    );
  }

  Widget _sectionTitle(OasTone t, String title, {String? trailing}) {
    return Padding(
      padding: const EdgeInsets.only(top: 18, bottom: 8),
      child: Row(children: <Widget>[
        Container(
            width: 3,
            height: 14,
            decoration: BoxDecoration(
                color: t.jade, borderRadius: BorderRadius.circular(2))),
        const SizedBox(width: 8),
        Text(title,
            style: TextStyle(
                fontSize: 14, fontWeight: FontWeight.w700, color: t.ink)),
        if (trailing != null) ...<Widget>[
          const SizedBox(width: 10),
          Expanded(
            child: Text(trailing,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(fontSize: 11.5, color: t.inkDim)),
          ),
        ] else
          const Spacer(),
      ]),
    );
  }

  Widget _stat(OasTone t, String label, String value, {String? unit}) {
    return Expanded(
      child: Container(
        padding: const EdgeInsets.fromLTRB(12, 10, 12, 10),
        decoration: BoxDecoration(
          color: t.surface,
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: t.line),
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(value,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(
                  fontFamily: 'KaiTi',
                  fontSize: 21,
                  fontWeight: FontWeight.w700,
                  color: t.ink)),
          const SizedBox(height: 3),
          Text(unit == null ? label : '$label · $unit',
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(fontSize: 11, color: t.inkDim)),
        ]),
      ),
    );
  }

  // ── ① 概览 ──────────────────────────────────────────────────

  Widget _overviewSection(OasTone t) {
    final Map<String, dynamic> d = _map(_overview);
    final Map<String, dynamic> profile = _map(d['profile']);
    final Map<String, dynamic> assets = _map(d['assets']);
    final Map<String, dynamic> roster = _map(d['roster']);
    final Map<String, dynamic> tasks = _map(d['recent_tasks']);
    final Map<String, dynamic> monitor = _map(d['monitor']);
    final Map<String, dynamic> tr = _map(_trend);
    final List<dynamic> counts = _list(tr['soul_count']);
    final int maxV = counts
        .map((Object? e) => _i(e))
        .fold<int>(1, (int a, int b) => b > a ? b : a);

    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      _sectionTitle(t, '概览',
          trailing: _s(profile['name'])),
      Row(children: <Widget>[
        _stat(t, '当前档案', _s(profile['name']).isEmpty ? '未建立' : _s(profile['name'])),
        const SizedBox(width: 10),
        _stat(t, '御魂总数', '${_i(assets['total'])}', unit: '件'),
        const SizedBox(width: 10),
        _stat(t, '度档', _maturity(assets['maturity'])),
        const SizedBox(width: 10),
        _stat(t, '式神图鉴', '${_i(roster['owned_types'])} / ${_i(roster['catalog_total'])}', unit: '种'),
        const SizedBox(width: 10),
        _stat(t, '任务记录', '${_i(tasks['total'])}', unit: '条'),
        const SizedBox(width: 10),
        _stat(t, '监控点', '${_i(monitor['points'])}', unit: '项'),
      ]),
      const SizedBox(height: 12),
      Row(crossAxisAlignment: CrossAxisAlignment.start, children: <Widget>[
        Expanded(
          flex: 3,
          child: _panel(t, '御魂增量', trailing: '采样 ${_i(tr['days'])} 天',
            child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: <Widget>[
              Text('${_i(_map(tr['latest'])['soul_count'])}',
                  style: TextStyle(fontFamily: 'KaiTi', fontSize: 26, color: t.ink)),
              const SizedBox(width: 10),
              Padding(
                padding: const EdgeInsets.only(bottom: 4),
                child: Text(tr['soul_delta'] == null ? '至少需两天采样' : '区间增量 ${tr['soul_delta']}',
                    style: TextStyle(fontSize: 11.5, color: t.inkDim)),
              ),
              const Spacer(),
              if (counts.isNotEmpty)
                Row(crossAxisAlignment: CrossAxisAlignment.end, children: <Widget>[
                  for (int i = 0; i < counts.length; i++) ...<Widget>[
                    Container(
                      width: 14,
                      height: 6 + 36 * (_i(counts[i]) / maxV),
                      decoration: BoxDecoration(
                          color: i == counts.length - 1 ? t.gold : t.goldHi,
                          borderRadius: BorderRadius.circular(2)),
                    ),
                    if (i != counts.length - 1) const SizedBox(width: 5),
                  ],
                ]),
            ]),
          ),
        ),
        const SizedBox(width: 12),
        Expanded(
          flex: 2,
          child: _panel(t, '监控点', trailing: _counts(monitor['by_kind']),
            child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: <Widget>[
              Text('${_i(monitor['points'])}',
                  style: TextStyle(fontFamily: 'KaiTi', fontSize: 26, color: t.jade)),
              const SizedBox(width: 6),
              Padding(
                padding: const EdgeInsets.only(bottom: 4),
                child: Text('条采样记录', style: TextStyle(fontSize: 11.5, color: t.inkDim)),
              ),
            ]),
          ),
        ),
      ]),
      const SizedBox(height: 8),
      OutlinedButton.icon(
        onPressed: _canAct ? _sample : null,
        icon: const Icon(Icons.timeline, size: 16),
        label: const Text('立即采样'),
      ),
    ]);
  }

  // ── ② 御魂分析 ──────────────────────────────────────────────

  Widget _soulsSection(OasTone t) {
    final Map<String, dynamic> d = _map(_souls);
    final Map<String, dynamic> byDecision = _map(d['by_decision']);
    final List<dynamic> rows = _list(d['results']);
    final int total = _i(d['count']);
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      _sectionTitle(t, '御魂分析',
          trailing: '共 $total 条 · 丢弃 ${_i(byDecision['discard'])} / 保留 ${_i(byDecision['keep'])} / 观察 ${_i(byDecision['observe'])}'),
      Wrap(spacing: 8, runSpacing: 6, children: <Widget>[
        for (final (String label, String value) in _standards)
          _chip(t, label, _standard == value, () {
            if (!_canAct || _standard == value) return;
            setState(() => _standard = value);
            _reloadSouls();
          }),
      ]),
      const SizedBox(height: 10),
      _panel(t, '', padding: const EdgeInsets.fromLTRB(12, 8, 12, 8), child: Column(children: <Widget>[
        _tableHead(t, const <String>['#', '命中规则', '分数', '决策', '属性明细'],
            const <int>[1, 4, 1, 1, 6]),
        if (rows.isEmpty)
          _empty(t, '这个标准下没有御魂记录')
        else
          for (int i = 0; i < rows.length && i < 60; i++) ...<Widget>[
            _soulRow(t, _map(rows[i])),
            Divider(color: t.line, height: 1),
          ],
        if (rows.length > 60)
          Padding(padding: const EdgeInsets.only(top: 6),
            child: Text('只列前 60 条（共 $total 条）', style: TextStyle(fontSize: 11, color: t.inkDim))),
      ])),
    ]);
  }

  Widget _chip(OasTone t, String label, bool on, VoidCallback onTap) {
    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(999),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
        decoration: BoxDecoration(
          color: on ? t.vermilion : Colors.transparent,
          borderRadius: BorderRadius.circular(999),
          border: Border.all(color: on ? t.vermilion : t.line),
        ),
        child: Text(label,
            style: TextStyle(fontSize: 12, color: on ? Colors.white : t.inkSoft)),
      ),
    );
  }

  Widget _soulRow(OasTone t, Map<String, dynamic> r) {
    final String decision = _s(r['decision']);
    final String detail = _map(r['breakdown'])
        .entries
        .map((e) => '${e.key}:${_s(e.value)}')
        .join('  ');
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Row(children: <Widget>[
        Expanded(flex: 1, child: Text('${_i(r['idx'])}', style: TextStyle(fontSize: 11, color: t.inkDim))),
        Expanded(flex: 4, child: Text(_s(r['rule_name']), style: TextStyle(fontSize: 12.5, color: t.ink))),
        Expanded(flex: 1, child: Text(_num(r['score']),
            style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700,
                color: decision == 'keep' ? t.jade : t.ink))),
        Expanded(flex: 1, child: Text(_decisionZh(decision),
            style: TextStyle(fontSize: 11.5, color: _decisionColor(t, decision)))),
        Expanded(flex: 6, child: Text(detail,
            maxLines: 1, overflow: TextOverflow.ellipsis,
            style: TextStyle(fontSize: 11, color: t.inkDim))),
      ]),
    );
  }

  String _decisionZh(String d) =>
      d == 'keep' ? '保留' : (d == 'observe' ? '观察' : '丢弃');

  Color _decisionColor(OasTone t, String d) =>
      d == 'keep' ? t.jade : (d == 'observe' ? t.gold : t.vermilion);

  Widget _tableHead(OasTone t, List<String> cols, List<int> flexes) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 6),
      child: Row(children: <Widget>[
        for (int i = 0; i < cols.length; i++)
          Expanded(
              flex: flexes[i],
              child: Text(cols[i],
                  style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w600, color: t.inkSoft))),
      ]),
    );
  }

  // ── ③ 面板计算 ──────────────────────────────────────────────

  Widget _panelSection(OasTone t) {
    final Map<String, dynamic> r = _map(_panelResult);
    final bool ok = r['ok'] == true;
    final Map<String, dynamic> panel = _map(r['panel']);
    final List<dynamic> picks = _list(r['picks']);
    final List<dynamic> ups = _list(r['upgrades']);
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      _sectionTitle(t, '面板计算 / 提升'),
      Wrap(spacing: 10, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: <Widget>[
        _field(_shikigamiCtrl, '式神名或编号', width: 152),
        _field(_metricCtrl, '目标指标', width: 170),
        _field(_minSpeedCtrl, '最低速度（可选）', width: 132),
        FilledButton.icon(
          onPressed: _canAct ? _runPanel : null,
          icon: const Icon(Icons.calculate_outlined, size: 16),
          label: const Text('计算配装'),
        ),
        if (ok)
          Text('指标 ${_num(r['metric_value'])}',
              style: TextStyle(fontSize: 12.5, color: t.jade)),
      ]),
      if (r.isNotEmpty && !ok)
        Padding(padding: const EdgeInsets.only(top: 8),
          child: Text('计算失败：${r['error'] ?? r['reason'] ?? ''}',
              style: TextStyle(fontSize: 12, color: t.vermilion))),
      if (ok) ...<Widget>[
        const SizedBox(height: 10),
        _panel(t, '面板', child: Wrap(spacing: 22, runSpacing: 6, children: <Widget>[
          for (final MapEntry<String, String> e in _panelFields.entries)
            Text('${e.value} ${_num(panel[e.key])}',
                style: TextStyle(fontSize: 12, color: t.inkSoft)),
        ])),
        const SizedBox(height: 10),
        _panel(t, '推荐配装', child: Column(children: <Widget>[
          for (final Object? raw in picks)
            if (raw is Map)
              _kv(t, '${_i(_map(raw)['slot'])} 号位',
                  '${_s(_map(raw)['set'])} · ${_attr(_map(raw)['main'])}'),
        ])),
        const SizedBox(height: 10),
        _panel(t, '提升方向', child: Column(children: <Widget>[
          if (ups.isEmpty)
            Text('候选中没有可提高指标的单件替换',
                style: TextStyle(fontSize: 12, color: t.inkDim))
          else
            for (final Object? raw in ups)
              if (raw is Map)
                _kv(t, '${_i(_map(raw)['slot'])} 号位',
                    '${_s(_map(raw)['from'])} → ${_s(_map(raw)['to'])} +${_num(_map(raw)['gain'])}'),
        ])),
      ],
    ]);
  }

  Widget _kv(OasTone t, String k, String v) => Padding(
        padding: const EdgeInsets.only(bottom: 5),
        child: Row(children: <Widget>[
          SizedBox(width: 70, child: Text(k, style: TextStyle(fontSize: 12, color: t.inkDim))),
          Expanded(child: Text(v, style: TextStyle(fontSize: 12.5, color: t.ink))),
        ]),
      );

  // ── ④ 头尾脚 ────────────────────────────────────────────────

  Widget _headTailSection(OasTone t) {
    final Map<String, dynamic> d = _map(_headTail);
    const List<(String, String)> names = <(String, String)>[
      ('head', '头'),
      ('tail', '尾'),
      ('foot', '脚'),
    ];
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      _sectionTitle(t, '头 / 尾 / 脚'),
      Row(children: <Widget>[
        for (int i = 0; i < names.length; i++) ...<Widget>[
          Expanded(child: _panel(t, names[i].$2, child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Text('${_i(_map(d[names[i].$1])['slot'])} 号位 · 候选 ${_i(_map(d[names[i].$1])['candidates'])} 件',
                  style: TextStyle(fontSize: 11.5, color: t.inkDim)),
              const SizedBox(height: 6),
              for (final Object? raw in _list(_map(d[names[i].$1])['top']).take(5))
                if (raw is Map)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 3),
                    child: Row(children: <Widget>[
                      SizedBox(width: 46, child: Text(_num(_map(raw)['score']),
                          style: TextStyle(fontSize: 11.5, color: t.gold))),
                      Expanded(child: Text('${_s(_map(raw)['set_id'])} · ${_attr(_map(raw)['main'])}',
                          maxLines: 1, overflow: TextOverflow.ellipsis,
                          style: TextStyle(fontSize: 11.5, color: t.ink))),
                    ]),
                  ),
            ],
          ))),
          if (i != names.length - 1) const SizedBox(width: 12),
        ],
      ]),
    ]);
  }

  // ── ⑤ 活动 / 每周 ───────────────────────────────────────────

  Widget _activitiesSection(OasTone t) {
    final Map<String, dynamic> d = _map(_activities);
    final Map<String, dynamic> report = _map(d['report']);
    final List<dynamic> rows = _list(report['rows']);
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      _sectionTitle(t, '活动 / 每周任务',
          trailing: '共 ${_i(report['total'])} 条 · 状态 ${_counts(report['by_status'])}'),
      _panel(t, '', padding: const EdgeInsets.fromLTRB(12, 8, 12, 8), child: Column(children: <Widget>[
        _tableHead(t, const <String>['状态', '活动', '剩余(小时)', '标签'], const <int>[1, 5, 1, 3]),
        if (rows.isEmpty)
          _empty(t, '没有活动数据（未检测到本地活动包）')
        else
          for (final Object? raw in rows)
            if (raw is Map)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 5),
                child: Row(children: <Widget>[
                  Expanded(flex: 1, child: Text(
                      _s(_map(raw)['status']) == 'active' ? '进行中' : (_s(_map(raw)['status']) == 'expired' ? '已过期' : '未知'),
                      style: TextStyle(fontSize: 11.5,
                          color: _s(_map(raw)['status']) == 'active' ? t.jade : t.inkDim))),
                  Expanded(flex: 5, child: Text(_s(_map(raw)['title']),
                      maxLines: 1, overflow: TextOverflow.ellipsis,
                      style: TextStyle(fontSize: 12.5, color: t.ink))),
                  Expanded(flex: 1, child: Text('${_map(raw)['hours_left'] ?? '-'}',
                      style: TextStyle(fontSize: 11.5, color: t.inkDim))),
                  Expanded(flex: 3, child: Text(
                      _list(_map(raw)['tags']).map((Object? e) => _s(e)).join(' / '),
                      maxLines: 1, overflow: TextOverflow.ellipsis,
                      style: TextStyle(fontSize: 11, color: t.inkDim))),
                ]),
              ),
      ])),
    ]);
  }

  // ── ⑥ 式神录 ────────────────────────────────────────────────

  Widget _rosterSection(OasTone t) {
    const List<String> rarities = <String>['全部', 'SP', 'SSR', 'SR', 'R', 'N', 'UR', '素材', '?'];
    final Map<String, dynamic> d = _map(_roster);
    final String q = _rosterCtrl.text.trim();
    final List<Map<String, dynamic>> filtered = <Map<String, dynamic>>[];
    for (final Object? raw in _list(d['rows'])) {
      if (raw is! Map) continue;
      final Map<String, dynamic> r = Map<String, dynamic>.from(raw);
      if (_rarity != '全部' && _s(r['rarity']) != _rarity) continue;
      if (q.isNotEmpty && !_s(r['name']).contains(q) && !_s(r['id']).contains(q)) continue;
      filtered.add(r);
    }
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      _sectionTitle(t, '式神录',
          trailing: '图鉴 ${_i(d['owned_types'])} / ${_i(d['catalog_total'])} · ${_i(d['owned'])} 个实例'),
      Row(children: <Widget>[
        for (final String r in rarities) ...<Widget>[
          _chip(t, r, _rarity == r, () => setState(() => _rarity = r)),
          const SizedBox(width: 6),
        ],
        const SizedBox(width: 8),
        Expanded(
          child: SizedBox(
            height: 34,
            child: TextField(
              controller: _rosterCtrl,
              onChanged: (_) => setState(() {}),
              decoration: InputDecoration(
                  isDense: true,
                  prefixIcon: const Icon(Icons.search, size: 16),
                  hintText: '搜式神名或编号',
                  suffixText: '命中 ${filtered.length}'),
              style: const TextStyle(fontSize: 12.5),
            ),
          ),
        ),
      ]),
      const SizedBox(height: 10),
      _panel(t, '', padding: const EdgeInsets.fromLTRB(12, 6, 12, 6), child: Column(children: <Widget>[
        if (filtered.isEmpty)
          _empty(t, '没有匹配的式神')
        else
          for (final Map<String, dynamic> r in filtered.take(120))
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 3),
              child: Row(children: <Widget>[
                SizedBox(width: 56, child: Text(_s(r['rarity']),
                    style: TextStyle(fontSize: 11.5, color: _rarityColor(t, _s(r['rarity']))))),
                Expanded(child: Text(_s(r['name']),
                    maxLines: 1, overflow: TextOverflow.ellipsis,
                    style: TextStyle(fontSize: 12.5, color: t.ink))),
                SizedBox(width: 110, child: Text('Lv ${_i(r['level'])} · ${_i(r['star'])} 星',
                    style: TextStyle(fontSize: 11.5, color: t.inkSoft))),
                SizedBox(width: 66, child: Text(r['awakened'] == true ? '已觉醒' : '未觉醒',
                    style: TextStyle(fontSize: 11.5,
                        color: r['awakened'] == true ? t.jade : t.inkDim))),
                SizedBox(width: 52, child: Text('#${_s(r['id'])}',
                    style: TextStyle(fontSize: 10.5, color: t.inkDim))),
              ]),
            ),
        if (filtered.length > 120)
          Padding(padding: const EdgeInsets.only(top: 6),
            child: Text('只显示前 120 位，用搜索缩小范围',
                style: TextStyle(fontSize: 11, color: t.inkDim))),
      ])),
    ]);
  }

  Color _rarityColor(OasTone t, String rarity) {
    if (rarity == 'SSR' || rarity == 'UR') return t.gold;
    if (rarity == 'SP') return t.vermilion;
    if (rarity == 'SR') return t.goldHi;
    return t.inkDim;
  }

  // ── ⑦ 资产 ──────────────────────────────────────────────────

  Widget _assetsSection(OasTone t) {
    final Map<String, dynamic> a = _map(_map(_overview)['assets']);
    final Map<String, dynamic> slots = _map(a['by_slot']);
    final Map<String, dynamic> sets = _map(a['by_set']);
    final Map<String, dynamic> quality = _map(a['by_quality']);
    final currencies = _map(a['currencies']);
    final Map<String, dynamic> delta = _map(a['currencies_delta']);
    final Map<String, dynamic> prevDelta = _map(delta['prev']);
    final int deltaPoints = _i(delta['points']);
    final String curAt =
        '${a['currencies_at'] ?? ''}'.replaceAll('T', ' ').split('.').first;
    final Map<String, dynamic> realm = _map(a['realm_cards']);
    final Map<String, dynamic> ar = _map(a['account_resources']);
    final Map<String, dynamic> extraRes = _map(ar['resources']);
    final List<dynamic> buffs = _list(ar['buffs']);
    const currencyLabels = {
      'jade': '勾玉', 'coin': '金币', 's_jade': '魂玉', 'action_point': '体力',
      'auto_point': '樱饼', 'mystery_amulet': '神秘的符咒', 'gold_ofuda': '金符咒',
      'broken_amulet': '破碎的符咒', 'honor': '荣誉', 'medal': '勋章', 'contrib': '贡献',
      'scale': '千纸鹤·白', 'reverse_scale': '千纸鹤·黑', 'skin_token': '皮肤券',
      'sp_skin_token': 'SP 皮肤券', 'demon_soul': '妖怪之魂', 'realm_raid_pass': '结界挑战券',
    };
    String deltaText(String key) {
      if (!prevDelta.containsKey(key)) return '';
      final int v = _i(prevDelta[key]);
      if (v == 0) return ' 持平';
      return v > 0 ? ' ↑+${_i(v)}' : ' ↓${_i(v)}';
    }

    String leftText(Object? endsAt) {
      final double sec = double.tryParse('$endsAt') ?? 0;
      if (sec <= 0) return '—';
      final int ms = (sec * 1000).round() - DateTime.now().millisecondsSinceEpoch;
      if (ms <= 0) return '已结束';
      return '${ms ~/ 3600000} 小时 ${(ms % 3600000) ~/ 60000} 分';
    }
    final List<MapEntry<String, dynamic>> top = sets.entries.toList()
      ..sort((x, y) => _i(y.value).compareTo(_i(x.value)));
    final int maxSlot =
        slots.values.map((dynamic v) => _i(v)).fold<int>(1, (int x, int y) => y > x ? y : x);
    final int maxSet = top.isEmpty ? 1 : _i(top.first.value);
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      _sectionTitle(t, '资产',
          trailing: '御魂 ${_i(a['total'])} 件 · 套装 ${sets.length} 种 · 号位 ${slots.length}/6'),
      Row(crossAxisAlignment: CrossAxisAlignment.start, children: <Widget>[
        Expanded(flex: 3, child: _panel(t, '按号位', child: Column(children: <Widget>[
          for (int i = 1; i <= 6; i++)
            Padding(
              padding: const EdgeInsets.only(bottom: 7),
              child: Row(children: <Widget>[
                SizedBox(width: 58, child: Text('$i 号位', style: TextStyle(fontSize: 11.5, color: t.inkSoft))),
                SizedBox(width: 46, child: Text('${_i(slots['$i'] ?? slots[i])}',
                    style: TextStyle(fontSize: 11.5, color: t.ink))),
                Expanded(child: _bar(t, _i(slots['$i'] ?? slots[i]) / maxSlot, t.gold)),
              ]),
            ),
        ]))),
        const SizedBox(width: 12),
        Expanded(flex: 4, child: _panel(t, '套装 Top 12', child: Column(children: <Widget>[
          for (final MapEntry<String, dynamic> e in top.take(12))
            Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: Row(children: <Widget>[
                SizedBox(width: 90, child: Text(e.key, maxLines: 1, overflow: TextOverflow.ellipsis,
                    style: TextStyle(fontSize: 11.5, color: t.inkSoft))),
                SizedBox(width: 42, child: Text('${_i(e.value)}', style: TextStyle(fontSize: 11.5, color: t.ink))),
                Expanded(child: _bar(t, _i(e.value) / maxSet, t.jade)),
              ]),
            ),
        ]))),
        const SizedBox(width: 12),
        Expanded(flex: 2, child: _panel(t, '星级分布', child: Column(children: <Widget>[
          for (final MapEntry<String, dynamic> e in quality.entries)
            _kv(t, '${e.key} 星', '${_i(e.value)} 件'),
        ]))),
      ]),
      const SizedBox(height: 8),
      _panel(t, curAt.isEmpty ? '账户货币' : '账户货币 · 更新于 $curAt',
          child: currencies.isEmpty
              ? _empty(t, '快照未包含货币余额')
              : Column(crossAxisAlignment: CrossAxisAlignment.start, children: <Widget>[
                  Wrap(spacing: 18, runSpacing: 8, children: <Widget>[
                    for (final MapEntry<String, dynamic> e in currencies.entries)
                      Text('${currencyLabels[e.key] ?? e.key} ${_i(e.value)}${deltaText(e.key)}',
                          style: TextStyle(fontSize: 12, color: t.ink)),
                  ]),
                  Padding(
                    padding: const EdgeInsets.only(top: 6),
                    child: Text(
                        prevDelta.isEmpty
                            ? '数据源：平安志采集快照 · 本地历史 $deltaPoints 个采样点 · 还需要第 2 次采集才有环比'
                            : '数据源：平安志采集快照 · 本地历史 $deltaPoints 个采样点',
                        style: TextStyle(fontSize: 10.5, color: t.inkDim)),
                  ),
                ])),
      if (realm.isNotEmpty) ...[
        const SizedBox(height: 8),
        Row(children: <Widget>[
          for (final String slot in const <String>['own', 'foster'])
            if (_map(realm[slot]).isNotEmpty) ...[
              Expanded(
                child: _panel(
                    t,
                    slot == 'own' ? '己方结界' : '寄养结界',
                    child: Column(children: <Widget>[
                      _kv(t, '剩余', leftText(_map(realm[slot])['ends_at'])),
                      _kv(t, '预计勾玉', '${_i(_map(realm[slot])['expected_jade'])}'),
                      _kv(t, '预计体力', '${_i(_map(realm[slot])['expected_stamina'])}'),
                    ])),
              ),
              const SizedBox(width: 8),
            ],
        ]),
      ],
      if (extraRes.isNotEmpty || buffs.isNotEmpty) ...[
        const SizedBox(height: 8),
        Row(crossAxisAlignment: CrossAxisAlignment.start, children: <Widget>[
          if (extraRes.isNotEmpty)
            Expanded(
              flex: 3,
              child: _panel(t, '道具 / 门票',
                  child: Column(children: <Widget>[
                    for (final MapEntry<String, dynamic> e in extraRes.entries)
                      _kv(t, e.key, '${_i(e.value)}'),
                  ])),
            ),
          if (extraRes.isNotEmpty && buffs.isNotEmpty) const SizedBox(width: 8),
          if (buffs.isNotEmpty)
            Expanded(
              flex: 4,
              child: _panel(t, '加成状态 · 签到 ${_i(ar['sign_days'])} 天',
                  child: Column(children: <Widget>[
                    for (final dynamic b in buffs)
                      _kv(
                          t,
                          '${_map(b)['label']}${_map(b)['paused'] == true ? '（暂停中）' : ''}',
                          leftText(_map(b)['remaining_seconds'])),
                  ])),
            ),
        ]),
      ],
      PazCatalogBlock(server: widget.server),
    ]);
  }

  Widget _bar(OasTone t, double factor, Color color) {
    return Container(
      height: 8,
      alignment: Alignment.centerLeft,
      decoration: BoxDecoration(
          color: t.surfaceAlt, borderRadius: BorderRadius.circular(4)),
      child: FractionallySizedBox(
        widthFactor: factor.clamp(0.02, 1.0),
        heightFactor: 1,
        child: Container(
            decoration: BoxDecoration(
                color: color, borderRadius: BorderRadius.circular(4))),
      ),
    );
  }

  // ── ⑧ 碎片 ──────────────────────────────────────────────────

  Widget _shardsSection(OasTone t) {
    final Map<String, dynamic> d = _map(_shards);
    final List<dynamic> rows = _list(d['rows']);
    final Map<String, dynamic> m = _map(_matrix);
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      _sectionTitle(t, '碎片', trailing: '命中 ${_i(d['hits'])} 条'),
      Row(children: <Widget>[
        SizedBox(
          width: 300,
          child: SizedBox(
            height: 34,
            child: TextField(
              controller: _shardCtrl,
              onSubmitted: (String v) {
                if (!_canAct) return;
                _shardQuery = v.trim();
                _shardTarget = _shardQuery;
                _reloadShards();
              },
              decoration: const InputDecoration(
                  isDense: true,
                  prefixIcon: Icon(Icons.search, size: 16),
                  hintText: '式神名 / 碎片名（留空看全部）'),
              style: const TextStyle(fontSize: 12.5),
            ),
          ),
        ),
        const SizedBox(width: 10),
        OutlinedButton(
          onPressed: !_canAct ? null : () {
            _shardQuery = _shardCtrl.text.trim();
            _shardTarget = _shardQuery;
            _reloadShards();
          },
          child: const Text('查询碎片'),
        ),
      ]),
      const SizedBox(height: 10),
      _panel(t, '', padding: const EdgeInsets.fromLTRB(12, 8, 12, 8), child: Column(children: <Widget>[
        _tableHead(t, const <String>['稀有度', '式神', '编号', '碎片', '拥有'], const <int>[1, 5, 1, 1, 1]),
        if (rows.isEmpty)
          _empty(t, '没有碎片记录')
        else
          for (final Object? raw in rows.take(50))
            if (raw is Map)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 4),
                child: Row(children: <Widget>[
                  Expanded(flex: 1, child: Text(_s(_map(raw)['rarity']),
                      style: TextStyle(fontSize: 11.5, color: _rarityColor(t, _s(_map(raw)['rarity']))))),
                  Expanded(flex: 5, child: Align(
                    alignment: Alignment.centerLeft,
                    child: TextButton(
                      onPressed: !_canAct ? null : () {
                        _shardTarget = _s(_map(raw)['id']);
                        _reloadShards();
                      },
                      child: Text(_s(_map(raw)['name']), maxLines: 1, overflow: TextOverflow.ellipsis),
                    ),
                  )),
                  Expanded(flex: 1, child: Text('#${_s(_map(raw)['id'])}',
                      style: TextStyle(fontSize: 10.5, color: t.inkDim))),
                  Expanded(child: Text(_map(raw)['shards'] == null ? '未采集' : _s(_map(raw)['shards']),
                      style: TextStyle(fontSize: 11.5, color: t.inkSoft))),
                  Expanded(flex: 1, child: Text(_map(raw)['owned'] == true ? '已拥有' : '未拥有',
                      style: TextStyle(fontSize: 11.5,
                          color: _map(raw)['owned'] == true ? t.jade : t.inkDim))),
                ]),
              ),
      ])),
      if (_list(m['rows']).isNotEmpty) ...<Widget>[
        const SizedBox(height: 10),
        _panel(t, '跨角色矩阵 · ${_s(m['target'])}', child: Column(children: <Widget>[
          for (final Object? raw in _list(m['rows']))
            if (raw is Map)
              _kv(t, _s(_map(raw)['profile']),
                  '${_map(raw)['owned'] == true ? '已拥有' : '未拥有'} · '
                  '${_map(raw)['shards'] == null ? '碎片未采集' : '${_map(raw)['shards']} 碎片'}'),
        ])),
      ],
    ]);
  }

  // ── ⑨ 寮 · 数据域 ───────────────────────────────────────────

  Widget _guildSection(OasTone t) {
    final Map<String, dynamic> g = _map(_guild);
    final snapshot = _map(g['snapshot']);
    final Map<String, dynamic> domains = _map(_domains);
    final bool hasGuild = _i(g['members']) > 0 || _i(g['events']) > 0;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      _sectionTitle(t, '寮 / 数据域',
          trailing: snapshot.isEmpty ? null : '平安志寮快照'),
      Row(crossAxisAlignment: CrossAxisAlignment.start, children: <Widget>[
        Expanded(flex: 2, child: _panel(t, '寮', child: Column(children: <Widget>[
          if (snapshot.isNotEmpty) ...[
            _kv(t, '快照等级', _s(snapshot['level'])),
            _kv(t, '快照人数', _s(snapshot['members'])),
            _kv(t, '快照活跃人数', _s(snapshot['activeMemberCount'])),
          ],
          if (!hasGuild)
            Align(
                alignment: Alignment.centerLeft,
                child: Text('暂无本地寮记录', style: TextStyle(fontSize: 12, color: t.inkDim)))
          else ...<Widget>[
            for (final member in _list(g['member_rows']).map(_map))
              Row(children: [
                Expanded(child: Text('${member['name']} · ${member['role']}')),
                IconButton(
                  tooltip: '删除本地成员',
                  onPressed: !_canAct ? null : () => _runAction(() async {
                    _checkMutation(await _post('/workbench/guild/member',
                        {'name': member['name'], 'remove': true}));
                    if (mounted) await _loadAll();
                  }),
                  icon: const Icon(Icons.remove_circle_outline, size: 16),
                ),
              ]),
            for (final event in _list(g['event_rows']).map(_map))
              _kv(t, _guildEvents[_s(event['kind'])] ?? _s(event['kind']), _s(event['value'])),
          ],
          Wrap(spacing: 8, children: [
            TextButton(onPressed: _canAct ? () => _recordGuild() : null, child: const Text('登记成员')),
            TextButton(onPressed: _canAct ? () => _recordGuild(event: true) : null, child: const Text('登记活动')),
          ]),
        ]))),
        const SizedBox(width: 12),
        Expanded(flex: 3, child: _panel(t, '六数据域', child: Column(children: <Widget>[
          if (domains.isEmpty)
            Align(
                alignment: Alignment.centerLeft,
                child: Text('没有数据域记录', style: TextStyle(fontSize: 12, color: t.inkDim)))
          else
            for (final MapEntry<String, dynamic> e in domains.entries)
              Padding(
                padding: const EdgeInsets.only(bottom: 6),
                child: Row(children: <Widget>[
                  SizedBox(width: 96, child: Text(_domainName(e.key),
                      style: TextStyle(fontSize: 12, color: t.ink))),
                  Expanded(
                    child: Text(_domainDetail(_map(e.value)),
                        maxLines: 1, overflow: TextOverflow.ellipsis,
                        style: TextStyle(fontSize: 11, color: t.inkDim)),
                  ),
                  Text(_map(e.value)['ok'] == false ? '缺失' : '已收录',
                      style: TextStyle(fontSize: 11,
                          color: _map(e.value)['ok'] == false ? t.vermilion : t.jade)),
                ]),
              ),
        ]))),
      ]),
    ]);
  }

  static const _guildEvents = {
    'dokan': '道馆',
    'abyss_shadows': '狭间',
    'guild_banquet': '宴会',
    'demon_retreat': '退治',
  };

  Future<void> _recordGuild({bool event = false}) => _runAction(() async {
        String name = '';
        String role = '成员';
        String kind = _guildEvents.keys.first;
        String value = '';
        final accepted = await showDialog<bool>(
          context: context,
          builder: (context) => AlertDialog(
            title: Text(event ? '登记寮活动' : '登记寮成员'),
            content: SizedBox(width: 320, child: Column(mainAxisSize: MainAxisSize.min, children: [
              if (event) ...[
                DropdownButtonFormField<String>(
                  value: kind,
                  items: [for (final item in _guildEvents.entries)
                    DropdownMenuItem(value: item.key, child: Text(item.value))],
                  onChanged: (value) => kind = value ?? kind,
                ),
                TextField(decoration: const InputDecoration(labelText: '活动结果'),
                    onChanged: (text) => value = text.trim()),
              ] else ...[
                TextField(decoration: const InputDecoration(labelText: '成员名'),
                    onChanged: (text) => name = text.trim()),
                TextFormField(initialValue: role, decoration: const InputDecoration(labelText: '身份'),
                    onChanged: (text) => role = text.trim()),
              ],
            ])),
            actions: [
              TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('取消')),
              FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('保存')),
            ],
          ),
        );
        if (accepted != true || !mounted) return;
        _checkMutation(event
            ? await _post('/workbench/guild/event', {'kind': kind, 'value': value})
            : await _post('/workbench/guild/member', {'name': name, 'role': role}));
        if (mounted) await _loadAll();
      });

  Widget _field(TextEditingController controller, String label, {double width = 180}) =>
      SizedBox(width: width, child: TextField(
        controller: controller,
        decoration: InputDecoration(isDense: true, border: const OutlineInputBorder(), labelText: label),
      ));

  Widget _profilesSection(OasTone t) {
    final data = _map(_profiles);
    final profiles = _list(data['profiles']).map(_map).toList();
    final source = _map(data['paz']);
    final available = _list(source['profiles']);
    final current = _s(data['current']);
    final overview = _map(_overview);
    final capturedAt = _s(overview['captured_at']);
    final sourceName = const {'paz-db': '平安志数据库', 'paz-json': '平安志 JSON',
      'json': 'JSON 档案', 'local': '本地档案'}[_s(overview['inventory_source'])];
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      _sectionTitle(t, '数据与档案', trailing: capturedAt.isEmpty ? sourceName : '$sourceName · $capturedAt'),
      _panel(t, '', child: Wrap(spacing: 12, runSpacing: 10, crossAxisAlignment: WrapCrossAlignment.center, children: [
        DropdownButton<String>(
          value: profiles.any((p) => _s(p['id']) == current) ? current : null,
          hint: const Text('选择本地档案'),
          items: [for (final p in profiles)
            DropdownMenuItem(value: _s(p['id']), child: Text(_profileLabel(p)))],
          onChanged: !_canAct ? null : (id) {
            if (id != null && id != current) {
              _runAction(() => _switchProfile('/workbench/profiles/select', {'id': id}));
            }
          },
        ),
        FilledButton.icon(
          onPressed: _canAct && available.isNotEmpty ? () => _syncArchive(available) : null,
          icon: const Icon(Icons.sync, size: 17),
          label: const Text('从平安志同步'),
        ),
        OutlinedButton(onPressed: _canAct ? _importArchive : null, child: const Text('导入 JSON')),
        OutlinedButton(onPressed: _canAct ? _exportArchive : null, child: const Text('导出当前档案')),
        if (source['ok'] == false) Text(_s(source['reason']), style: TextStyle(color: t.inkDim)),
      ])),
    ]);
  }

  Widget _tasksSection(OasTone t) {
    final tasks = _map(_tasks);
    final records = _list(tasks['recent']).map(_map).toList();
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      _sectionTitle(t, '任务记录', trailing: '共 ${_i(tasks['total'])} 条'),
      Wrap(spacing: 8, runSpacing: 8, children: [
        OutlinedButton(onPressed: _canAct ? () => _draft('strengthen') : null,
            child: const Text('保存强化草稿')),
        OutlinedButton(onPressed: _canAct ? () => _draft('cleanup') : null,
            child: const Text('保存清理草稿')),
      ]),
      if (records.isEmpty) _empty(t, '暂无任务记录'),
      for (final task in records.reversed)
        ExpansionTile(
          title: Text(task['kind'] == 'strengthen' ? '强化' : task['kind'] == 'cleanup' ? '清理' : _s(task['kind'])),
          subtitle: Text('${_s(task['ts'])} · ${task['status'] == 'draft' ? '草稿' : _s(task['status'])}'
              ' · ${_list(task['items']).length} 件'),
          children: [
            for (final item in _list(task['items']))
              if (item is Map)
                _kv(t, '${item['slot']} 号位 · ${item['set']}', '${_attr(item['main'])} · ${item['score']} 分')
              else
                _kv(t, '御魂记录', '#${_s(item)}'),
          ],
        ),
    ]);
  }

  Widget _speedSection(OasTone t) {
    final panel = _map(_map(_panelResult)['panel']);
    final order = _list(_map(_speedResult)['order']).map(_map);
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      _sectionTitle(t, '速度模拟'),
      Wrap(spacing: 10, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
        _field(_speedCtrl, '本卡速度', width: 120),
        _field(_teamCtrl, '队友速度（逗号分隔）', width: 214),
        if (panel['speed'] != null)
          OutlinedButton(onPressed: () => _speedCtrl.text = _s(panel['speed']), child: const Text('用配装速度')),
        FilledButton(onPressed: _canAct ? _previewSpeed : null, child: const Text('预览出手顺序')),
      ]),
      if (order.isNotEmpty)
        _panel(t, '出手顺序', child: Column(children: [
          for (final (index, row) in order.indexed)
            _kv(t, '${index + 1}. ${row['name']}', _num(row['speed'])),
        ])),
    ]);
  }

  Future<void> _checkLocation(String serial) => _runAction(() async {
        final status = await _get('/workbench/location/status?serial=${Uri.encodeQueryComponent(serial)}',
            cache: false);
        final label = status['ok'] == true
            ? '已检测到 ${status['package']}'
            : _s(status['reason'] ?? '设备上没有受支持的模拟定位 App');
        if (mounted) setState(() => _locationStatus = '$serial · $label');
      });

  Future<void> _controlInstance(Map<String, dynamic> instance, String action) => _runAction(() async {
        if (action == 'shutdown') {
          final confirmed = await showDialog<bool>(
            context: context,
            builder: (context) => AlertDialog(
              title: const Text('停止 MuMu 实例'),
              content: Text('停止 ${instance['name']} 会中断该实例正在运行的任务。'),
              actions: [
                TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('取消')),
                FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('停止')),
              ],
            ),
          );
          if (confirmed != true || !mounted) return;
        }
        _checkMutation(await _post('/workbench/instances/action', {'index': instance['index'], 'action': action}));
        if (mounted) await _loadAll();
      });

  Widget _toolsSection(OasTone t) {
    final data = _map(_instances);
    final instances = _list(data['instances']).map(_map);
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      _sectionTitle(t, '小工具', trailing: 'MuMu 实例'),
      _panel(t, '', child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (instances.isEmpty) _empty(t, _s(data['reason'] ?? '未检测到实例')),
        for (final instance in instances)
          Row(children: [
            Expanded(child: Text('${instance['name']} · ${instance['online'] == true ? 'ADB 已连接' : 'ADB 未连接'}')),
            if (_s(instance['serial']).isNotEmpty)
              TextButton(onPressed: !_canAct ? null : () => _checkLocation(_s(instance['serial'])),
                  child: const Text('检查模拟定位')),
            TextButton(onPressed: !_canAct ? null
                : () => _controlInstance(instance, instance['online'] == true ? 'shutdown' : 'launch'),
                child: Text(instance['online'] == true ? '停止' : '启动')),
          ]),
        if (_locationStatus != null) Text(_locationStatus!, style: TextStyle(color: t.inkSoft)),
      ])),
    ]);
  }

  String _domainDetail(Map<String, dynamic> v) {
    if (v['ok'] == false) return '读取失败 ${_s(v['error'] ?? '')}';
    final Object? total = v['total'] ?? v['count'];
    return total != null ? '${_i(total)} 条 · ${_s(v['source'])}' : '${v.length} 个字段';
  }

  String _domainName(String key) {
    const Map<String, String> names = <String, String>{
      'inventory': '御魂库存',
      'commonness': '套装通用度',
      'relevance': '属性相关性',
      'yuhun_groups': '御魂分组',
      'todos': '待办清单',
      'lineup_catalog': '阵容图鉴',
    };
    return names[key] ?? key;
  }

  Widget _empty(OasTone t, String text) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 14),
        child: Text(text, style: TextStyle(fontSize: 12, color: t.inkDim)),
      );

  // ── 小工具 ──────────────────────────────────────────────────

  static Map<String, dynamic> _map(Object? v) {
    if (v is Map<String, dynamic>) return v;
    if (v is Map) return Map<String, dynamic>.from(v);
    return <String, dynamic>{};
  }

  static List<dynamic> _list(Object? v) => v is List ? v : <dynamic>[];

  static int _i(Object? v) {
    if (v is int) return v;
    if (v is num) return v.round();
    if (v is String) return int.tryParse(v) ?? 0;
    return 0;
  }

  static String _num(Object? v) {
    if (v is int) return '$v';
    if (v is double) return v == v.roundToDouble() ? '${v.round()}' : v.toStringAsFixed(2);
    if (v is num) return '$v';
    return v == null ? '-' : '$v';
  }

  static String _s(Object? v) {
    if (v == null) return '';
    final String s = '$v';
    return s == 'null' ? '' : s;
  }

  static String _counts(Object? v) {
    final Map<String, dynamic> m = _map(v);
    if (m.isEmpty) return '-';
    return m.entries.map((e) => '${e.key} ${_i(e.value)}').join(' · ');
  }

  static String _maturity(Object? v) {
    final String s = _s(v);
    const Map<String, String> zh = <String, String>{
      'deep': '深度',
      'mid': '中等',
      'middle': '中等',
      'shallow': '浅度',
      'low': '低',
      'high': '高',
    };
    return zh[s] ?? (s.isEmpty ? '-' : s);
  }

  static String _attr(Object? v) {
    final String s = _s(v);
    const Map<String, String> zh = <String, String>{
      'attack': '攻击',
      'attack_flat': '攻击',
      'attack_rate': '攻击加成',
      'defense': '防御',
      'defense_flat': '防御',
      'defense_rate': '防御加成',
      'hp': '生命',
      'hp_flat': '生命',
      'hp_rate': '生命加成',
      'speed': '速度',
      'crit_rate': '暴击',
      'crit_damage': '暴伤',
      'effect_hit': '效果命中',
      'effect_resist': '效果抵抗',
    };
    return zh[s] ?? (s.isEmpty ? '-' : s);
  }

  static const Map<String, String> _panelFields = <String, String>{
    'attack': '攻击',
    'hp': '生命',
    'defense': '防御',
    'speed': '速度',
    'crit_rate': '暴击',
    'crit_damage': '暴伤',
    'effect_hit': '效果命中',
    'effect_resist': '效果抵抗',
  };
}
