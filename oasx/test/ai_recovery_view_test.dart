import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:oasx/views/ai/ai_recovery_view.dart';

class HealthAdapter implements HttpClientAdapter {
  HealthAdapter(this.reply);
  final Future<ResponseBody> Function(RequestOptions, int) reply;
  final requests = <RequestOptions>[];
  int healthCalls = 0;

  @override
  Future<ResponseBody> fetch(RequestOptions options, Stream<Uint8List>? stream,
      Future<void>? cancelFuture) {
    requests.add(options);
    if (options.path.endsWith('/ai/health')) {
      healthCalls++;
      return reply(options, healthCalls);
    }
    return reply(options, requests.length);
  }

  @override
  void close({bool force = false}) {}
}

ResponseBody jsonResp(Map<String, dynamic> body, {int status = 200}) =>
    ResponseBody.fromString(jsonEncode(body), status, headers: {
      'content-type': ['application/json']
    });

ResponseBody health(String config,
        {bool enabled = true, bool key = true, String mode = 'auto'}) =>
    jsonResp({
      'config': config,
      'enabled': enabled,
      'has_key': key,
      'mode': mode,
      'incidents': 13,
      'verified_recoveries': 0,
      'legacy_recoveries_need_review': 4,
      'pending_repairs': 2,
      'repair_requests': <dynamic>[],
      'recent_failures': <dynamic>[],
    });

ResponseBody aiConfig({bool hasKey = true, String masked = 'sk-a****9999'}) =>
    jsonResp({
      'enabled': true,
      'mode': 'auto',
      'code_repair_enabled': true,
      'reasoning_settings_supported': true,
      'thinking_enabled': true,
      'reasoning_effort': 'high',
      'code_repair_thinking_enabled': true,
      'code_repair_reasoning_effort': 'high',
      'lineup_thinking_enabled': true,
      'lineup_reasoning_effort': 'high',
      'base_url': 'https://api.deepseek.com',
      'model': 'deepseek-flash',
      'code_repair_model': 'deepseek-flash',
      'lineup_model': 'deepseek-flash',
      'has_api_key': hasKey,
      'api_key_masked': hasKey ? masked : '',
      'search_provider': '',
      'has_search_api_key': false,
      'search_api_key_masked': '',
    });

