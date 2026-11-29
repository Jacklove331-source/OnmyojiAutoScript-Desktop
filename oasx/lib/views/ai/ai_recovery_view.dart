import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:get/get.dart';
import 'package:oasx/component/oas_panel.dart';
import 'package:oasx/config/theme.dart';

/// Account-scoped AI repair dashboard + unified API configuration panel.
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

  // ---- API & 模型配置状态 ----
  bool _cfgLoading = false;
  bool _cfgSaving = false;
  bool _cfgTesting = false;
  bool _cfgUnsupported = false;
  bool _cfgExpanded = true;
  bool _obscureApiKey = true;
  bool _obscureSearchKey = true;

  bool _cfgEnabled = false;
  String _cfgMode = 'auto';
  bool _cfgCodeRepairEnabled = true;
  bool _hasApiKey = false;
  String _apiKeyMasked = '';
  String _searchProvider = '';
  bool _hasSearchApiKey = false;
  String _searchKeyMasked = '';

  String? _cfgFeedback;
  bool _cfgFeedbackOk = true;

  final _baseUrlCtrl = TextEditingController(text: 'https://api.deepseek.com');
  final _apiKeyCtrl = TextEditingController();
  final _modelCtrl = TextEditingController(text: 'deepseek-flash');
  final _repairModelCtrl = TextEditingController(text: 'deepseek-flash');
  final _lineupModelCtrl = TextEditingController(text: 'deepseek-flash');
  final _searchKeyCtrl = TextEditingController();
  bool _reasoningSupported = false;
  bool _modelsLoading = false;
  final _thinkingLevels = <String, String>{
    'vision': 'high',
    'code': 'high',
    'lineup': 'high'
  };
  final _savedEfforts = <String, String>{
    'vision': 'high',
    'code': 'high',
    'lineup': 'high'
  };
  List<Map<String, dynamic>> _modelOptions = [
    {
      'id': 'deepseek-flash',
      'name': 'DeepSeek V4.1 Flash',
      'input_modalities': ['text', 'image']
    },
    {
      'id': 'deepseek-v4-pro',
      'name': 'DeepSeek V4 Pro',
      'input_modalities': ['text']
    },
  ];

  @override
  void initState() {
    super.initState();
    _client = widget.client ??
        Dio(BaseOptions(
            connectTimeout: const Duration(seconds: 4),
            receiveTimeout: const Duration(seconds: 15)));
    _refresh();
    if (!widget.compact) {
      _loadConfig();
    }
  }

  @override
  void didUpdateWidget(AiRecoveryView oldWidget) {
    super.didUpdateWidget(oldWidget);
    final serverChanged = oldWidget.server != widget.server;
    if (!serverChanged && oldWidget.config == widget.config) {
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
    if (serverChanged && !widget.compact) {
      _loadConfig();
    }
  }

  String get _serverBase => widget.server.replaceAll(RegExp(r'/+$'), '');

  Future<void> _refresh() async {
    if (!mounted || _loading) return;
    _poll?.cancel();
    final generation = _generation;
    final cancel = CancelToken();
    _cancel = cancel;
    setState(() => _loading = true);
    try {
      final response = await _client.get<dynamic>('$_serverBase/ai/health',
          queryParameters: {'config': widget.config},
          options: Options(
              headers: {'Cache-Control': 'no-cache'},
              validateStatus: (code) => code == 200 || code == 404),
          cancelToken: cancel);
      if (!mounted || generation != _generation) return;
      if (response.statusCode == 404) {
        setState(() => _error = '服务端尚未提供 AI 修复状态，更新服务端后可查看');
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
        setState(() => _error = '暂时无法读取 AI 修复状态，正在重试');
      }
    } catch (_) {
      if (mounted && generation == _generation) {
        setState(() => _error = 'AI 修复数据暂不可用，正在重试');
      }
    } finally {
      if (mounted && generation == _generation) {
        setState(() => _loading = false);
        _poll = Timer(const Duration(seconds: 15), _refresh);
      }
    }
  }

  void _applyConfigData(Map data) {
    _reasoningSupported = data['reasoning_settings_supported'] == true;
    final options = data['model_options'];
    if (options is List) {
      final models = options
          .whereType<Map>()
          .where((row) => row['id'] is String)
          .map((row) => Map<String, dynamic>.from(row))
          .toList();
      if (models.isNotEmpty) _modelOptions = models;
    }
    for (final entry in {
      'vision': '',
      'code': 'code_repair_',
      'lineup': 'lineup_'
    }.entries) {
      final effort =
          data['${entry.value}reasoning_effort']?.toString() ?? 'high';
      _savedEfforts[entry.key] =
          const {'low', 'high', 'max'}.contains(effort) ? effort : 'high';
      _thinkingLevels[entry.key] =
          data['${entry.value}thinking_enabled'] == false
              ? 'off'
              : _savedEfforts[entry.key]!;
    }
    _cfgEnabled = data['enabled'] == true;
    final mode = data['mode']?.toString() ?? 'auto';
    _cfgMode = (mode == 'observe' || mode == 'auto') ? mode : 'auto';
    _cfgCodeRepairEnabled = data['code_repair_enabled'] != false;
    final baseUrl = data['base_url']?.toString().trim() ?? '';
    if (baseUrl.isNotEmpty) _baseUrlCtrl.text = baseUrl;
    final model = data['model']?.toString().trim() ?? '';
    if (model.isNotEmpty) _modelCtrl.text = model;
    final repairModel = data['code_repair_model']?.toString().trim() ?? '';
    if (repairModel.isNotEmpty) _repairModelCtrl.text = repairModel;
    final lineupModel = data['lineup_model']?.toString().trim() ?? '';
    if (lineupModel.isNotEmpty) _lineupModelCtrl.text = lineupModel;
    _hasApiKey = data['has_api_key'] == true;
    _apiKeyMasked = data['api_key_masked']?.toString() ?? '';
    final sp = data['search_provider']?.toString().trim() ?? '';
    _searchProvider =
        const {'', 'bocha', 'tavily', 'serper'}.contains(sp) ? sp : '';
    _hasSearchApiKey = data['has_search_api_key'] == true;
    _searchKeyMasked = data['search_api_key_masked']?.toString() ?? '';
    // 未配置 Key 时强制展开，方便公开库首次使用直接配置
    if (!_hasApiKey) {
      _cfgExpanded = true;
    }
  }

  Future<void> _loadConfig() async {
    if (!mounted || _cfgLoading) return;
    setState(() {
      _cfgLoading = true;
      _cfgUnsupported = false;
    });
    try {
      final response = await _client.get<dynamic>(
        '$_serverBase/ai/config',
        options: Options(
          headers: {'Cache-Control': 'no-cache'},
          validateStatus: (code) => code == 200 || code == 404,
        ),
      );
      if (!mounted) return;
      if (response.statusCode == 404) {
        setState(() => _cfgUnsupported = true);
      } else if (response.data is Map) {
        setState(() {
          _applyConfigData(response.data as Map);
          _cfgUnsupported = false;
        });
      }
    } catch (_) {
      // 网络暂不可用时保留表单默认态，不打断状态轮询
    } finally {
      if (mounted) setState(() => _cfgLoading = false);
    }
  }

  Future<void> _saveConfig(
      {bool clearApiKey = false, bool clearSearchKey = false}) async {
    if (!mounted || _cfgSaving) return;
    setState(() {
      _cfgSaving = true;
      _cfgFeedback = null;
    });
    try {
      final payload = <String, dynamic>{
        'enabled': _cfgEnabled,
        'mode': _cfgMode,
        'code_repair_enabled': _cfgCodeRepairEnabled,
        'base_url': _baseUrlCtrl.text.trim(),
        'model': _modelCtrl.text.trim(),
        'code_repair_model': _repairModelCtrl.text.trim(),
        'lineup_model': _lineupModelCtrl.text.trim(),
        'search_provider': _searchProvider,
        'clear_api_key': clearApiKey,
        'clear_search_api_key': clearSearchKey,
      };
      if (_reasoningSupported) {
        for (final entry in {
          'vision': '',
          'code': 'code_repair_',
          'lineup': 'lineup_'
        }.entries) {
          payload['${entry.value}thinking_enabled'] =
              _thinkingLevels[entry.key] != 'off';
          payload['${entry.value}reasoning_effort'] = _savedEfforts[entry.key];
        }
      }
      final rawKey = _apiKeyCtrl.text.trim();
      if (!clearApiKey && rawKey.isNotEmpty) {
        payload['api_key'] = rawKey;
      }
      final rawSearchKey = _searchKeyCtrl.text.trim();
      if (!clearSearchKey && rawSearchKey.isNotEmpty) {
        payload['search_api_key'] = rawSearchKey;
      }

      final response = await _client.put<dynamic>(
        '$_serverBase/ai/config',
        data: payload,
        options: Options(
          headers: {'Cache-Control': 'no-cache'},
          validateStatus: (code) => code != null && code < 500,
        ),
      );
      if (!mounted) return;
      if (response.statusCode == 200 && response.data is Map) {
        setState(() {
          _applyConfigData(response.data as Map);
          _apiKeyCtrl.clear();
          _searchKeyCtrl.clear();
          _cfgFeedbackOk = true;
          _cfgFeedback = clearApiKey
              ? '已清除本地 API Key'
              : '配置已保存并热生效（AI 修复 / 自动阵容 / 御魂分析共用）';
        });
        unawaited(_refresh());
      } else {
        final detail = response.data is Map
            ? (response.data['detail']?.toString() ??
                'HTTP ${response.statusCode}')
            : 'HTTP ${response.statusCode}';
        setState(() {
          _cfgFeedbackOk = false;
          _cfgFeedback = '保存失败：$detail';
        });
      }
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _cfgFeedbackOk = false;
        _cfgFeedback = '保存失败，请确认 OAS 服务端正在运行';
      });
    } finally {
      if (mounted) setState(() => _cfgSaving = false);
    }
  }

  Future<void> _testConnection() async {
    if (!mounted || _cfgTesting) return;
    setState(() {
      _cfgTesting = true;
      _cfgFeedback = null;
    });
    try {
      final payload = <String, dynamic>{
        'base_url': _baseUrlCtrl.text.trim(),
        'model': _lineupModelCtrl.text.trim().isNotEmpty
            ? _lineupModelCtrl.text.trim()
            : _modelCtrl.text.trim(),
      };
      if (_reasoningSupported) {
        payload['thinking_enabled'] = _thinkingLevels['lineup'] != 'off';
        payload['reasoning_effort'] = _savedEfforts['lineup'];
      }
      final rawKey = _apiKeyCtrl.text.trim();
      if (rawKey.isNotEmpty) {
        payload['api_key'] = rawKey;
      }
      final response = await _client.post<dynamic>(
        '$_serverBase/ai/config/test',
        data: payload,
        options: Options(
          headers: {'Cache-Control': 'no-cache'},
          validateStatus: (code) => code != null && code < 500,
        ),
      );
      if (!mounted) return;
      if (response.statusCode == 200 && response.data is Map) {
        final data = response.data as Map;
        setState(() {
          _cfgFeedbackOk = data['ok'] == true;
          _cfgFeedback = data['message']?.toString() ??
              (_cfgFeedbackOk ? '连接测试成功' : '连接测试失败');
        });
      } else {
        final detail = response.data is Map
            ? (response.data['detail']?.toString() ??
                'HTTP ${response.statusCode}')
            : 'HTTP ${response.statusCode}';
        setState(() {
          _cfgFeedbackOk = false;
          _cfgFeedback = '测试失败：$detail';
        });
      }
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _cfgFeedbackOk = false;
        _cfgFeedback = '无法连接服务端进行 API 测试';
      });
    } finally {
      if (mounted) setState(() => _cfgTesting = false);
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
    if (_report!['enabled'] != true) return 'AI 修复未启用';
    if (_report!['has_key'] != true) return '等待配置 API 凭据';
    return _report!['mode'] == 'auto' ? 'AI 自动修复已启用' : '观察模式';
  }

  String get _statusHint {
    if (_error != null) return _error!;
    if (_report == null) return '正在读取当前账号的 AI 修复记录';
    if (_report!['enabled'] != true) return '当前账号不会由 AI 接管异常，可在下方开启';
    if (_report!['has_key'] != true) return '尚未配置 API Key，请直接在下方「API 与模型配置」中填写';
    return _report!['mode'] == 'auto'
        ? '异常触发后尝试自动修复，完成后验证任务是否继续'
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

  InputDecoration _fieldDecoration(
    OasTone tone, {
    required String label,
    String? hint,
    Widget? suffixIcon,
  }) {
    return InputDecoration(
      labelText: label,
      hintText: hint,
      isDense: true,
      filled: true,
      fillColor: tone.surface,
      labelStyle: TextStyle(color: tone.inkSoft, fontSize: 12),
      hintStyle: TextStyle(color: tone.inkDim, fontSize: 12),
      contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 11),
      suffixIcon: suffixIcon,
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(6),
        borderSide: BorderSide(color: tone.line),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(6),
        borderSide: BorderSide(color: tone.gold, width: 1.4),
      ),
    );
  }

  Future<void> _refreshModels() async {
    if (_modelsLoading) return;
    setState(() => _modelsLoading = true);
    try {
      final response = await _client.get<dynamic>('$_serverBase/ai/models');
      if (!mounted) return;
      final data = response.data;
      final rows = data is Map ? data['models'] : null;
      if (rows is List) {
        final models = rows
            .whereType<Map>()
            .where((row) => row['id'] is String)
            .map((row) => Map<String, dynamic>.from(row))
            .toList();
        if (models.isNotEmpty) {
          setState(() {
            _modelOptions = models;
            _cfgFeedbackOk = true;
            _cfgFeedback = data is Map && data['source'] == 'api'
                ? '已读取接口可用模型'
                : '已读取内置型号，保存 Key 后可刷新接口型号';
          });
        }
      }
    } catch (_) {
      if (mounted)
        setState(() {
          _cfgFeedbackOk = false;
          _cfgFeedback = '暂时无法刷新型号，已保留当前列表与选择';
        });
    } finally {
      if (mounted) setState(() => _modelsLoading = false);
    }
  }

  Future<void> _customModel(TextEditingController controller) async {
    var value = controller.text;
    final selected = await showDialog<String>(
        context: context,
        builder: (dialogContext) => AlertDialog(
              title: const Text('输入模型 ID'),
              content: TextFormField(
                  initialValue: value,
                  onChanged: (text) => value = text,
                  decoration: const InputDecoration(labelText: '模型 ID')),
              actions: [
                TextButton(
                    onPressed: () => Navigator.pop(dialogContext),
                    child: const Text('取消')),
                FilledButton(
                    onPressed: () => Navigator.pop(dialogContext, value.trim()),
                    child: const Text('确定')),
              ],
            ));
    if (mounted && selected != null && selected.isNotEmpty)
      setState(() => controller.text = selected);
  }

  Widget _modelChoice(OasTone tone, String role, String label,
      TextEditingController controller) {
    final selected = controller.text;
    final options = <String, Map<String, dynamic>>{
      for (final row in _modelOptions) row['id'].toString(): row
    };
    options.putIfAbsent(
        selected, () => {'id': selected, 'name': '$selected（当前自定义）'});
    final model = options[selected] ?? <String, dynamic>{};
    final effortInfo = model['effort'];
    final supported = effortInfo is Map ? effortInfo['supported_levels'] : null;
    final levels = supported is List
        ? supported
            .whereType<String>()
            .where((value) => const {'low', 'high', 'max'}.contains(value))
            .toList()
        : <String>['low', 'high', 'max'];
    final currentLevel = _thinkingLevels[role] ?? 'high';
    if (currentLevel != 'off' && !levels.contains(currentLevel))
      levels.add(currentLevel);
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      DropdownButtonFormField<String>(
        key: ValueKey('$role-model'),
        value: selected,
        isExpanded: true,
        isDense: true,
        decoration: _fieldDecoration(tone, label: label),
        items: [
          ...options.entries.map((entry) {
            final modalities = entry.value['input_modalities'];
            final supported = role != 'vision' ||
                modalities is! List ||
                modalities.contains('image');
            final name = entry.value['name']?.toString() ?? entry.key;
            return DropdownMenuItem(
                value: entry.key,
                enabled: supported,
                child: Text(supported ? name : '$name（不支持图片）',
                    overflow: TextOverflow.ellipsis));
          }),
          const DropdownMenuItem(
              value: '__custom__', child: Text('手动输入模型 ID…')),
        ],
        onChanged: _cfgSaving
            ? null
            : (value) {
                if (value == null) return;
                if (value == '__custom__') {
                  unawaited(_customModel(controller));
                  return;
                }
                setState(() => controller.text = value);
              },
      ),
      const SizedBox(height: 10),
      DropdownButtonFormField<String>(
        key: ValueKey('$role-reasoning'),
        value: currentLevel,
        isExpanded: true,
        isDense: true,
        decoration: _fieldDecoration(tone, label: '思考等级'),
        items: [
          const DropdownMenuItem(value: 'off', child: Text('普通模式（关闭思考）')),
          for (final level in levels)
            DropdownMenuItem(
                value: level,
                child: Text({
                  'low': '低 · low',
                  'high': '高 · high',
                  'max': '最高 · max'
                }[level]!)),
        ],
        onChanged: !_reasoningSupported || _cfgSaving
            ? null
            : (value) {
                if (value == null) return;
                setState(() {
                  _thinkingLevels[role] = value;
                  if (value != 'off') _savedEfforts[role] = value;
                });
              },
      ),
    ]);
  }

  Widget _apiConfigPanel(OasTone tone) {
    return OasPanel(
      title: 'API 与模型配置',
      icon: Icons.vpn_key_outlined,
      trailing: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (_hasApiKey)
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
              decoration: BoxDecoration(
                color: tone.jade.withOpacity(0.12),
                borderRadius: BorderRadius.circular(12),
                border: Border.all(color: tone.jade.withOpacity(0.4)),
              ),
              child: Text(
                _apiKeyMasked.isNotEmpty ? '已配置 $_apiKeyMasked' : '凭据已就绪',
                style: TextStyle(fontSize: 11, color: tone.jade),
              ),
            )
          else
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
              decoration: BoxDecoration(
                color: tone.vermilion.withOpacity(0.10),
                borderRadius: BorderRadius.circular(12),
                border: Border.all(color: tone.vermilion.withOpacity(0.35)),
              ),
              child: Text(
                '未配置 Key',
                style: TextStyle(fontSize: 11, color: tone.vermilion),
              ),
            ),
          const SizedBox(width: 8),
          TextButton.icon(
            onPressed: () => setState(() => _cfgExpanded = !_cfgExpanded),
            icon: Icon(
              _cfgExpanded ? Icons.expand_less : Icons.expand_more,
              size: 18,
            ),
            label: Text(_cfgExpanded ? '收起' : '展开配置'),
          ),
        ],
      ),
      child: _cfgUnsupported
          ? Text(
              '当前 OAS 服务端尚未开启 /ai/config 在线配置接口，请更新服务端后再试。',
              style: TextStyle(color: tone.inkSoft, fontSize: 12),
            )
          : !_cfgExpanded
              ? Text(
                  '当前接口：${_baseUrlCtrl.text} · 修复模型：${_modelCtrl.text} · 阵容/御魂模型：${_lineupModelCtrl.text}',
                  style: TextStyle(color: tone.inkSoft, fontSize: 12),
                )
              : Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text(
                      '在此填写自己的 DeepSeek 或任意 OpenAI 兼容 API（密钥仅保存在本机 config/ai_recovery.key 与 config/deepseek.json，不会随公开仓库上传）。AI 修复、自动阵容与御魂智能分析共用此凭据。',
                      style: TextStyle(color: tone.inkDim, fontSize: 12),
                    ),
                    const SizedBox(height: 12),
                    Wrap(
                      spacing: 20,
                      runSpacing: 10,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Switch(
                              value: _cfgEnabled,
                              activeColor: tone.vermilion,
                              onChanged: (v) => setState(() => _cfgEnabled = v),
                            ),
                            Text('启用 AI 修复',
                                style:
                                    TextStyle(color: tone.ink, fontSize: 13)),
                          ],
                        ),
                        Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Text('运行模式：',
                                style: TextStyle(
                                    color: tone.inkSoft, fontSize: 13)),
                            const SizedBox(width: 6),
                            DropdownButton<String>(
                              value: _cfgMode,
                              isDense: true,
                              underline: Container(height: 1, color: tone.line),
                              items: const [
                                DropdownMenuItem(
                                    value: 'auto', child: Text('自动修复 (auto)')),
                                DropdownMenuItem(
                                    value: 'observe',
                                    child: Text('仅观察建议 (observe)')),
                              ],
                              onChanged: (v) {
                                if (v != null) setState(() => _cfgMode = v);
                              },
                            ),
                          ],
                        ),
                        Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Switch(
                              value: _cfgCodeRepairEnabled,
                              activeColor: tone.vermilion,
                              onChanged: (v) =>
                                  setState(() => _cfgCodeRepairEnabled = v),
                            ),
                            Text('启用代码自动维修',
                                style:
                                    TextStyle(color: tone.ink, fontSize: 13)),
                          ],
                        ),
                      ],
                    ),
                    const SizedBox(height: 14),
                    LayoutBuilder(builder: (context, constraints) {
                      final wide = constraints.maxWidth >= 640;
                      final urlField = TextField(
                        controller: _baseUrlCtrl,
                        style: TextStyle(color: tone.ink, fontSize: 13),
                        decoration: _fieldDecoration(
                          tone,
                          label: 'API 接口地址 (Base URL)',
                          hint: 'https://api.deepseek.com',
                        ),
                      );
                      final keyField = TextField(
                        controller: _apiKeyCtrl,
                        obscureText: _obscureApiKey,
                        style: TextStyle(color: tone.ink, fontSize: 13),
                        decoration: _fieldDecoration(
                          tone,
                          label: 'API Key',
                          hint: _hasApiKey
                              ? '已配置 ($_apiKeyMasked)，留空则保持原密钥不变'
                              : '请输入 sk-... 密钥',
                          suffixIcon: IconButton(
                            tooltip: _obscureApiKey ? '显示密钥' : '隐藏密钥',
                            icon: Icon(
                              _obscureApiKey
                                  ? Icons.visibility_outlined
                                  : Icons.visibility_off_outlined,
                              size: 18,
                              color: tone.inkDim,
                            ),
                            onPressed: () => setState(
                                () => _obscureApiKey = !_obscureApiKey),
                          ),
                        ),
                      );
                      if (!wide) {
                        return Column(children: [
                          urlField,
                          const SizedBox(height: 10),
                          keyField,
                        ]);
                      }
                      return Row(children: [
                        Expanded(child: urlField),
                        const SizedBox(width: 12),
                        Expanded(child: keyField),
                      ]);
                    }),
                    const SizedBox(height: 12),
                    LayoutBuilder(builder: (context, constraints) {
                      final wide = constraints.maxWidth >= 640;
                      final m1 =
                          _modelChoice(tone, 'vision', '视觉 / 修复模型', _modelCtrl);
                      final m2 = _modelChoice(
                          tone, 'code', '代码维修模型', _repairModelCtrl);
                      final m3 = _modelChoice(
                          tone, 'lineup', '自动阵容 / 御魂分析模型', _lineupModelCtrl);
                      if (!wide) {
                        return Column(children: [
                          m1,
                          const SizedBox(height: 10),
                          m2,
                          const SizedBox(height: 10),
                          m3,
                        ]);
                      }
                      return Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Expanded(child: m1),
                            const SizedBox(width: 12),
                            Expanded(child: m2),
                            const SizedBox(width: 12),
                            Expanded(child: m3),
                          ]);
                    }),
                    const SizedBox(height: 6),
                    Text(
                        _reasoningSupported
                            ? '各组可独立选择模型和思考等级。等级越高通常耗时和用量越多，仍受现有预算限制。'
                            : '当前后端尚未支持思考设置，更新并重启后端后可选择等级。',
                        style: TextStyle(color: tone.inkSoft, fontSize: 12)),
                    Align(
                        alignment: Alignment.centerRight,
                        child: TextButton.icon(
                          onPressed: _modelsLoading ? null : _refreshModels,
                          icon: const Icon(Icons.refresh, size: 16),
                          label: Text(_modelsLoading ? '读取型号中…' : '刷新可用模型'),
                        )),
                    const SizedBox(height: 12),
                    LayoutBuilder(builder: (context, constraints) {
                      final wide = constraints.maxWidth >= 640;
                      final searchDrop = DropdownButtonFormField<String>(
                        value: _searchProvider,
                        isDense: true,
                        decoration: _fieldDecoration(
                          tone,
                          label: '联网攻略搜索增强（可选）',
                        ),
                        items: const [
                          DropdownMenuItem(
                              value: '', child: Text('默认内置（B站+公开源，免 Key）')),
                          DropdownMenuItem(
                              value: 'bocha', child: Text('博查搜索 (Bocha API)')),
                          DropdownMenuItem(
                              value: 'tavily',
                              child: Text('Tavily Search API')),
                          DropdownMenuItem(
                              value: 'serper',
                              child: Text('Serper Google API')),
                        ],
                        onChanged: (v) =>
                            setState(() => _searchProvider = v ?? ''),
                      );
                      final searchKeyField = TextField(
                        controller: _searchKeyCtrl,
                        enabled: _searchProvider.isNotEmpty,
                        obscureText: _obscureSearchKey,
                        style: TextStyle(color: tone.ink, fontSize: 13),
                        decoration: _fieldDecoration(
                          tone,
                          label: '搜索 API Key（选默认时无需填写）',
                          hint: _hasSearchApiKey
                              ? '已配置 ($_searchKeyMasked)，留空保持不变'
                              : '可选填写对应搜索服务的 Key',
                          suffixIcon: _searchProvider.isEmpty
                              ? null
                              : IconButton(
                                  icon: Icon(
                                    _obscureSearchKey
                                        ? Icons.visibility_outlined
                                        : Icons.visibility_off_outlined,
                                    size: 18,
                                    color: tone.inkDim,
                                  ),
                                  onPressed: () => setState(() =>
                                      _obscureSearchKey = !_obscureSearchKey),
                                ),
                        ),
                      );
                      if (!wide) {
                        return Column(children: [
                          searchDrop,
                          const SizedBox(height: 10),
                          searchKeyField,
                        ]);
                      }
                      return Row(children: [
                        Expanded(child: searchDrop),
                        const SizedBox(width: 12),
                        Expanded(child: searchKeyField),
                      ]);
                    }),
                    const SizedBox(height: 14),
                    Wrap(
                      spacing: 10,
                      runSpacing: 8,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        FilledButton.icon(
                          onPressed: _cfgSaving ? null : () => _saveConfig(),
                          style: FilledButton.styleFrom(
                            backgroundColor: tone.vermilion,
                            foregroundColor: Colors.white,
                            padding: const EdgeInsets.symmetric(
                                horizontal: 18, vertical: 11),
                          ),
                          icon: _cfgSaving
                              ? const SizedBox(
                                  width: 14,
                                  height: 14,
                                  child: CircularProgressIndicator(
                                      strokeWidth: 2, color: Colors.white))
                              : const Icon(Icons.save_outlined, size: 17),
                          label: Text(_cfgSaving ? '保存中...' : '保存配置'),
                        ),
                        OutlinedButton.icon(
                          onPressed: _cfgTesting ? null : _testConnection,
                          style: OutlinedButton.styleFrom(
                            foregroundColor: tone.ink,
                            side: BorderSide(color: tone.gold),
                            padding: const EdgeInsets.symmetric(
                                horizontal: 16, vertical: 11),
                          ),
                          icon: _cfgTesting
                              ? SizedBox(
                                  width: 14,
                                  height: 14,
                                  child: CircularProgressIndicator(
                                      strokeWidth: 2, color: tone.gold))
                              : Icon(Icons.network_check_outlined,
                                  size: 17, color: tone.gold),
                          label: Text(_cfgTesting ? '测试中...' : '测试连接'),
                        ),
                        if (_hasApiKey)
                          TextButton.icon(
                            onPressed: _cfgSaving
                                ? null
                                : () => _saveConfig(clearApiKey: true),
                            style: TextButton.styleFrom(
                                foregroundColor: tone.inkDim),
                            icon: const Icon(Icons.delete_outline, size: 16),
                            label: const Text('清除密钥'),
                          ),
                      ],
                    ),
                    if (_cfgFeedback != null) ...[
                      const SizedBox(height: 10),
                      Container(
                        padding: const EdgeInsets.symmetric(
                            horizontal: 12, vertical: 8),
                        decoration: BoxDecoration(
                          color: (_cfgFeedbackOk ? tone.jade : tone.vermilion)
                              .withOpacity(0.08),
                          borderRadius: BorderRadius.circular(6),
                          border: Border.all(
                              color:
                                  (_cfgFeedbackOk ? tone.jade : tone.vermilion)
                                      .withOpacity(0.35)),
                        ),
                        child: Row(
                          children: [
                            Icon(
                              _cfgFeedbackOk
                                  ? Icons.check_circle_outline
                                  : Icons.error_outline,
                              size: 16,
                              color:
                                  _cfgFeedbackOk ? tone.jade : tone.vermilion,
                            ),
                            const SizedBox(width: 8),
                            Expanded(
                              child: Text(
                                _cfgFeedback!,
                                style: TextStyle(
                                  fontSize: 12,
                                  color: _cfgFeedbackOk
                                      ? tone.jade
                                      : tone.vermilion,
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ],
                ),
    );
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
              icon: Icon(Icons.build_circle_outlined, size: 21, color: color),
              label: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('AI 修复 · $_status',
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
          title: 'AI 修复状态',
          icon: Icons.build_circle_outlined,
          trailing: TextButton.icon(
              onPressed: _loading ? null : _refresh,
              icon: const Icon(Icons.refresh, size: 17),
              label: Text(_loading ? '读取中' : '刷新状态')),
          child: status),
      const SizedBox(height: 14),
      _apiConfigPanel(tone),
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
    _baseUrlCtrl.dispose();
    _apiKeyCtrl.dispose();
    _modelCtrl.dispose();
    _repairModelCtrl.dispose();
    _lineupModelCtrl.dispose();
    _searchKeyCtrl.dispose();
    if (widget.client == null) _client.close(force: true);
    super.dispose();
  }
}
