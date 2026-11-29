import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:oasx/component/oas_panel.dart';
import 'package:oasx/config/theme.dart';

/// 账号资产（按 OAS 配置隔离）：读 /workbench/assets/live?config=<选中配置>。
///
/// 数据来自本机读取（asset_live_watch 实时帧 + asset_collect_daemon 页采集），
/// 每项带 值/精度/最后成功时间/过期标记；切配置只看对应账号，绝不串号。
class OverviewAssets extends StatefulWidget {
  const OverviewAssets({super.key, required this.server, this.config = ''});

  final String server;
  final String config;

  @override
  State<OverviewAssets> createState() => _OverviewAssetsState();
}

class _OverviewAssetsState extends State<OverviewAssets> {
  static const List<String> _order = <String>[
    'jade', 'coin', 'ap', 's_jade', 'mystery_amulet', 'gold_ofuda',
    'honor', 'medal', 'contrib', 'skin_token', 'scale', 'demon_soul',
  ];
  static const Map<String, String> _cn = <String, String>{
    'jade': '勾玉', 'coin': '金币', 'ap': '体力', 's_jade': '魂玉',
    'mystery_amulet': '神秘的符咒', 'gold_ofuda': '金御札', 'honor': '荣誉',
    'medal': '勋章', 'contrib': '功勋', 'skin_token': '皮肤券',
    'scale': '大蛇鳞片', 'demon_soul': '逢魔之魂',
  };
  static const Map<String, String> _iconFile = <String, String>{
    'jade': 'jade', 'coin': 'coin', 'ap': 'action_point', 's_jade': 's_jade',
    'mystery_amulet': 'mystery_amulet', 'gold_ofuda': 'gold_ofuda',
    'honor': 'honor', 'medal': 'medal', 'contrib': 'contrib',
    'skin_token': 'skin_token', 'scale': 'scale', 'demon_soul': 'demon_soul',
  };

