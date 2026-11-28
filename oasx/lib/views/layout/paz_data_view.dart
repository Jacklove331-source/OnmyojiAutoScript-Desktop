import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:oasx/component/oas_panel.dart';
import 'package:oasx/config/theme.dart';
import 'package:oasx/views/layout/overview_assets.dart';

/// 「平安志数据」页：把社区工具平安志的能力做成 OASX 自己的一个页面。
///
/// 数据全部来自本机 OAS 后端（`/workbench/*`），不依赖平安志进程：
///   * 总览：`/workbench/overview`
///   * 御魂：`/workbench/souls?limit=N`（results → 分数/规则/决策）
///   * 面板计算：`POST /workbench/panel/optimize` + `/workbench/headtail`
///   * 式神录：`/workbench/roster`（rows → 拥有/图鉴）
///   * 寮管理：`/workbench/guild`（snapshot → 等级/活跃/资金/斗技）
///   * 资料库：`/workbench/paz/summary`（tables → 文档目录与数据表行数）
class PazDataView extends StatefulWidget {
  const PazDataView({super.key, required this.server});

  final String server;

  @override
  State<PazDataView> createState() => _PazDataViewState();
}

class _PazDataViewState extends State<PazDataView> {
  static const List<String> _tabs = <String>[
    '总览',
    '御魂分析',
    '面板计算',
    '式神录',
    '寮管理',
    '资料库',
  ];

  /// (显示名, 后端表达式)
  static const List<List<String>> _metrics = <List<String>>[
    <String>['攻击 × 暴伤', 'attack*(1+crit_damage)'],
    <String>['速度', 'speed'],
    <String>['生命 × 暴伤', 'hp*(1+crit_damage)'],
    <String>['攻击', 'attack'],
    <String>['暴伤', 'crit_damage'],
    <String>['效果命中', 'effect_hit'],
  ];

  int _tab = 0;
  bool _loading = true;
  String? _error;
  Map<String, dynamic> _overview = <String, dynamic>{};
  Map<String, dynamic> _souls = <String, dynamic>{};
  Map<String, dynamic> _guildReport = <String, dynamic>{};

  /// 懒加载页数据：key = 页签序号
  final Map<int, Map<String, dynamic>> _page = <int, Map<String, dynamic>>{};
  final Map<int, bool> _pageLoading = <int, bool>{};
  final Map<int, String> _pageError = <int, String>{};

  // 面板计算
  List<String> _names = <String>[];
  String _selName = '';
  int _metricIdx = 0;
  Map<String, dynamic>? _opt;
  bool _optLoading = false;
  String? _optError;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<Map<String, dynamic>> _get(String path) async {
    final HttpClient client = HttpClient();
    try {
      final HttpClientRequest req =
          await client.getUrl(Uri.parse('${widget.server}$path'));
      final HttpClientResponse res = await req.close();
      final String body = await res.transform(utf8.decoder).join();
      if (res.statusCode >= 400) {
        throw HttpException('HTTP ${res.statusCode}');
      }
      return jsonDecode(body) as Map<String, dynamic>;
    } finally {
      client.close();
    }
  }

