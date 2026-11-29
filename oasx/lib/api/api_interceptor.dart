import 'package:dio/dio.dart';

class ApiInterceptor extends Interceptor {
  final void Function(String message)? log;
  ApiInterceptor({this.log});
  @override
  void onRequest(RequestOptions options, RequestInterceptorHandler handler) {
    options.extra['oas_started_at'] = DateTime.now().millisecondsSinceEpoch;
    log?.call('${options.method} ${options.uri.path}');
    handler.next(options);
  }

  @override
  void onResponse(Response response, ResponseInterceptorHandler handler) {
    final started = response.requestOptions.extra['oas_started_at'] as int?;
    final elapsed =
        started == null ? 0 : DateTime.now().millisecondsSinceEpoch - started;
    log?.call(
        '${response.statusCode} ${response.requestOptions.uri.path} ${elapsed}ms');
    handler.next(response);
  }
}