  bool _loading = true;
  bool _refreshing = false;
  String? _error;
  String _status = '';
  String? _profile;
  String? _serial;
  Map<String, dynamic> _items = <String, dynamic>{};
  String _capturedAt = '';
  String _lastAttempt = '';
  String _lastSource = '';
  String _lastError = '';
  Map<String, dynamic> _queue = <String, dynamic>{};
  Map<String, dynamic> _meta = <String, dynamic>{};
  int _logTick = 0;
  String _lastSig = '';
  String _viewSize = '';
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    _load();
    _timer = Timer.periodic(const Duration(seconds: 10), (_) => _load(silent: true));
  }

  @override
  void didUpdateWidget(OverviewAssets oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.config != widget.config) {
      setState(() {
        _items = <String, dynamic>{};
        _status = '';
        _capturedAt = '';
        _lastAttempt = '';
        _lastSource = '';
        _lastError = '';
      });
      _load();
    }
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<Map<String, dynamic>?> _get(String path) async {
    final HttpClient client = HttpClient();
    try {
      final HttpClientRequest req =
          await client.getUrl(Uri.parse('${widget.server}$path'));
      final HttpClientResponse res = await req.close();
      final String body = await res.transform(utf8.decoder).join();
      if (res.statusCode >= 400) return null;
      return jsonDecode(body) as Map<String, dynamic>;
    } finally {
      client.close();
    }
  }

  Future<void> _load({bool silent = false}) async {
    if (!silent) setState(() => _loading = true);
    try {
      final Map<String, dynamic>? live = await _get(
          '/workbench/assets/live?config=${Uri.encodeComponent(widget.config)}');
      if (live == null) {
        if (!silent && mounted) {
          setState(() {
            _loading = false;
            _error = '还没有 ${widget.config} 的资产数据（后台尚未成功读取）';
          });
        }
        return;
      }
      final Map<String, dynamic> state =
          (live['state'] as Map<String, dynamic>?) ?? <String, dynamic>{};
      final Map<String, dynamic> queue =
          (live['queue'] as Map<String, dynamic>?) ?? <String, dynamic>{};
      if (!mounted) return;
      setState(() {
        _items = (state['items'] as Map<String, dynamic>?) ?? <String, dynamic>{};
        _status = '${state['status'] ?? ''}';
        _profile = state['profile'] as String?;
        _serial = state['serial'] as String?;
        _capturedAt = '${state['captured_at'] ?? ''}'.replaceAll('T', ' ');
        _lastAttempt = '${state['last_attempt_at'] ?? ''}'.replaceAll('T', ' ');
        _lastSource = '${state['last_source'] ?? ''}';
        _lastError = '${state['last_error'] ?? ''}';
        _queue = queue;
        _meta = (state['meta'] as Map<String, dynamic>?) ?? <String, dynamic>{};
        _loading = false;
        _error = null;
      });
      // 轮询自证：release 版也能打到 stdout，用于核对"卡片真的在 10s 拉数据"
      _logTick++;
      final String sig = '$_capturedAt|$_lastAttempt|$_status|'
          '${_items['jade']?['value']}|${_items['coin']?['value']}|'
          '${_items['ap']?['value']}|${_items['skin_token']?['value']}|'
          '${_items['mystery_amulet']?['value']}|${_items['s_jade']?['value']}';
      final bool changed = sig != _lastSig;
      _lastSig = sig;
      if (changed || !silent || _logTick % 6 == 1) {
        debugPrint('[assets-ui]${changed ? '[change]' : ''} tick=$_logTick cfg=${widget.config} '
            'status=$_status complete=${state['complete']} '
            'jade=${_items['jade']?['value']}/${_items['jade']?['precision']} '
            'coin=${_items['coin']?['value']}/${_items['coin']?['precision']} '
            'ap=${_items['ap']?['value']}/${_items['ap']?['precision']} '
            'skin=${_items['skin_token']?['value']} ofuda=${_items['mystery_amulet']?['value']} '
            'view=$_viewSize captured=$_capturedAt attempt=$_lastAttempt');
      }
    } catch (e) {
      if (!mounted) return;
      if (!silent) {
        setState(() {
          _loading = false;
          _error = '$e';
        });
      }
    }
  }

  Future<void> _refresh() async {
    final String before = _capturedAt;
    setState(() => _refreshing = true);
    final HttpClient client = HttpClient();
    try {
      final HttpClientRequest req = await client.postUrl(
          Uri.parse('${widget.server}/workbench/assets/collect'));
      final List<int> body = utf8.encode(jsonEncode(<String, String>{
        'config': widget.config,
        'by': 'oasx',
      }));
      req.headers.contentType = ContentType.json;
      req.contentLength = body.length;
      req.add(body);
      await req.close();
    } catch (_) {
      // 后端不可达也继续轮询，界面会显示状态
    } finally {
      client.close();
    }
    for (int i = 0; i < 24; i++) {
      await Future<void>.delayed(const Duration(seconds: 5));
      await _load(silent: true);
      if (_capturedAt != before) break;
    }
    if (mounted) setState(() => _refreshing = false);
  }

  String _fmt(num n) {
    final String s = n.abs().round().toString();
    final StringBuffer out = StringBuffer();
    for (int i = 0; i < s.length; i++) {
      if (i > 0 && (s.length - i) % 3 == 0) out.write(',');
      out.write(s[i]);
    }
    return n < 0 ? '-$out' : out.toString();
  }

  String _valueText(Map<String, dynamic> it) {
    final String precision = '${it['precision'] ?? 'unknown'}';
    final dynamic value = it['value'];
    final String text = '${it['text'] ?? ''}';
    if (precision == 'approx') {
      // 金币/体力/上万勾玉只有「2667万 / 3.5万」简写：原样显示并标 ≈，不冒充精确值
      if (text.isNotEmpty) return '≈ $text';
      if (value is int) return '≈ ${_fmt(value)}';
      final String err = '${it['error'] ?? ''}';
      final int idx = err.indexOf('简写 ');
      final String raw = idx >= 0 ? err.substring(idx + 3) : err;
      return raw.isEmpty ? '≈ 未知' : '≈ $raw';
    }
    if (value is int) return _fmt(value);
    if (precision == 'unsupported') return '暂不支持';
    return '未知';
  }

  String _hhmmss(String ts) {
    final String t = ts.replaceAll('T', ' ');
    if (t.length >= 19) return t.substring(11, 19);
    if (t.length > 11) return t.substring(11);
    return t;
  }

  /// 平安志快照时间是 UTC（…Z），转本地并只显示时分秒；解析失败就原样返回。
  String _localHms(dynamic v) {
    final String s = '${v ?? ''}'.trim();
    if (s.isEmpty) return '';
    try {
      final DateTime d = DateTime.parse(s).toLocal();
      String two(int n) => n.toString().padLeft(2, '0');
      return '${two(d.hour)}:${two(d.minute)}:${two(d.second)}';
    } catch (_) {
      return s;
    }
  }

  String _metaText(Map<String, dynamic> it) {
    final String ts = '${it['last_ok_at'] ?? ''}'.replaceAll('T', ' ');
    final bool stale = it['stale'] == true;
    if (ts.isEmpty) return '未成功读过';
    final String today = DateTime.now().toIso8601String().substring(0, 10);
    final String short = ts.length >= 19
        ? (ts.startsWith(today) ? ts.substring(11, 19) : ts.substring(5, 19))
        : (ts.length >= 16 ? ts.substring(5, 16) : ts);
    return stale ? '$short · 过期' : short;
  }

  Widget _icon(OasTone t, String key) {
    final String? file = _iconFile[key];
    if (file != null) {
      return Image.asset('assets/currency/$file.png',
          width: 18,
          height: 18,
          errorBuilder: (BuildContext c, Object e, StackTrace? s) =>
              _badge(t, _cn[key] ?? key));
    }
    return _badge(t, _cn[key] ?? key);
  }

  Widget _badge(OasTone t, String cn) {
    return Container(
      width: 16,
      height: 16,
      alignment: Alignment.center,
      decoration: BoxDecoration(
        color: HSLColor.fromAHSL(1, (cn.hashCode.abs() % 360).toDouble(), 0.42, 0.42)
            .toColor(),
        borderRadius: BorderRadius.circular(4),
      ),
      child: Text(cn.isEmpty ? '?' : cn.substring(0, 1),
          style: const TextStyle(fontSize: 9.5, color: Colors.white)),
    );
  }

  Widget _chip(OasTone t, String key, Map<String, dynamic> it) {
    final String cn = _cn[key] ?? key;
    final bool stale = it['stale'] == true;
    final String precision = '${it['precision'] ?? 'unknown'}';
    final Color valueColor = precision == 'unsupported'
        ? t.inkDim
        : (stale ? t.inkSoft : t.ink);
    return Container(
      width: 124,
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
      decoration:
          BoxDecoration(color: t.surfaceAlt, borderRadius: BorderRadius.circular(8)),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          Row(children: <Widget>[
            _icon(t, key),
            const SizedBox(width: 5),
            Text(cn, style: TextStyle(fontSize: 11, color: t.inkSoft)),
          ]),
          const SizedBox(height: 3),
          Text(_valueText(it),
              style: TextStyle(
                  fontSize: 14, fontWeight: FontWeight.w700, color: valueColor)),
          const SizedBox(height: 1),
          Text(_metaText(it), style: TextStyle(fontSize: 9, color: t.inkDim)),
        ],
      ),
    );
  }

  String get _statusText {
    final String q = '${_queue['status'] ?? ''}';
    if (q == 'queued') return '排队中（托管运行中，等空闲）';
    if (q == 'collecting') return '读取中…';
    if (_status == 'ok') return '读取成功';
    if (_status == 'partial') return '部分成功（部分项未读到）';
    if (_status == 'failed') return '读取失败（显示上次成功值）';
    return '';
  }

  @override
  Widget build(BuildContext context) {
    final Size vs = MediaQuery.sizeOf(context);
    _viewSize = '${vs.width.round()}x${vs.height.round()}';
    final OasTone t = OasTone.of(context);
    final String cfg = widget.config.isEmpty ? '未选择配置' : widget.config;
    final String who =
        (_profile == null || _profile!.isEmpty) ? '角色未确认' : _profile!;

    Widget body;
    if (_loading) {
      body = Padding(
        padding: const EdgeInsets.symmetric(vertical: 12),
        child: Text('正在读取 $cfg 的账号资产…', style: TextStyle(color: t.inkDim)),
      );
    } else if (_error != null) {
      body = Row(children: <Widget>[
        Expanded(child: Text(_error!, style: TextStyle(fontSize: 12, color: t.inkDim))),
        TextButton(onPressed: () => _load(), child: const Text('重试')),
      ]);
    } else {
      body = Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Wrap(spacing: 12, children: <Widget>[
            Text('$cfg · $who${_serial == null ? '' : ' · $_serial'}',
                style: TextStyle(fontSize: 11.5, color: t.inkSoft)),
            Text(_statusText, style: TextStyle(fontSize: 11.5, color: t.gold)),
            Text(_capturedAt.isEmpty ? '尚无完整成功记录' : '完整读取于 $_capturedAt',
                style: TextStyle(fontSize: 11.5, color: t.inkDim)),
            Text(_lastAttempt.isEmpty ? '' : '最后尝试 ${_hhmmss(_lastAttempt)} · ${_lastSource.isEmpty ? '未知来源' : _lastSource}',
                style: TextStyle(fontSize: 11.5, color: t.inkDim)),
            if (_localHms(_meta['paz_captured_at']).isNotEmpty)
              Text('数据快照 ${_localHms(_meta['paz_captured_at'])}（平安志实采）',
                  style: TextStyle(fontSize: 11.5, color: t.gold)),
            if (_meta['realm_cards'] != null)
              Text('结界卡 ${_meta['realm_cards']} · 御魂 ${_meta['souls']} · 式神 ${_meta['shikigami']}',
                  style: TextStyle(fontSize: 11.5, color: t.inkSoft)),
            if (_lastError.isNotEmpty)
              Text('失败原因：$_lastError',
                  style: const TextStyle(fontSize: 11.5, color: Colors.orangeAccent)),
          ]),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: _order
                .map((String k) =>
                    _chip(t, k, (_items[k] as Map<String, dynamic>?) ?? <String, dynamic>{}))
                .toList(),
          ),
          const SizedBox(height: 8),
          Text(
              _meta['realm_cards'] != null
                  ? '结界卡：${_meta['realm_cards']} 张（己方+寄养，来自平安志快照 ${'${_meta['paz_captured_at'] ?? ''}'.replaceAll('T', ' ').replaceAll('Z', '')}）'
                  : '结界卡：平安志快照未提供（UI 采集读不到结界卡位）',
              style: TextStyle(fontSize: 10.5, color: t.inkDim)),
          const SizedBox(height: 2),
          Text(
              '数据源：平安志快照（12 项全精确，含金币）→ 无快照时退回界面读取（勾玉/体力/商店三项）· '
              '≈ 表示只有「2667万」这类简写',
              style: TextStyle(fontSize: 10.5, color: t.inkDim)),
        ],
      );
    }

    return OasPanel(
      title: '账号资产 · $cfg',
      icon: Icons.savings_outlined,
      trailing: TextButton.icon(
        onPressed: _refreshing ? null : _refresh,
        icon: _refreshing
            ? const SizedBox(
                width: 13, height: 13, child: CircularProgressIndicator(strokeWidth: 2))
            : const Icon(Icons.refresh, size: 15),
        label: Text(_refreshing ? '读取中…' : '刷新', style: const TextStyle(fontSize: 12)),
        style: TextButton.styleFrom(foregroundColor: t.gold),
      ),
      child: body,
    );
  }
}