  Future<Map<String, dynamic>> _post(
      String path, Map<String, dynamic> payload) async {
    final HttpClient client = HttpClient();
    try {
      final HttpClientRequest req =
          await client.postUrl(Uri.parse('${widget.server}$path'));
      final List<int> bytes = utf8.encode(jsonEncode(payload));
      req.headers.contentType =
          ContentType('application', 'json', charset: 'utf-8');
      req.contentLength = bytes.length;
      req.add(bytes);
      final HttpClientResponse res = await req.close();
      final String body = await res.transform(utf8.decoder).join();
      if (res.statusCode >= 400) {
        throw HttpException('HTTP ${res.statusCode} $body');
      }
      return jsonDecode(body) as Map<String, dynamic>;
    } finally {
      client.close();
    }
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final Map<String, dynamic> overview = await _get('/workbench/overview');
      final Map<String, dynamic> souls =
          await _get('/workbench/souls?limit=60');
      final Map<String, dynamic> guildReport =
          await _get('/workbench/guild');
      if (!mounted) return;
      setState(() {
        _overview = overview;
        _souls = souls;
        _guildReport = guildReport;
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

  Future<void> _ensurePage(int index) async {
    if (_page.containsKey(index) || _pageLoading[index] == true) return;
    setState(() {
      _pageLoading[index] = true;
      _pageError.remove(index);
    });
    try {
      final Map<String, dynamic> d = <String, dynamic>{};
      switch (index) {
        case 2:
          d['headtail'] = await _get('/workbench/headtail?top=5');
          d['roster'] = await _get('/workbench/roster');
          break;
        case 3:
          d['roster'] = await _get('/workbench/roster');
          break;
        case 4:
          d['guild'] = await _get('/workbench/guild');
          break;
        case 5:
          d['lib'] = await _get('/workbench/paz/summary');
          break;
        default:
          break;
      }
      if (!mounted) return;
      setState(() {
        _page[index] = d;
        _pageLoading[index] = false;
      });
      if (index == 2) _preparePanel(d);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _pageLoading[index] = false;
        _pageError[index] = '$e';
      });
    }
  }

  void _preparePanel(Map<String, dynamic> d) {
    final Map<String, dynamic> roster =
        (d['roster'] as Map<String, dynamic>?) ?? <String, dynamic>{};
    final List<dynamic> rows =
        (roster['rows'] as List<dynamic>?) ?? <dynamic>[];
    final Set<String> names = <String>{};
    for (final dynamic raw in rows) {
      if (raw is Map && '${raw['name'] ?? ''}'.isNotEmpty) {
        names.add('${raw['name']}');
      }
    }
    final List<String> sorted = names.toList()..sort();
    setState(() {
      _names = sorted;
      if (_selName.isEmpty && sorted.isNotEmpty) _selName = sorted.first;
    });
    if (_opt == null && _selName.isNotEmpty) _optimize();
  }

  Future<void> _optimize() async {
    setState(() {
      _optLoading = true;
      _optError = null;
    });
    try {
      final Map<String, dynamic> r =
          await _post('/workbench/panel/optimize', <String, dynamic>{
        if (_selName.isNotEmpty) 'name': _selName,
        'metric': _metrics[_metricIdx][1],
        'top_k': 10,
      });
      if (!mounted) return;
      setState(() {
        _opt = r;
        _optLoading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _optError = '$e';
        _optLoading = false;
      });
    }
  }

  static const Map<String, String> _maturityLabel = <String, String>{
    'starter': '起步',
    'growth': '成长',
    'formed': '成型',
    'deep': '深练',
  };

  static const Map<String, String> _attrLabel = <String, String>{
    'attack': '攻击',
    'hp': '生命',
    'defense': '防御',
    'speed': '速度',
    'crit_rate': '暴击',
    'crit_damage': '暴伤',
    'effect_hit': '命中',
    'effect_resist': '抵抗',
  };

  static const Map<String, String> _pctAttr = <String, String>{
    'crit_rate': 'pct',
    'crit_damage': 'pct',
    'effect_hit': 'pct',
    'effect_resist': 'pct',
  };

  static const Map<String, String> _tableLabel = <String, String>{
    'soul_attribute': '御魂属性',
    'analysis_todo': '分析待办',
    'inventory_item': '御魂明细',
    'snapshot_inventory_item': '快照御魂',
    'snapshot_soul': '快照御魂源',
    'owned_shikigami': '持有式神',
    'shikigami': '式神表',
    'soul_set': '御魂套装',
    'schema_migration': '结构迁移',
    'set_commonness_default': '套装普及默认',
    'yuhun_group_member': '御魂组成员',
    'yuhun_group': '御魂组',
    'app_meta': '应用元数据',
    'maturity_threshold': '练度阈值',
  };

  static const Map<String, String> _docLabel = <String, String>{
    'biographies': '式神传记',
    'biography-rules': '传记规则',
    'bounty-seal': '悬赏封印',
    'classification': '分类',
    'collaborations': '联动',
    'contract-spirits': '契约式神',
    'cosmetics': '外观',
    'damage-simulation': '伤害模拟',
    'realm-cards': '结界卡',
    'shikigami': '式神资料',
    'skills': '技能',
    'yao-effects': '效果',
  };

  static const Map<String, String> _decisionLabel = <String, String>{
    'keep': '保留',
    'observe': '观察',
    'discard': '弃用',
  };

  static const Map<String, String> _standardLabel = <String, String>{
    'builtin.score.low': '内置标准 · 宽松',
  };

  String _maturity(dynamic v) => _maturityLabel['$v'] ?? '$v';

  String _decision(dynamic v) => _decisionLabel['$v'] ?? '${v ?? '-'}';

  String _standardName(dynamic v) => _standardLabel['$v'] ?? '${v ?? '-'}';

  int _activeCards(dynamic cards) {
    if (cards is! Map) return 0;
    int n = 0;
    for (final String k in <String>['own', 'foster']) {
      final dynamic one = cards[k];
      if (one is Map && one['active'] == true) n++;
    }
    return n;
  }

  String _fmt(dynamic v) {
    final num n = num.tryParse('$v') ?? 0;
    final String s = n.round().abs().toString();
    final StringBuffer out = StringBuffer();
    for (int i = 0; i < s.length; i++) {
      if (i > 0 && (s.length - i) % 3 == 0) out.write(',');
      out.write(s[i]);
    }
    return n < 0 ? '-$out' : out.toString();
  }

  String _attr(String key, dynamic value) {
    final num v = num.tryParse('$value') ?? 0;
    if (_pctAttr[key] == 'pct') return '${(v * 100).toStringAsFixed(1)}%';
    return v.toStringAsFixed(v.abs() >= 100 ? 0 : 2);
  }

  Color _scoreColor(OasTone t, num score) {
    if (score >= 75) return const Color(0xffc484d6);
    if (score >= 70) return t.gold;
    if (score >= 60) return const Color(0xff5fb3a1);
    return t.inkSoft;
  }

  Widget _statCard(OasTone t, String label, String value, String sub, Color c) {
    return Expanded(
      child: Container(
        margin: const EdgeInsets.only(right: 10),
        padding: const EdgeInsets.fromLTRB(14, 10, 14, 12),
        decoration: BoxDecoration(
          color: t.surface,
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: t.line),
        ),
        child:
            Column(crossAxisAlignment: CrossAxisAlignment.start, children: <Widget>[
          Text(label, style: TextStyle(fontSize: 11, color: t.inkDim)),
          const SizedBox(height: 4),
          Text(value,
              overflow: TextOverflow.ellipsis,
              maxLines: 1,
              style: TextStyle(
                  fontSize: 22, fontWeight: FontWeight.w700, color: c)),
          const SizedBox(height: 2),
          Text(sub,
              overflow: TextOverflow.ellipsis,
              maxLines: 1,
              style: TextStyle(fontSize: 10, color: t.inkDim)),
        ]),
      ),
    );
  }

