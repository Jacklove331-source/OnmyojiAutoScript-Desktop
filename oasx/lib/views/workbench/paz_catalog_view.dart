import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:oasx/component/oas_panel.dart';
import 'package:oasx/config/theme.dart';

/// 「资料库与任务」区块：式神库 / 悬赏封印 / 任务库 / 伤害模拟 / 时装 / 结界图鉴。
/// 数据来自 OAS 自己的 /workbench/paz/* 接口（本机数据直读，不依赖外部程序）。
class PazCatalogBlock extends StatefulWidget {
  const PazCatalogBlock({super.key, required this.server});

  final String server;

  @override
  State<PazCatalogBlock> createState() => _PazCatalogBlockState();
}

class _PazCatalogBlockState extends State<PazCatalogBlock> {
  late final Dio _dio = Dio(BaseOptions(
    baseUrl: widget.server,
    connectTimeout: const Duration(seconds: 6),
    receiveTimeout: const Duration(seconds: 20),
  ));

  final TextEditingController _q = TextEditingController();
  final TextEditingController _cq = TextEditingController();
  List<Map<String, dynamic>> _cosRows = <Map<String, dynamic>>[];
  int _cosTotal = 0;
  int _cosOffset = 0;
  List<Map<String, dynamic>> _stageRows = <Map<String, dynamic>>[];
  int _stageTotal = 0;
  int _stageOffset = 0;
  bool _loading = true;
  String? _error;
  Map<String, dynamic> _summary = <String, dynamic>{};
  List<Map<String, dynamic>> _shikigami = <Map<String, dynamic>>[];
  Map<String, dynamic> _bounty = <String, dynamic>{};
  Map<String, dynamic> _tasks = <String, dynamic>{};
  Map<String, dynamic> _damage = <String, dynamic>{};
  int _cosmetics = 0;
  int _realmCards = 0;
  bool _more = false;
  int _offset = 0;
  int _shikigamiTotal = 0;
  String _collectedAt = '';
  List<Map<String, dynamic>> _groups = <Map<String, dynamic>>[];

  @override
  void initState() {
    super.initState();
    _load();
    _searchCosmetics();
    _loadStages();
  }

  @override
  void dispose() {
    _q.dispose();
    _cq.dispose();
    super.dispose();
  }

