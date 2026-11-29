import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:oasx/core/network/http_client.dart';
import 'package:oasx/core/network/server_profile.dart';
import 'package:oasx/core/logging/log_store.dart';

class TestAdapter implements HttpClientAdapter {
  final Future<ResponseBody> Function(RequestOptions) handler;
  TestAdapter(this.handler);
  @override
  Future<ResponseBody> fetch(RequestOptions options,
          Stream<Uint8List>? requestStream, Future<void>? cancelFuture) =>
      handler(options);
  @override
  void close({bool force = false}) {}
}

ResponseBody jsonResponse(Object? value) =>
    ResponseBody.fromString(jsonEncode(value), 200, headers: {
      'content-type': ['application/json']
    });

void main() {
  test('profiles preserve reverse proxy paths and HTTPS websocket security',
      () {
    final profile = ServerProfile.manual('https://example.org/oas/');
    expect(profile.resolve('/home').toString(), 'https://example.org/oas/home');
    expect(profile.webSocket('/ws/oas1').toString(),
        'wss://example.org/oas/ws/oas1');
    expect(profile.id, ServerProfile.manual('https://example.org/oas').id);
    for (final address in [
      'file:///tmp',
      'http://user:secret@host',
      'host?q=1'
    ]) {
      expect(() => ServerProfile.manual(address), throwsArgumentError);
    }
  });

  test('cached payloads are copied and never cross profiles', () async {
    var requests = 0;
    final dio = Dio()
      ..httpClientAdapter = TestAdapter((request) async {
        requests++;
        return jsonResponse({'host': request.uri.host});
      });
    final client =
        OasHttpClient(dio: dio, profile: ServerProfile.manual('a.test'));
    final cache = buildCacheOptions(const Duration(seconds: 30));
    final first = await client.request<Map>('GET', '/x', options: cache);
    first.data!['host'] = 'mutated';
    final again = await client.request<Map>('GET', '/x', options: cache);
    expect(again.data!['host'], 'a.test');
    expect(requests, 1);
    client.selectProfile(ServerProfile.manual('b.test'));
    final other = await client.request<Map>('GET', '/x', options: cache);
    expect(other.data!['host'], 'b.test');
    expect(requests, 2);
    client.close();
  });

  test('late response from a former profile cannot become a success', () async {
    final started = Completer<void>();
    final delayed = Completer<ResponseBody>();
    final dio = Dio()
      ..httpClientAdapter = TestAdapter((request) {
        started.complete();
        return delayed.future;
      });
    final client =
        OasHttpClient(dio: dio, profile: ServerProfile.manual('a.test'));
    final pending = client.request<Map>('GET', '/slow');
    await started.future;
    client.selectProfile(ServerProfile.manual('b.test'));
    delayed.complete(jsonResponse({'old': true}));
    final result = await pending;
    expect(result.isSuccess, isFalse);
    expect(result.failure!.cancelled, isTrue);
    expect(result.failure!.profileId, ServerProfile.manual('a.test').id);
    client.close();
  });

  test('server errors are typed and broadcast without a widget dependency',
      () async {
    final dio = Dio()
      ..httpClientAdapter =
          TestAdapter((_) async => ResponseBody.fromString('unavailable', 503));
    final client = OasHttpClient(dio: dio);
    final notice = client.failures.first;
    final result = await client.request<Object?>('GET', '/x');
    expect(result.failure!.code, 503);
    expect((await notice).code, 503);
    client.close();
  });

  test('ring keeps chronological tail, filters and exports structured records',
      () {
    final store = LogStore(capacity: 3);
    for (var i = 0; i < 6; i++) {
      store.append('INFO $i');
    }
    expect(store.snapshot().map((e) => e.text), ['INFO 3', 'INFO 4', 'INFO 5']);
    store.append('{"level":"ERROR","message":"failed","task":"soul"}');
    expect(
        store.snapshot(level: 'ERROR', search: 'soul').single.text, 'failed');
    expect((jsonDecode(store.exportJson()) as List).last['task'], 'soul');
    store.clear();
    expect(store.length, 0);
    store.dispose();
  });

  test('500 lines per second notify once per batch, idle history is retained',
      () async {
    final store = LogStore();
    var notifications = 0;
    final subscription = store.changes.listen((_) => notifications++);
    for (var batch = 0; batch < 5; batch++) {
      for (var i = 0; i < 100; i++) {
        store.append('INFO $batch:$i');
      }
      await Future<void>.delayed(const Duration(milliseconds: 200));
    }
    expect(store.length, 500);
    expect(notifications, inInclusiveRange(1, 10));
    await subscription.cancel();
    store.append('INFO while page closed');
    expect(store.snapshot().last.text, contains('page closed'));
    store.dispose();
  });

  test('same instance name on two profiles has isolated history', () {
    final stores = ScriptLogStores(maxStores: 2);
    stores.forScript('a', 'oas1').append('a only');
    stores.forScript('b', 'oas1').append('b only');
    expect(stores.forScript('a', 'oas1').snapshot().single.text, 'a only');
    expect(stores.forScript('b', 'oas1').snapshot().single.text, 'b only');
  });
}
