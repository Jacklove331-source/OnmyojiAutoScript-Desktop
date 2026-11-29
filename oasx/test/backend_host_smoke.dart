// Standalone integration: creates its own tiny backend and ephemeral loopback ports.
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:oasx/core/host/local_backend_host.dart';

const fixture = r'''
import argparse, json, os, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
p=argparse.ArgumentParser(); p.add_argument('--host'); p.add_argument('--port',type=int); a=p.parse_args()
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def reply(self,status,data):
        raw=json.dumps(data).encode(); self.send_response(status)
        self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(raw)))
        self.end_headers(); self.wfile.write(raw)
    def do_GET(self):
        self.reply(200,{'service':'OAS','runtime_version':2,'server_id':os.environ['OAS_HOST_ID'],'root':os.getcwd()})
    def do_POST(self):
        if self.headers.get('X-OAS-Host-Token') != os.environ['OAS_HOST_TOKEN']:
            self.reply(403,{}); return
        self.reply(200,{'accepted':True}); threading.Thread(target=server.shutdown,daemon=True).start()
server=HTTPServer((a.host,a.port),Handler); server.serve_forever(); server.server_close()
''';

void check(bool value, String message) {
  if (!value) throw StateError(message);
}

Future<int> freePort() async {
  final socket = await ServerSocket.bind(InternetAddress.loopbackIPv4, 0);
  final value = socket.port;
  await socket.close();
  return value;
}

Future<void> main(List<String> args) async {
  if (args.length != 1) {
    throw ArgumentError('Pass the standalone test Python executable');
  }
  final root = await Directory.systemTemp.createTemp('oas-host-owned-test-');
  final processes = <LocalBackendHost>[];
  try {
    await File('${root.path}/server.py').writeAsString(fixture);
    for (var index = 0; index < 20; index++) {
      final port = await freePort();
      final host = LocalBackendHost(
          root: root.path,
          port: port,
          pythonExecutable: args[0],
          manageProcessTree: true);
      processes.add(host);
      await Future.wait([host.start(), host.start(), host.start()]);
      check(host.state == BackendHostState.ready, 'Backend not ready');
      check(host.ownsBackend, 'Host did not retain process ownership');
      final attached = LocalBackendHost(
          root: root.path, port: port, pythonExecutable: args[0]);
      await attached.start();
      check(attached.state == BackendHostState.attached,
          'Existing backend not recognized');
      await attached.stop();
      check(host.ownsBackend, 'Attached UI stopped another launcher backend');
      await host.stop();
      check(!host.ownsBackend, 'Backend still owned after stop');
      check(!File('${root.path}/.oas_server.$port.pid.json').existsSync(),
          'PID file leaked');
    }
    stdout.writeln(
        'PASS 20 real backend start/health/attach/stop cycles; duplicate starts share one child');

    final unrelated = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final listener = unrelated.listen((request) async {
      request.response.statusCode = 404;
      await request.response.close();
    });
    try {
      final blocked = LocalBackendHost(
          root: root.path, port: unrelated.port, pythonExecutable: args[0]);
      var rejected = false;
      try {
        await blocked.start();
      } on StateError {
        rejected = true;
      }
      check(rejected && !blocked.ownsBackend,
          'Occupied port did not safely reject startup');
      final client = HttpClient();
      try {
        final request = await client
            .getUrl(Uri.http('127.0.0.1:${unrelated.port}', '/still-alive'));
        final response = await request.close();
        check(response.statusCode == 404, 'Unrelated server was disturbed');
        await response.drain<void>();
      } finally {
        client.close(force: true);
      }
    } finally {
      await unrelated.close(force: true);
      await listener.cancel();
    }
    stdout.writeln('PASS occupied port leaves unrelated listener alive');

    final port = await freePort();
    final stale = File('${root.path}/.oas_server.$port.pid.json');
    await stale.writeAsString(jsonEncode({'pid': pid, 'host_id': 'stale'}));
    await LocalBackendHost(
            root: root.path, port: port, pythonExecutable: args[0])
        .stop();
    check(
        stale.existsSync(), 'A host without a child adopted a stale PID file');
    stdout.writeln('PASS stale PID file cannot grant process ownership');
    stdout.writeln('BACKEND HOST SMOKE: PASSED');
  } finally {
    for (final host in processes) {
      await host.stop();
    }
    await root.delete(recursive: true);
  }
}
