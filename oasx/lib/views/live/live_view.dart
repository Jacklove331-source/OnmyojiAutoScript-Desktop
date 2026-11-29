import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:get/get.dart';
import 'package:oasx/api/api_client.dart';
import 'package:oasx/config/theme.dart';
import 'package:oasx/model/script_model.dart';
import 'package:oasx/service/script_service.dart';
import 'package:oasx/views/live/live_monitor.dart';
import 'package:oasx/views/nav/view_nav.dart';

class LiveView extends StatefulWidget {
  const LiveView({super.key});

  @override
  State<LiveView> createState() => _LiveViewState();
}

class _LiveViewState extends State<LiveView> {
  late final TextEditingController _serverCtrl;
  late final TextEditingController _configCtrl;
  final _healthClient = Dio(BaseOptions(
      connectTimeout: const Duration(seconds: 3),
      receiveTimeout: const Duration(seconds: 4)));
  String _health = '正在读取 AI 修复状态';
  bool _reading = false;

  @override
  void initState() {
    super.initState();
    final args = Get.arguments is Map ? Get.arguments as Map : const {};
    final address = ApiClient().address;
    final server =
        address.startsWith(RegExp(r'https?://')) ? address : 'http://$address';
    final nav = Get.isRegistered<NavCtrl>() ? Get.find<NavCtrl>() : null;
    final selected = nav?.selectedScript.value;
    final account = selected != null && selected != 'Home'
        ? selected
        : (nav?.navNameList
                .firstWhere((name) => name != 'Home', orElse: () => 'oas1') ??
            'oas1');
    _serverCtrl =
        TextEditingController(text: args['server'] as String? ?? server);
    _configCtrl =
        TextEditingController(text: args['config'] as String? ?? account);
    _readHealth();
  }

  String get _server => _serverCtrl.text.trim().replaceAll(RegExp(r'/+$'), '');

  Future<void> _readHealth() async {
    if (_reading) return;
    _reading = true;
    try {
      final response = await _healthClient.get<dynamic>('$_server/ai/health',
          queryParameters: {'config': _configCtrl.text.trim()},
          options: Options(
              validateStatus: (status) => status != null && status < 500));
      if (!mounted) return;
      final data = response.data;
      setState(() {
        if (response.statusCode != 200 ||
            data is! Map ||
            data['config'] != _configCtrl.text.trim()) {
          _health = '服务端未提供 AI 修复状态';
        } else if (data['enabled'] != true) {
          _health = 'AI 修复未启用';
        } else if (data['has_key'] != true) {
          _health = 'AI 修复尚未配置 API 凭据';
        } else {
          _health = data['mode'] == 'auto' ? 'AI 修复已启用' : 'AI 修复处于观察模式';
        }
      });
    } catch (_) {
      if (mounted) setState(() => _health = '暂时无法读取 AI 修复状态');
    } finally {
      _reading = false;
    }
  }

  Widget _monitor() {
    final service =
        Get.isRegistered<ScriptService>() ? Get.find<ScriptService>() : null;
    if (service == null) {
      return LiveMonitor(server: _server, config: _configCtrl.text.trim());
    }
    return Obx(() {
      final model = service.findScriptModel(_configCtrl.text.trim());
      return LiveMonitor(
          server: _server,
          config: _configCtrl.text.trim(),
          taskRunning:
              model == null ? null : model.state.value == ScriptState.running);
    });
  }

  @override
  Widget build(BuildContext context) {
    final tone = OasTone.of(context);
    return Scaffold(
      appBar: AppBar(title: const Text('实时监控')),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(18),
        child:
            Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(children: [
            Expanded(
                flex: 3,
                child: TextField(
                    controller: _serverCtrl,
                    decoration: const InputDecoration(labelText: '服务端'),
                    onSubmitted: (_) => setState(() {}))),
            const SizedBox(width: 10),
            Expanded(
                flex: 2,
                child: TextField(
                    controller: _configCtrl,
                    decoration: const InputDecoration(labelText: '账号配置'),
                    onSubmitted: (_) => setState(() {}))),
            const SizedBox(width: 10),
            FilledButton(
                onPressed: () {
                  setState(() {});
                  _readHealth();
                },
                child: const Text('连接')),
          ]),
          const SizedBox(height: 16),
          _monitor(),
          const SizedBox(height: 12),
          Row(children: [
            Icon(Icons.health_and_safety_outlined, size: 18, color: tone.gold),
            const SizedBox(width: 8),
            Expanded(
                child: Text(_health, style: TextStyle(color: tone.inkSoft))),
            TextButton(onPressed: _readHealth, child: const Text('刷新状态')),
          ]),
        ]),
      ),
    );
  }

  @override
  void dispose() {
    _healthClient.close(force: true);
    _serverCtrl.dispose();
    _configCtrl.dispose();
    super.dispose();
  }
}