void main() {
  Widget view(Dio client, {String config = 'oas3'}) => MaterialApp(
      home: Scaffold(
          body: AiRecoveryView(
              server: 'http://localhost:22267',
              config: config,
              client: client)));
  Future<void> flush(WidgetTester tester) async {
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 10));
  }

  Future<void> dispose(WidgetTester tester) async {
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump();
  }

  testWidgets('model and reasoning choices are saved independently',
      (tester) async {
    Map? saved;
    final client = Dio()
      ..httpClientAdapter = HealthAdapter((req, _) async {
        if (req.path.endsWith('/ai/health')) return health('oas3');
        if (req.path.endsWith('/ai/config')) {
          if (req.method == 'PUT') saved = Map.from(req.data as Map);
          return aiConfig();
        }
        return ResponseBody.fromString('{}', 404);
      });
    await tester.pumpWidget(view(client));
    await flush(tester);
    expect(find.byKey(const ValueKey('vision-model')), findsOneWidget);
    expect(find.byKey(const ValueKey('code-model')), findsOneWidget);
    expect(find.byKey(const ValueKey('lineup-model')), findsOneWidget);
    await tester.ensureVisible(find.byKey(const ValueKey('code-model')));
    await tester.tap(find.byKey(const ValueKey('code-model')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('DeepSeek V4 Pro').last);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('code-reasoning')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('最高 · max').last);
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.byKey(const ValueKey('lineup-reasoning')));
    await tester.tap(find.byKey(const ValueKey('lineup-reasoning')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('低 · low').last);
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('保存配置'));
    await tester.tap(find.text('保存配置'));
    await flush(tester);
    expect(saved?['model'], 'deepseek-flash');
    expect(saved?['reasoning_effort'], 'high');
    expect(saved?['code_repair_model'], 'deepseek-v4-pro');
    expect(saved?['code_repair_reasoning_effort'], 'max');
    expect(saved?['lineup_reasoning_effort'], 'low');
    expect(saved?['thinking_enabled'], true);
    expect(saved?.containsKey('api_key'), false);
    await dispose(tester);
  });

  testWidgets('refreshes model catalog without changing current choices',
      (tester) async {
    final adapter = HealthAdapter((req, _) async {
      if (req.path.endsWith('/ai/models'))
        return jsonResp({
          'source': 'api',
          'models': [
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
          ]
        });
      return req.path.endsWith('/ai/config') ? aiConfig() : health('oas3');
    });
    final client = Dio()..httpClientAdapter = adapter;
    await tester.pumpWidget(view(client));
    await flush(tester);
    await tester.ensureVisible(find.text('刷新可用模型'));
    await tester.tap(find.text('刷新可用模型'));
    await flush(tester);
    expect(
        adapter.requests.where((req) => req.path.endsWith('/ai/models')).length,
        1);
    expect(find.text('已读取接口可用模型'), findsOneWidget);
    await dispose(tester);
  });

  testWidgets('reads the selected account and AI config cleanly',
      (tester) async {
    final adapter = HealthAdapter((req, _) async =>
        req.path.endsWith('/ai/config') ? aiConfig() : health('oas3'));
    final client = Dio()..httpClientAdapter = adapter;
    await tester.pumpWidget(view(client));
    await flush(tester);
    final healthReqs =
        adapter.requests.where((r) => r.path.endsWith('/ai/health')).toList();
    expect(healthReqs.length, 1);
    expect(healthReqs.single.method, 'GET');
    expect(healthReqs.single.queryParameters, {'config': 'oas3'});
    expect(find.text('AI 自动修复已启用'), findsOneWidget);
    expect(find.text('API 与模型配置'), findsOneWidget);
    expect(find.text('已配置 sk-a****9999'), findsOneWidget);
    expect(find.text('另有 4 条旧恢复记录待复核'), findsOneWidget);
    await dispose(tester);
  });

  testWidgets('observe mode is not described as automatic game operations',
      (tester) async {
    final client = Dio()
      ..httpClientAdapter = HealthAdapter((req, _) async =>
          req.path.endsWith('/ai/config')
              ? aiConfig()
              : health('oas3', mode: 'observe'));
    await tester.pumpWidget(view(client));
    await flush(tester);
    expect(find.text('观察模式'), findsOneWidget);
    expect(find.text('AI 自动修复已启用'), findsNothing);
    await dispose(tester);
  });

  testWidgets('disabled recovery and missing key remain distinct',
      (tester) async {
    final client = Dio()
      ..httpClientAdapter = HealthAdapter((req, i) async {
        if (req.path.endsWith('/ai/config')) return aiConfig(hasKey: false);
        return i == 1
            ? health('oas3', enabled: false)
            : health('oas1', key: false);
      });
    await tester.pumpWidget(view(client));
    await flush(tester);
    expect(find.text('AI 修复未启用'), findsOneWidget);
    await tester.pumpWidget(view(client, config: 'oas1'));
    await flush(tester);
    expect(find.text('等待配置 API 凭据'), findsOneWidget);
    await dispose(tester);
  });

  testWidgets('unsupported status endpoint is never shown as enabled',
      (tester) async {
    final client = Dio()
      ..httpClientAdapter =
          HealthAdapter((_, __) async => ResponseBody.fromString('{}', 404));
    await tester.pumpWidget(view(client));
    await flush(tester);
    expect(find.text('状态未更新'), findsOneWidget);
    expect(find.text('AI 自动修复已启用'), findsNothing);
    expect(find.textContaining('服务端尚未提供 AI 修复状态'), findsOneWidget);
    await dispose(tester);
  });

  testWidgets('rejects mismatched account data', (tester) async {
    final client = Dio()
      ..httpClientAdapter = HealthAdapter((req, _) async =>
          req.path.endsWith('/ai/config') ? aiConfig() : health('oas1'));
    await tester.pumpWidget(view(client));
    await flush(tester);
    expect(find.text('状态未更新'), findsOneWidget);
    expect(find.text('AI 自动修复已启用'), findsNothing);
    await dispose(tester);
  });

  testWidgets('late account response cannot overwrite the selected account',
      (tester) async {
    final delayed = Completer<ResponseBody>();
    final client = Dio()
      ..httpClientAdapter = HealthAdapter((req, i) {
        if (req.path.endsWith('/ai/config')) return Future.value(aiConfig());
        return i == 1
            ? delayed.future
            : Future.value(health('oas1', enabled: false));
      });
    await tester.pumpWidget(view(client));
    await flush(tester);
    await tester.pumpWidget(view(client, config: 'oas1'));
    await flush(tester);
    expect(find.text('AI 修复未启用'), findsOneWidget);
    delayed.complete(health('oas3'));
    await flush(tester);
    expect(find.text('AI 修复未启用'), findsOneWidget);
    expect(find.text('AI 自动修复已启用'), findsNothing);
    await dispose(tester);
  });

  testWidgets('saves API key and tests connectivity from UI', (tester) async {
    String? savedKey;
    final adapter = HealthAdapter((req, _) async {
      if (req.path.endsWith('/ai/health')) {
        return health('oas3', key: savedKey != null);
      }
      if (req.path.endsWith('/ai/config') && req.method == 'GET') {
        return aiConfig(hasKey: savedKey != null);
      }
      if (req.path.endsWith('/ai/config') && req.method == 'PUT') {
        final data = req.data is Map ? req.data as Map : <String, dynamic>{};
        savedKey = data['api_key']?.toString();
        return aiConfig(hasKey: true, masked: 'sk-n****8888');
      }
      if (req.path.endsWith('/ai/config/test') && req.method == 'POST') {
        expect((req.data as Map)['thinking_enabled'], true);
        expect((req.data as Map)['reasoning_effort'], 'high');
        return jsonResp({
          'ok': true,
          'latency_ms': 185,
          'model': 'deepseek-chat',
          'message': '连接成功（HTTP 200，耗时 185 ms）',
        });
      }
      return ResponseBody.fromString('{}', 404);
    });
    final client = Dio()..httpClientAdapter = adapter;
    await tester.pumpWidget(view(client));
    await flush(tester);

    expect(find.text('未配置 Key'), findsOneWidget);
    await tester.enterText(
      find.widgetWithText(TextField, 'API Key'),
      'sk-new-test-8888',
    );
    await tester.ensureVisible(find.text('保存配置'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('保存配置'));
    await flush(tester);
    expect(savedKey, 'sk-new-test-8888');
    expect(find.text('已配置 sk-n****8888'), findsOneWidget);

    await tester.ensureVisible(find.text('测试连接'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('测试连接'));
    await flush(tester);
    expect(find.textContaining('连接成功'), findsOneWidget);
    await dispose(tester);
  });
}