  Widget _tabBar(OasTone t) {
    return Row(
      children: List<Widget>.generate(_tabs.length, (int i) {
        final bool on = i == _tab;
        return Padding(
          padding: const EdgeInsets.only(right: 8),
          child: InkWell(
            onTap: () {
              setState(() => _tab = i);
              _ensurePage(i);
            },
            borderRadius: BorderRadius.circular(7),
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 7),
              decoration: BoxDecoration(
                color: on ? t.surface : Colors.transparent,
                borderRadius: BorderRadius.circular(7),
                border: Border.all(color: on ? t.gold : t.line),
              ),
              child: Text(_tabs[i],
                  style: TextStyle(
                      fontSize: 12.5,
                      color: on ? t.gold : t.inkSoft,
                      fontWeight: on ? FontWeight.w700 : FontWeight.w400)),
            ),
          ),
        );
      }),
    );
  }

  Widget _hdr(OasTone t, String label, double width) => SizedBox(
      width: width,
      child: Text(label,
          style: TextStyle(
              fontSize: 11.5,
              color: t.inkDim,
              fontWeight: FontWeight.w700)));

  Widget _empty(OasTone t, String text) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 16),
        child: Text(text, style: TextStyle(fontSize: 12, color: t.inkDim)),
      );

  Widget _retryRow(OasTone t, int index, String message) => Row(children: <Widget>[
        Text(message, style: TextStyle(fontSize: 12, color: t.inkDim)),
        TextButton(
            onPressed: () => _ensurePage(index), child: const Text('重试')),
      ]);

  // ---------------------------------------------------------------- 总览
  Widget _overviewBody(OasTone t) {
    final Map<String, dynamic> assets =
        (_overview['assets'] as Map<String, dynamic>?) ?? <String, dynamic>{};
    final Map<String, dynamic> guild =
        (_overview['guild'] as Map<String, dynamic>?) ?? <String, dynamic>{};
    final Map<String, dynamic> guildSnap =
        (_guildReport['snapshot'] as Map<String, dynamic>?) ?? <String, dynamic>{};
    final Map<String, dynamic> bySet =
        (assets['by_set'] as Map<String, dynamic>?) ?? <String, dynamic>{};
    final Map<String, dynamic> rosterMap =
        (_overview['roster'] as Map<String, dynamic>?) ?? <String, dynamic>{};
    final int owned = num.tryParse('${rosterMap['owned'] ?? 0}')?.toInt() ?? 0;
    final int ownedTypes =
        num.tryParse('${rosterMap['owned_types'] ?? 0}')?.toInt() ?? 0;
    final int catalogTotal =
        num.tryParse('${rosterMap['catalog_total'] ?? 0}')?.toInt() ?? 0;
    final dynamic realmCards = assets['realm_cards'];
    final String guildName = '${guild['name'] ?? ''}'.trim();
    final int guildLevel =
        num.tryParse('${guildSnap['level'] ?? 0}')?.toInt() ?? 0;
    final int guildMembers = num.tryParse('${guildSnap['members'] ??
            guildSnap['activeMemberCount'] ??
            guild['members'] ??
            guild['member_count'] ??
            0}')
            ?.toInt() ??
        0;
    final num guildFunds = num.tryParse('${guildSnap['funds'] ?? 0}') ?? 0;

    final List<MapEntry<String, dynamic>> sets = bySet.entries.toList()
      ..sort((MapEntry<String, dynamic> a, MapEntry<String, dynamic> b) =>
          (num.tryParse('${b.value}') ?? 0)
              .compareTo(num.tryParse('${a.value}') ?? 0));
    final int setMax = sets.isEmpty
        ? 1
        : (num.tryParse('${sets.first.value}') ?? 1).toInt().clamp(1, 1 << 30);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Row(children: <Widget>[
          _statCard(t, '御魂', _fmt(assets['total']), '6★ 为主',
              const Color(0xff5fb3a1)),
          _statCard(t, '式神', _fmt(owned),
              '$ownedTypes 种 · 图鉴 ${_fmt(catalogTotal)}', t.gold),
          _statCard(t, '练度', _maturity(assets['maturity']), '自动判定',
              const Color(0xffc484d6)),
          _statCard(t, '结界卡', '${_activeCards(realmCards)}', '己方 / 寄养',
              const Color(0xff5fb3a1)),
          _statCard(
              t,
              '寮',
              guildLevel > 0
                  ? (guildName.isEmpty ? 'Lv.$guildLevel' : guildName)
                  : '-',
              guildMembers > 0
                  ? '成员 $guildMembers${guildFunds > 0 ? ' · 资金 ${_fmt(guildFunds)}' : ''}'
                  : '未采集',
              t.ink),
        ]),
        const SizedBox(height: 14),
        OverviewAssets(server: widget.server),
        const SizedBox(height: 14),
        OasPanel(
          title: '御魂分组 · ${sets.length} 套',
          icon: Icons.donut_small_outlined,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: sets.take(12).map((MapEntry<String, dynamic> e) {
              final int n = (num.tryParse('${e.value}') ?? 0).toInt();
              return Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: Row(children: <Widget>[
                  SizedBox(
                      width: 96,
                      child: Text(e.key,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(fontSize: 12, color: t.ink))),
                  Expanded(
                    child: ClipRRect(
                      borderRadius: BorderRadius.circular(6),
                      child: LinearProgressIndicator(
                        value: (n / setMax).clamp(0.0, 1.0),
                        minHeight: 9,
                        backgroundColor: t.line,
                        valueColor: const AlwaysStoppedAnimation<Color>(
                            Color(0xff3a5c58)),
                      ),
                    ),
                  ),
                  SizedBox(
                      width: 52,
                      child: Text(_fmt(n),
                          textAlign: TextAlign.right,
                          style: TextStyle(fontSize: 11, color: t.inkSoft))),
                ]),
              );
            }).toList(),
          ),
        ),
      ],
    );
  }

  // ---------------------------------------------------------------- 御魂分析
  Widget _soulsBody(OasTone t) {
    final List<dynamic> rows =
        (_souls['results'] as List<dynamic>?) ?? <dynamic>[];
    final Map<String, dynamic> byDecision =
        (_souls['by_decision'] as Map<String, dynamic>?) ?? <String, dynamic>{};
    return OasPanel(
      title:
          '御魂分析 · ${_fmt(_souls['total'])} 颗 · 标准 ${_standardName(_souls['standard'])}',
      icon: Icons.auto_graph_outlined,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Wrap(spacing: 14, children: <Widget>[
            Text(
                '准入/评分：匹配 ${byDecision['keep'] ?? 0} · 观察 ${byDecision['observe'] ?? 0} · 弃用 ${byDecision['discard'] ?? 0}',
                style: TextStyle(fontSize: 11.5, color: t.inkSoft)),
            Text('口径：Σ 权重 ×(1+强化手数)',
                style: TextStyle(fontSize: 11.5, color: t.inkDim)),
            Text('显示前 ${rows.length > 40 ? 40 : rows.length} / ${_fmt(_souls['total'])} 条',
                style: TextStyle(fontSize: 11.5, color: t.inkDim)),
          ]),
          const SizedBox(height: 10),
          Row(children: <Widget>[
            _hdr(t, '御魂', 210),
            _hdr(t, '星', 45),
            _hdr(t, '等级', 55),
            _hdr(t, '分数', 70),
            _hdr(t, '规则', 240),
            _hdr(t, '决策', 80),
          ]),
          const Divider(height: 12),
          ...rows.take(40).map((dynamic raw) {
            final Map<String, dynamic> r = raw as Map<String, dynamic>;
            final num score = (r['score'] as num?) ?? 0;
            final String name =
                '${r['set_name'] ?? '?'} ${r['slot'] ?? '?'}号位';
            return Padding(
              padding: const EdgeInsets.symmetric(vertical: 5),
              child: Row(children: <Widget>[
                SizedBox(
                    width: 210,
                    child: Text(name,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(fontSize: 12, color: t.ink))),
                SizedBox(
                    width: 45,
                    child: Text('${r['quality'] ?? '-'}',
                        style: TextStyle(fontSize: 12, color: t.inkSoft))),
                SizedBox(
                    width: 55,
                    child: Text('+${r['level'] ?? 0}',
                        style: TextStyle(fontSize: 12, color: t.inkSoft))),
                SizedBox(
                    width: 70,
                    child: Text(score.toStringAsFixed(1),
                        style: TextStyle(
                            fontSize: 13,
                            fontWeight: FontWeight.w700,
                            color: _scoreColor(t, score)))),
                SizedBox(
                    width: 240,
                    child: Text('${r['rule_name'] ?? '-'}',
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(fontSize: 12, color: t.inkSoft))),
                SizedBox(
                    width: 80,
                    child: Text(_decision(r['decision']),
                        style: TextStyle(fontSize: 11.5, color: t.inkDim))),
              ]),
            );
          }),
        ],
      ),
    );
  }

  // ---------------------------------------------------------------- 面板计算
  Widget _dropdown(OasTone t, String value, List<String> items,
      ValueChanged<String?> onChanged, double width) {
    return Container(
      width: width,
      height: 34,
      padding: const EdgeInsets.symmetric(horizontal: 10),
      decoration: BoxDecoration(
        color: t.surfaceAlt,
        borderRadius: BorderRadius.circular(7),
        border: Border.all(color: t.line),
      ),
      child: DropdownButtonHideUnderline(
        child: DropdownButton<String>(
          value: items.contains(value) ? value : null,
          hint: Text(value, style: TextStyle(fontSize: 12, color: t.ink)),
          isExpanded: true,
          dropdownColor: t.surfaceAlt,
          icon: Icon(Icons.expand_more, size: 16, color: t.inkDim),
          style: TextStyle(fontSize: 12, color: t.ink),
          items: items
              .map((String s) => DropdownMenuItem<String>(
                  value: s,
                  child: Text(s,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(fontSize: 12, color: t.ink))))
              .toList(),
          onChanged: onChanged,
        ),
      ),
    );
  }

  Widget _headTailCards(OasTone t) {
    const List<List<String>> labels = <List<String>>[
      <String>['head', '二号位 · 头'],
      <String>['tail', '四号位 · 尾'],
      <String>['foot', '六号位 · 脚'],
    ];
    final Map<String, dynamic> ht =
        (_page[2]?['headtail'] as Map<String, dynamic>?) ?? <String, dynamic>{};
    if (ht.isEmpty) return const SizedBox.shrink();
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: labels.map((List<String> pair) {
        final Map<String, dynamic> block =
            (ht[pair[0]] as Map<String, dynamic>?) ?? <String, dynamic>{};
        final List<dynamic> rows =
            (block['top'] as List<dynamic>?) ?? <dynamic>[];
        return Expanded(
          child: Container(
            margin: const EdgeInsets.only(right: 10),
            padding: const EdgeInsets.fromLTRB(12, 10, 12, 10),
            decoration: BoxDecoration(
              color: t.surface,
              borderRadius: BorderRadius.circular(8),
              border: Border.all(color: t.line),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Row(children: <Widget>[
                  Text(pair[1],
                      style: TextStyle(
                          fontSize: 12,
                          fontWeight: FontWeight.w700,
                          color: t.gold)),
                  const SizedBox(width: 8),
                  Text('候选 ${block['candidates'] ?? '-'}',
                      style: TextStyle(fontSize: 10.5, color: t.inkDim)),
                ]),
                const SizedBox(height: 6),
                ...rows.map((dynamic raw) {
                  final Map<String, dynamic> r = raw as Map<String, dynamic>;
                  final num score = (r['score'] as num?) ?? 0;
                  return Padding(
                    padding: const EdgeInsets.symmetric(vertical: 3),
                    child: Row(children: <Widget>[
                      Expanded(
                        child: Text('${r['set_id'] ?? '-'} +${r['level'] ?? 0}',
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(fontSize: 11.5, color: t.ink)),
                      ),
                      SizedBox(
                        width: 46,
                        child: Text(score.toStringAsFixed(0),
                            textAlign: TextAlign.right,
                            style: TextStyle(
                                fontSize: 11.5,
                                fontWeight: FontWeight.w700,
                                color: _scoreColor(t, score))),
                      ),
                    ]),
                  );
                }),
              ],
            ),
          ),
        );
      }).toList(),
    );
  }

  Widget _panelBody(OasTone t) {
    if (_pageLoading[2] == true) return _empty(t, '正在读取面板数据…');
    if (_pageError[2] != null) {
      return _retryRow(t, 2, '数据暂不可用：${_pageError[2]}');
    }
    if (!_page.containsKey(2)) return _empty(t, '正在读取面板数据…');
    final Map<String, dynamic> opt = _opt ?? <String, dynamic>{};
    final Map<String, dynamic> panel =
        (opt['panel'] as Map<String, dynamic>?) ?? <String, dynamic>{};
    final List<dynamic> picks = (opt['picks'] as List<dynamic>?) ?? <dynamic>[];
    final List<dynamic> upgrades =
        (opt['upgrades'] as List<dynamic>?) ?? <dynamic>[];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Row(children: <Widget>[
          Text('目标式神', style: TextStyle(fontSize: 11.5, color: t.inkDim)),
          const SizedBox(width: 8),
          _dropdown(t, _selName, _names, (String? v) {
            setState(() => _selName = v ?? _selName);
            _optimize();
          }, 170),
          const SizedBox(width: 14),
          Text('目标指标', style: TextStyle(fontSize: 11.5, color: t.inkDim)),
          const SizedBox(width: 8),
          _dropdown(
              t,
              _metrics[_metricIdx][0],
              _metrics.map((List<String> m) => m[0]).toList(),
              (String? v) {
            final int i =
                _metrics.indexWhere((List<String> m) => m[0] == (v ?? ''));
            setState(() => _metricIdx = i < 0 ? 0 : i);
            _optimize();
          }, 150),
          const SizedBox(width: 14),
          SizedBox(
            height: 34,
            child: TextButton(
              onPressed: _optLoading ? null : _optimize,
              style: TextButton.styleFrom(
                foregroundColor: t.gold,
                side: BorderSide(color: t.line),
                shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(7)),
              ),
              child: Text(_optLoading ? '计算中…' : '重新计算',
                  style: const TextStyle(fontSize: 12)),
            ),
          ),
        ]),
        if (_optError != null) _empty(t, '计算失败：$_optError'),
        const SizedBox(height: 12),
        if (opt.isNotEmpty)
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: <Widget>[
            Expanded(
              flex: 2,
              child: OasPanel(
                title: '最优面板 · $_selName',
                icon: Icons.speed_outlined,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Row(
                        crossAxisAlignment: CrossAxisAlignment.end,
                        children: <Widget>[
                          Text(
                              num.tryParse('${opt['metric_value']}')
                                      ?.toStringAsFixed(2) ??
                                  '-',
                              style: TextStyle(
                                  fontSize: 26,
                                  fontWeight: FontWeight.w700,
                                  color: t.gold)),
                          const SizedBox(width: 8),
                          Padding(
                            padding: const EdgeInsets.only(bottom: 4),
                            child: Text('${opt['metric'] ?? ''}',
                                style: TextStyle(
                                    fontSize: 10.5, color: t.inkDim)),
                          ),
                        ]),
                    const SizedBox(height: 8),
                    Wrap(spacing: 14, runSpacing: 6, children: <Widget>[
                      ...panel.entries.map((MapEntry<String, dynamic> e) =>
                          SizedBox(
                            width: 92,
                            child: Row(children: <Widget>[
                              SizedBox(
                                width: 38,
                                child: Text(_attrLabel[e.key] ?? e.key,
                                    style: TextStyle(
                                        fontSize: 11, color: t.inkDim)),
                              ),
                              Text(_attr(e.key, e.value),
                                  style: TextStyle(
                                      fontSize: 11.5, color: t.ink)),
                            ]),
                          )),
                    ]),
                  ],
                ),
              ),
            ),
            const SizedBox(width: 10),
            Expanded(
              flex: 3,
              child: OasPanel(
                title: '配装 6 槽',
                icon: Icons.grid_view_outlined,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Row(children: <Widget>[
                      _hdr(t, '槽位', 50),
                      _hdr(t, '套装', 150),
                      _hdr(t, '主属性', 100),
                      _hdr(t, '等级', 50),
                      _hdr(t, '索引', 60),
                    ]),
                    const Divider(height: 12),
                    ...picks.map((dynamic raw) {
                      final Map<String, dynamic> r =
                          raw as Map<String, dynamic>;
                      final String mainKey = '${r['main'] ?? ''}'
                          .replaceAll(RegExp(r'_(flat|rate)$'), '');
                      return Padding(
                        padding: const EdgeInsets.symmetric(vertical: 4),
                        child: Row(children: <Widget>[
                          SizedBox(
                              width: 50,
                              child: Text('${r['slot'] ?? '-'}号',
                                  style:
                                      TextStyle(fontSize: 12, color: t.ink))),
                          SizedBox(
                              width: 150,
                              child: Text('${r['set'] ?? '-'}',
                                  overflow: TextOverflow.ellipsis,
                                  style:
                                      TextStyle(fontSize: 12, color: t.ink))),
                          SizedBox(
                              width: 100,
                              child: Text(_attrLabel[mainKey] ?? mainKey,
                                  style: TextStyle(
                                      fontSize: 11.5, color: t.inkSoft))),
                          SizedBox(
                              width: 50,
                              child: Text('+${r['level'] ?? 0}',
                                  style: TextStyle(
                                      fontSize: 11.5, color: t.inkSoft))),
                          SizedBox(
                              width: 60,
                              child: Text('#${r['idx'] ?? '-'}',
                                  style:
                                      TextStyle(fontSize: 11, color: t.inkDim))),
                        ]),
                      );
                    }),
                  ],
                ),
              ),
            ),
          ]),
        const SizedBox(height: 12),
        OasPanel(
          title: '逐槽位提升建议 · ${upgrades.length} 条',
          icon: Icons.trending_up_outlined,
          child: upgrades.isEmpty
              ? _empty(t, '当前库存下这套已是该指标最优，没有更值得替换的槽位。')
              : Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: upgrades.take(8).map((dynamic raw) {
                    final Map<String, dynamic> r = raw as Map<String, dynamic>;
                    return Padding(
                      padding: const EdgeInsets.symmetric(vertical: 3),
                      child: Text(
                          '${r['slot'] ?? '-'}号位 → ${r['set'] ?? '-'} · 增益 ${r['gain'] ?? '?'}',
                          style: TextStyle(fontSize: 12, color: t.ink)),
                    );
                  }).toList(),
                ),
        ),
        const SizedBox(height: 12),
        _headTailCards(t),
      ],
    );
  }

  // ---------------------------------------------------------------- 式神录
  Widget _rosterBody(OasTone t) {
    if (_pageLoading[3] == true) return _empty(t, '正在读取式神录…');
    if (_pageError[3] != null) {
      return _retryRow(t, 3, '数据暂不可用：${_pageError[3]}');
    }
    if (!_page.containsKey(3)) return _empty(t, '正在读取式神录…');
    final Map<String, dynamic> roster =
        (_page[3]?['roster'] as Map<String, dynamic>?) ?? <String, dynamic>{};
    final List<dynamic> rows = (roster['rows'] as List<dynamic>?) ?? <dynamic>[];
    final int awakenedCount = rows
        .where((dynamic r) =>
            r is Map && (r['awakened'] == true || r['awakened'] == 1))
        .length;
    final Map<String, int> counts = <String, int>{};
    final Map<String, Map<String, dynamic>> first =
        <String, Map<String, dynamic>>{};
    for (final dynamic raw in rows) {
      if (raw is! Map) continue;
      final String n = '${raw['name'] ?? '?'}';
      counts[n] = (counts[n] ?? 0) + 1;
      first.putIfAbsent(n, () => Map<String, dynamic>.from(raw));
    }
    int rarityRank(dynamic rarity) {
      switch ('$rarity') {
        case 'SP':
          return 6;
        case 'SSR':
          return 5;
        case 'SR':
          return 4;
        case 'R':
          return 3;
        case 'N':
          return 2;
        default:
          return 0;
      }
    }

    final List<String> names = counts.keys.toList()
      ..sort((String a, String b) {
        final Map<String, dynamic> ra = first[a] ?? <String, dynamic>{};
        final Map<String, dynamic> rb = first[b] ?? <String, dynamic>{};
        final int byRarity =
            rarityRank(rb['rarity']).compareTo(rarityRank(ra['rarity']));
        if (byRarity != 0) return byRarity;
        final int byStar = (num.tryParse('${rb['star']}') ?? 0)
            .compareTo(num.tryParse('${ra['star']}') ?? 0);
        if (byStar != 0) return byStar;
        return counts[b]!.compareTo(counts[a]!);
      });
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Row(children: <Widget>[
          _statCard(t, '拥有', _fmt(roster['owned']), '含重复', t.gold),
          _statCard(t, '不同', _fmt(roster['owned_types']), '按名去重',
              const Color(0xff5fb3a1)),
          _statCard(t, '图鉴', _fmt(roster['catalog_total']), '全集',
              const Color(0xffc484d6)),
          _statCard(t, '觉醒', '$awakenedCount', '已觉醒 / 总数', t.ink),
        ]),
        const SizedBox(height: 12),
        OasPanel(
          title:
              '式神录 · 前 ${names.length > 60 ? 60 : names.length} / ${names.length} · 稀有度优先',
          icon: Icons.groups_outlined,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Row(children: <Widget>[
                _hdr(t, '式神', 200),
                _hdr(t, '稀有度', 80),
                _hdr(t, '星级', 70),
                _hdr(t, '等级', 70),
                _hdr(t, '觉醒', 70),
                _hdr(t, '数量', 70),
              ]),
              const Divider(height: 12),
              ...names.take(60).map((String n) {
                final Map<String, dynamic> r =
                    first[n] ?? <String, dynamic>{};
                final bool awk = r['awakened'] == true || r['awakened'] == 1;
                return Padding(
                  padding: const EdgeInsets.symmetric(vertical: 4),
                  child: Row(children: <Widget>[
                    SizedBox(
                        width: 200,
                        child: Text(n,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(fontSize: 12, color: t.ink))),
                    SizedBox(
                        width: 80,
                        child: Text('${r['rarity'] ?? '-'}',
                            style: TextStyle(fontSize: 11.5, color: t.gold))),
                    SizedBox(
                        width: 70,
                        child: Text('${r['star'] ?? '-'}★',
                            style: TextStyle(
                                fontSize: 11.5, color: t.inkSoft))),
                    SizedBox(
                        width: 70,
                        child: Text('Lv${r['level'] ?? '-'}',
                            style: TextStyle(
                                fontSize: 11.5, color: t.inkSoft))),
                    SizedBox(
                        width: 70,
                        child: Text(awk ? '已觉醒' : '未觉醒',
                            style:
                                TextStyle(fontSize: 11, color: t.inkDim))),
                    SizedBox(
                        width: 70,
                        child: Text('×${counts[n] ?? 0}',
                            style: TextStyle(
                                fontSize: 11.5, color: t.inkSoft))),
                  ]),
                );
              }),
            ],
          ),
        ),
      ],
    );
  }

  // ---------------------------------------------------------------- 寮管理
  Widget _guildBody(OasTone t) {
    if (_pageLoading[4] == true) return _empty(t, '正在读取寮数据…');
    if (_pageError[4] != null) {
      return _retryRow(t, 4, '数据暂不可用：${_pageError[4]}');
    }
    if (!_page.containsKey(4)) return _empty(t, '正在读取寮数据…');
    final Map<String, dynamic> g =
        (_page[4]?['guild'] as Map<String, dynamic>?) ?? <String, dynamic>{};
    final Map<String, dynamic> snap =
        (g['snapshot'] as Map<String, dynamic>?) ?? <String, dynamic>{};
    final String name = '${g['name'] ?? ''}'.trim();
    final List<dynamic> members =
        (g['member_rows'] as List<dynamic>?) ?? <dynamic>[];
    final List<dynamic> events =
        (g['event_rows'] as List<dynamic>?) ?? <dynamic>[];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Row(children: <Widget>[
          _statCard(t, '寮', name.isEmpty ? '未采集' : name,
              '等级 ${snap['level'] ?? '-'}', t.gold),
          _statCard(
              t,
              '成员',
              _fmt(snap['activeMemberCount'] ?? snap['members'] ?? 0),
              '活跃 ${snap['activeMemberCount'] ?? '-'}',
              const Color(0xff5fb3a1)),
          _statCard(t, '资金', _fmt(snap['funds']), '寮资金',
              const Color(0xffc484d6)),
          _statCard(t, '斗技分', _fmt(snap['pvpScore']), '本寮积分', t.ink),
        ]),
        const SizedBox(height: 12),
        OasPanel(
          title: '成员名单 · ${members.length} 行',
          icon: Icons.people_outline,
          child: members.isEmpty
              ? _empty(t,
                  '接口无成员明细，仅汇总快照：${snap['members'] ?? '-'} 人。')
              : Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: members.take(30).map((dynamic raw) {
                    final Map<String, dynamic> r = raw as Map<String, dynamic>;
                    return Padding(
                      padding: const EdgeInsets.symmetric(vertical: 3),
                      child: Row(children: <Widget>[
                        SizedBox(
                            width: 170,
                            child: Text('${r['name'] ?? '-'}',
                                overflow: TextOverflow.ellipsis,
                                style: TextStyle(fontSize: 12, color: t.ink))),
                        SizedBox(
                            width: 90,
                            child: Text('${r['role'] ?? '-'}',
                                style: TextStyle(
                                    fontSize: 11.5, color: t.inkSoft))),
                        Text('${r['last_active'] ?? r['lastActive'] ?? ''}',
                            style: TextStyle(fontSize: 11, color: t.inkDim)),
                      ]),
                    );
                  }).toList(),
                ),
        ),
        const SizedBox(height: 12),
        OasPanel(
          title: '寮动态 · ${events.length} 条',
          icon: Icons.campaign_outlined,
          child: events.isEmpty
              ? _empty(t, '接口无动态（events=${g['events'] ?? 0}）。')
              : Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: events.take(12).map((dynamic raw) {
                    final Map<String, dynamic> r = raw as Map<String, dynamic>;
                    return Padding(
                      padding: const EdgeInsets.symmetric(vertical: 3),
                      child: Text(
                          '${r['kind'] ?? '-'} · ${r['name'] ?? r['title'] ?? '-'} · ${r['at'] ?? r['time'] ?? ''}',
                          style: TextStyle(fontSize: 12, color: t.ink)),
                    );
                  }).toList(),
                ),
        ),
      ],
    );
  }

  // ---------------------------------------------------------------- 资料库
  Widget _libraryBody(OasTone t) {
    if (_pageLoading[5] == true) return _empty(t, '正在读取资料库…');
    if (_pageError[5] != null) {
      return _retryRow(t, 5, '数据暂不可用：${_pageError[5]}');
    }
    if (!_page.containsKey(5)) return _empty(t, '正在读取资料库…');
    final Map<String, dynamic> lib =
        (_page[5]?['lib'] as Map<String, dynamic>?) ?? <String, dynamic>{};
    final Map<String, dynamic> tables =
        (lib['table_counts'] as Map<String, dynamic>?) ?? <String, dynamic>{};
    final Map<String, dynamic> docs =
        (lib['documents'] as Map<String, dynamic>?) ?? <String, dynamic>{};
    final List<MapEntry<String, dynamic>> tableRows = tables.entries.toList()
      ..sort((MapEntry<String, dynamic> a, MapEntry<String, dynamic> b) =>
          (num.tryParse('${b.value}') ?? 0)
              .compareTo(num.tryParse('${a.value}') ?? 0));
    final List<MapEntry<String, dynamic>> docRows = docs.entries.toList();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Row(children: <Widget>[
          _statCard(t, '数据表', '${lib['tables'] ?? '-'}', '本机 sqlite', t.gold),
          _statCard(t, '文档', '${docRows.length}', '内置资料',
              const Color(0xff5fb3a1)),
          _statCard(t, '御魂行', _fmt(tables['inventory_item']), '御魂明细',
              const Color(0xffc484d6)),
          _statCard(t, '式神行', _fmt(tables['owned_shikigami']), '持有式神',
              t.ink),
        ]),
        const SizedBox(height: 12),
        Row(crossAxisAlignment: CrossAxisAlignment.start, children: <Widget>[
          Expanded(
            flex: 3,
            child: OasPanel(
              title: '数据表行数 · 前 14',
              icon: Icons.table_chart_outlined,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children:
                    tableRows.take(14).map((MapEntry<String, dynamic> e) {
                  return Padding(
                    padding: const EdgeInsets.symmetric(vertical: 3),
                    child: Row(children: <Widget>[
                      Expanded(
                        child: Text(_tableLabel[e.key] ?? e.key,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(fontSize: 12, color: t.ink)),
                      ),
                      Text(_fmt(e.value),
                          style:
                              TextStyle(fontSize: 11.5, color: t.inkSoft)),
                    ]),
                  );
                }).toList(),
              ),
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            flex: 3,
            child: OasPanel(
              title: '文档目录 · ${docRows.length}',
              icon: Icons.library_books_outlined,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: docRows.map((MapEntry<String, dynamic> e) {
                  final Map<String, dynamic> d = (e.value is Map)
                      ? Map<String, dynamic>.from(e.value as Map)
                      : <String, dynamic>{};
                  final List<String> nums = <String>[];
                  for (final MapEntry<String, dynamic> x in d.entries) {
                    if (nums.length >= 2) break;
                    if (x.value is num) nums.add('${x.key} ${x.value}');
                  }
                  return Padding(
                    padding: const EdgeInsets.symmetric(vertical: 3),
                    child: Row(children: <Widget>[
                      SizedBox(
                          width: 130,
                          child: Text(_docLabel[e.key] ?? e.key,
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(fontSize: 11.5, color: t.ink))),
                      Expanded(
                        child: Text(nums.join(' · '),
                            overflow: TextOverflow.ellipsis,
                            style:
                                TextStyle(fontSize: 11, color: t.inkSoft)),
                      ),
                    ]),
                  );
                }).toList(),
              ),
            ),
          ),
        ]),
      ],
    );
  }

  // ---------------------------------------------------------------- 框架
  Widget _pageBody(OasTone t) {
    switch (_tab) {
      case 1:
        return _soulsBody(t);
      case 2:
        return _panelBody(t);
      case 3:
        return _rosterBody(t);
      case 4:
        return _guildBody(t);
      case 5:
        return _libraryBody(t);
      default:
        return _overviewBody(t);
    }
  }

  @override
  Widget build(BuildContext context) {
    final OasTone t = OasTone.of(context);
    Widget body;
    if (_loading) {
      body = Padding(
        padding: const EdgeInsets.symmetric(vertical: 24),
        child: Text('正在读取本机数据…', style: TextStyle(color: t.inkDim)),
      );
    } else if (_error != null) {
      body = Padding(
        padding: const EdgeInsets.symmetric(vertical: 20),
        child: Row(children: <Widget>[
          Text('数据暂不可用：$_error',
              style: TextStyle(fontSize: 12, color: t.inkDim)),
          TextButton(onPressed: _load, child: const Text('重试')),
        ]),
      );
    } else {
      body = SingleChildScrollView(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            _tabBar(t),
            const SizedBox(height: 12),
            _pageBody(t),
            const SizedBox(height: 10),
            Text(
                '数据来源：tasks/Workbench + /workbench/* 接口（不启动外部程序；快照时点见资产卡标题）',
                style: TextStyle(fontSize: 10.5, color: t.inkDim)),
          ],
        ),
      );
    }
    return Padding(
      padding: const EdgeInsets.fromLTRB(4, 2, 4, 4),
      child: body,
    );
  }
}