  Future<Map<String, dynamic>> _get(String path,
      {Map<String, dynamic>? query}) async {
    final Response<dynamic> r =
        await _dio.get<dynamic>(path, queryParameters: query);
    final dynamic data = r.data;
    if (data is Map<String, dynamic>) return data;
    if (data is Map) return data.cast<String, dynamic>();
    return <String, dynamic>{};
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final String q = _q.text.trim();
      final List<dynamic> got = await Future.wait<dynamic>(<Future<dynamic>>[
        _get('/workbench/paz/summary'),
        _get('/workbench/paz/shikigami',
            query: <String, dynamic>{'q': q, 'limit': 12}),
        _get('/workbench/paz/bounty'),
        _get('/workbench/paz/tasks', query: <String, dynamic>{'limit': 40}),
        _get('/workbench/paz/damage'),
        _get('/workbench/paz/cosmetics', query: <String, dynamic>{'limit': 1}),
        _get('/workbench/paz/docs/realm-cards',
            query: <String, dynamic>{'limit': 1}),
        _get('/workbench/paz/groups'),
      ]);
      if (!mounted) return;
      setState(() {
        _summary = got[0] as Map<String, dynamic>;
        _shikigami = ((got[1]['rows'] as List<dynamic>?) ?? <dynamic>[])
            .map((dynamic e) => (e as Map).cast<String, dynamic>())
            .toList();
        _bounty = got[2] as Map<String, dynamic>;
        _tasks = got[3] as Map<String, dynamic>;
        _damage = got[4] as Map<String, dynamic>;
        _cosmetics = (got[5]['total'] as num?)?.toInt() ?? 0;
        _realmCards = (got[6]['total'] as num?)?.toInt() ?? 0;
        _groups = ((got[7]['groups'] as List<dynamic>?) ?? <dynamic>[])
            .map((dynamic e) => (e as Map).cast<String, dynamic>())
            .toList();
        _shikigamiTotal = (got[1]['total'] as num?)?.toInt() ?? 0;
        _offset = _shikigami.length;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _error = '$e';
      });
    }
  }

  Future<void> _searchCosmetics({bool append = false}) async {
    try {
      final Map<String, dynamic> r = await _get('/workbench/paz/cosmetics',
          query: <String, dynamic>{
            'q': _cq.text.trim(),
            'limit': 24,
            'offset': append ? _cosOffset : 0,
          });
      final List<Map<String, dynamic>> rows =
          ((r['rows'] as List<dynamic>?) ?? <dynamic>[])
              .map((dynamic e) => (e as Map).cast<String, dynamic>())
              .toList();
      if (!mounted) return;
      setState(() {
        _cosRows = append ? <Map<String, dynamic>>[..._cosRows, ...rows] : rows;
        _cosOffset = _cosRows.length;
        _cosTotal = (r['total'] as num?)?.toInt() ?? _cosTotal;
      });
    } catch (_) {
      // 忽略，刷新资料可重试
    }
  }

  Future<void> _loadStages({bool append = false}) async {
    try {
      final Map<String, dynamic> r = await _get(
        '/workbench/paz/docs/bounty-seal',
        query: <String, dynamic>{
          'key': 'stages',
          'limit': 15,
          'offset': append ? _stageOffset : 0,
        },
      );
      final List<Map<String, dynamic>> rows =
          ((r['rows'] as List<dynamic>?) ?? <dynamic>[])
              .map((dynamic e) => (e as Map).cast<String, dynamic>())
              .toList();
      if (!mounted) return;
      setState(() {
        _stageRows =
            append ? <Map<String, dynamic>>[..._stageRows, ...rows] : rows;
        _stageOffset = _stageRows.length;
        _stageTotal = (r['total'] as num?)?.toInt() ?? _stageTotal;
      });
    } catch (_) {
      // 忽略
    }
  }

  Future<void> _refreshAll() async {
    try {
      final Response<dynamic> r =
          await _dio.post<dynamic>('/workbench/paz/collect');
      final dynamic d = r.data;
      if (d is Map && d['ok'] == true) {
        final String at = '${d['captured_at'] ?? ''}';
        if (mounted) {
          setState(() => _collectedAt = at.replaceFirst('T', ' '));
        }
      }
    } catch (_) {
      // 采集动作失败不阻断下面的重新读取
    }
    await _load();
  }

  Future<void> _loadMoreShikigami() async {
    try {
      final Map<String, dynamic> r = await _get('/workbench/paz/shikigami',
          query: <String, dynamic>{
            'q': _q.text.trim(),
            'limit': 24,
            'offset': _offset,
          });
      final List<Map<String, dynamic>> more =
          ((r['rows'] as List<dynamic>?) ?? <dynamic>[])
              .map((dynamic e) => (e as Map).cast<String, dynamic>())
              .toList();
      if (!mounted) return;
      setState(() {
        _shikigami = <Map<String, dynamic>>[..._shikigami, ...more];
        _offset = _shikigami.length;
        _shikigamiTotal = (r['total'] as num?)?.toInt() ?? _shikigamiTotal;
      });
    } catch (_) {
      // 忽略：下次点「刷新资料」会重来
    }
  }

  Widget _kv(OasTone t, String k, String v) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 3),
        child: Row(children: <Widget>[
          SizedBox(
              width: 96,
              child: Text(k, style: TextStyle(fontSize: 11.5, color: t.inkSoft))),
          Expanded(
              child: Text(v,
                  style: TextStyle(fontSize: 12.5, color: t.ink),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis)),
        ]),
      );

  @override
  Widget build(BuildContext context) {
    final OasTone t = OasTone.of(context);
    Widget body;
    if (_loading) {
      body = Padding(
        padding: const EdgeInsets.symmetric(vertical: 12),
        child: Text('正在读取资料库…', style: TextStyle(color: t.inkDim)),
      );
    } else if (_error != null) {
      body = Row(children: <Widget>[
        Text('资料库暂不可用', style: TextStyle(color: t.inkDim)),
        TextButton(onPressed: _load, child: const Text('重试')),
      ]);
    } else {
      final Map<String, dynamic> counts =
          (_summary['table_counts'] as Map<String, dynamic>?) ?? {};
      final List<dynamic> taskRows =
          (_tasks['rows'] as List<dynamic>?) ?? <dynamic>[];
      final int daily = taskRows
          .where((dynamic r) => (r as Map)['scope'] == 'daily')
          .length;
      final int weekly = taskRows.length - daily;
      final List<dynamic> dailyRows = taskRows
          .where((dynamic r) => (r as Map)['scope'] == 'daily')
          .toList();
      final List<dynamic> weeklyRows = taskRows
          .where((dynamic r) => (r as Map)['scope'] == 'weekly')
          .toList();
      final List<dynamic> presets =
          (_damage['presets'] as List<dynamic>?) ?? <dynamic>[];
      final List<dynamic> targets =
          (_bounty['targets'] as List<dynamic>?) ?? <dynamic>[];
      body = Column(crossAxisAlignment: CrossAxisAlignment.start, children: <Widget>[
        Row(children: <Widget>[
          Expanded(
            child: TextField(
              controller: _q,
              onSubmitted: (String _) => _load(),
              decoration: InputDecoration(
                isDense: true,
                hintText: '搜式神（如：天照 / 须佐）',
                prefixIcon: const Icon(Icons.search, size: 16),
                suffixIcon: IconButton(
                  icon: const Icon(Icons.arrow_forward, size: 16),
                  onPressed: _load,
                ),
              ),
            ),
          ),
          const SizedBox(width: 8),
          TextButton.icon(
            onPressed: _refreshAll,
            icon: const Icon(Icons.refresh, size: 16),
            label: Text(_collectedAt.isEmpty ? '刷新资料' : '已刷新 · ${_collectedAt.split('.').first}'),
          ),
        ]),
        const SizedBox(height: 8),
        Wrap(spacing: 14, runSpacing: 6, children: <Widget>[
          Text('式神 ${counts['shikigami'] ?? 0} 种 / 已拥有 ${counts['owned_shikigami'] ?? 0}',
              style: TextStyle(fontSize: 11.5, color: t.inkSoft)),
          Text('御魂 ${counts['snapshot_soul'] ?? 0} 件 / 套装 ${counts['soul_set'] ?? 0}',
              style: TextStyle(fontSize: 11.5, color: t.inkSoft)),
          Text('任务 ${daily} 每日 · ${weekly} 每周',
              style: TextStyle(fontSize: 11.5, color: t.inkSoft)),
          Text('悬赏 ${_bounty['clues'] ?? 0} 线索 / ${_bounty['stages'] ?? 0} 关卡',
              style: TextStyle(fontSize: 11.5, color: t.inkSoft)),
          Text('伤害预设 ${presets.length}',
              style: TextStyle(fontSize: 11.5, color: t.inkSoft)),
          Text('时装 $_cosmetics · 结界卡 $_realmCards',
              style: TextStyle(fontSize: 11.5, color: t.inkSoft)),
        ]),
        const SizedBox(height: 6),
        if (_shikigami.isNotEmpty)
          Wrap(spacing: 8, runSpacing: 6, children: <Widget>[
            for (final Map<String, dynamic> s in _shikigami)
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                decoration: BoxDecoration(
                  color: t.surfaceAlt,
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Text(
                  '${s['name']} · ${s['rarity']} · 拥有 ${s['owned'] ?? 0}',
                  style: TextStyle(fontSize: 11.5, color: t.ink),
                ),
              ),
          ]),
        if (_offset < _shikigamiTotal)
          Row(children: <Widget>[
            Text('已显示 ${_shikigami.length}/$_shikigamiTotal',
                style: TextStyle(fontSize: 11, color: t.inkDim)),
            TextButton.icon(
              onPressed: _loadMoreShikigami,
              icon: const Icon(Icons.expand_more, size: 16),
              label: const Text('加载更多式神'),
            ),
          ]),
        const SizedBox(height: 6),
        Row(children: <Widget>[
          TextButton.icon(
            onPressed: () => setState(() => _more = !_more),
            icon: Icon(_more ? Icons.expand_less : Icons.expand_more, size: 18),
            label: Text(_more ? '收起任务与悬赏明细' : '展开任务与悬赏明细'),
          ),
          const Spacer(),
          if ((_tasks['captured_at'] ?? '') != '')
            Text('数据时点 ${_tasks['captured_at']}',
                style: TextStyle(fontSize: 10.5, color: t.inkDim)),
        ]),
        if (_more) ...<Widget>[
          const Divider(height: 16),
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: <Widget>[
            Expanded(
              flex: 3,
              child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: <Widget>[
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: <Widget>[
                    Text('每日（${dailyRows.length}）',
                        style: TextStyle(fontSize: 11.5, color: t.inkSoft)),
                    const SizedBox(height: 4),
                    for (final dynamic r in dailyRows.take(12))
                      _kv(
                        t,
                        (r as Map)['completed'] == true ? '✓' : '·',
                        '${r['task']}  ${r['current'] ?? '-'}/${r['limit'] ?? '-'}',
                      ),
                  ]),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: <Widget>[
                    Text('每周（${weeklyRows.length}）',
                        style: TextStyle(fontSize: 11.5, color: t.inkSoft)),
                    const SizedBox(height: 4),
                    for (final dynamic r in weeklyRows.take(12))
                      _kv(
                        t,
                        (r as Map)['completed'] == true ? '✓' : '·',
                        '${r['task']}  ${r['current'] ?? '-'}/${r['limit'] ?? '-'}',
                      ),
                  ]),
                ),
              ]),
            ),
            const SizedBox(width: 12),
            Expanded(
              flex: 2,
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: <Widget>[
                Text('悬赏目标（前 10）',
                    style: TextStyle(fontSize: 11.5, color: t.inkSoft)),
                const SizedBox(height: 4),
                for (final dynamic s in targets.take(10))
                  Text(
                    s is Map
                        ? '${s['name'] ?? s['targetName'] ?? s}'
                        : '$s',
                    style: TextStyle(fontSize: 11.5, color: t.ink),
                  ),
              ]),
            ),
            const SizedBox(width: 12),
            Expanded(
              flex: 2,
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: <Widget>[
                Text('御魂分组 ${_groups.length} 组',
                    style: TextStyle(fontSize: 11.5, color: t.inkSoft)),
                const SizedBox(height: 4),
                Wrap(spacing: 8, runSpacing: 4, children: <Widget>[
                  for (final Map<String, dynamic> g in _groups)
                    Container(
                      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                      decoration: BoxDecoration(
                        color: t.surfaceAlt,
                        borderRadius: BorderRadius.circular(6),
                      ),
                      child: Text(
                        '${g['name'] ?? g['id']} · ${(g['members'] as List<dynamic>?)?.length ?? 0}',
                        style: TextStyle(fontSize: 11, color: t.ink),
                      ),
                    ),
                ]),
                const SizedBox(height: 8),
                Text('伤害模拟预设（前 6）',
                    style: TextStyle(fontSize: 11.5, color: t.inkSoft)),
                const SizedBox(height: 4),
                for (final dynamic p in presets.take(8))
                  Text(
                    p is Map
                        ? '${p['hero'] ?? '-'} · ${p['amount'] ?? '-'} · ${p['category'] ?? ''}'
                            '${p['condition'] != null ? ' · ${p['condition']}' : ''}'
                        : '$p',
                    style: TextStyle(fontSize: 11.5, color: t.ink),
                  ),
              ]),
            ),
          ]),
          const Divider(height: 16),
          Row(children: <Widget>[
            Text('悬赏关卡（已显示 ${_stageRows.length}/$_stageTotal）',
                style: TextStyle(fontSize: 11.5, color: t.inkSoft)),
            if (_stageOffset < _stageTotal)
              TextButton(
                onPressed: () => _loadStages(append: true),
                child: const Text('加载更多关卡'),
              ),
          ]),
          const SizedBox(height: 4),
          Wrap(spacing: 8, runSpacing: 6, children: <Widget>[
            for (final Map<String, dynamic> st in _stageRows)
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                decoration: BoxDecoration(
                  color: t.surfaceAlt,
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Text(
                  '${st['stage'] ?? st['id'] ?? '-'}'
                  '${st['category'] != null ? ' · ${st['category']}' : ''}',
                  style: TextStyle(fontSize: 11.5, color: t.ink),
                ),
              ),
          ]),
          const Divider(height: 16),
          Row(children: <Widget>[
            Text('时装收藏（$_cosTotal 条）',
                style: TextStyle(fontSize: 11.5, color: t.inkSoft)),
            const SizedBox(width: 10),
            SizedBox(
              width: 220,
              height: 34,
              child: TextField(
                controller: _cq,
                onSubmitted: (String _) => _searchCosmetics(),
                decoration: InputDecoration(
                  isDense: true,
                  hintText: '搜时装（名称/类别）',
                  prefixIcon: const Icon(Icons.search, size: 15),
                  suffixIcon: IconButton(
                    icon: const Icon(Icons.arrow_forward, size: 15),
                    onPressed: () => _searchCosmetics(),
                  ),
                ),
              ),
            ),
            if (_cosOffset < _cosTotal)
              TextButton(
                onPressed: () => _searchCosmetics(append: true),
                child: Text('加载更多（${_cosOffset}/$_cosTotal）'),
              ),
          ]),
          const SizedBox(height: 6),
          Wrap(spacing: 8, runSpacing: 6, children: <Widget>[
            for (final Map<String, dynamic> c in _cosRows)
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                decoration: BoxDecoration(
                  color: t.surfaceAlt,
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Text(
                  '${c['name'] ?? c['title'] ?? c['id'] ?? '时装'}',
                  style: TextStyle(fontSize: 11.5, color: t.ink),
                ),
              ),
          ]),
        ],
      ]);
    }

    return Padding(
      padding: const EdgeInsets.only(top: 8),
      child: OasPanel(
        title: '资料库与任务',
        icon: Icons.menu_book_outlined,
        child: body,
      ),
    );
  }
}
