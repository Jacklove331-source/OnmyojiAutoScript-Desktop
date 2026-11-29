import 'dart:async';
import 'dart:convert';

import 'package:dio/dio.dart';
export 'package:dio/dio.dart'
    show
        Options,
        CancelToken,
        Interceptor,
        RequestOptions,
        RequestInterceptorHandler,
        Response,
        ResponseInterceptorHandler;

import 'server_profile.dart';

abstract class BaseNetModel {
  dynamic fromJson(Map<String, dynamic> json);
}

class ApiFailure {
  final String profileId;
  final String message;
  final int? code;
  final bool cancelled;
  const ApiFailure(this.profileId, this.message,
      {this.code, this.cancelled = false});
}

class Result<T> {
  final T? data;
  final ApiFailure? failure;
  const Result.success(this.data) : failure = null;
  const Result.failure(ApiFailure value)
      : failure = value,
        data = null;
  bool get isSuccess => failure == null;

  R when<R>(
          {required R Function(T data) success,
          required R Function(String message, int code) failure}) =>
      isSuccess
          ? success(data as T)
          : failure(this.failure!.message, this.failure!.code ?? -1);
}

class ApiResult<T> {
  final T? data;
  final String? error;
  final int? code;
  bool get isSuccess => error == null;
  ApiResult.success(this.data)
      : error = null,
        code = null;
  ApiResult.failure(String message, [this.code])
      : error = message,
        data = null;
}

Options buildCacheOptions(Duration duration, {Options? options}) =>
    (options ?? Options()).copyWith(
        extra: {...?options?.extra, 'cacheTtlMs': duration.inMilliseconds});

class _CachedResponse {
  final Object? data;
  final DateTime expires;
  _CachedResponse(this.data, this.expires);
}

class OasHttpClient {
  final Dio dio;
  ServerProfile profile;
  final _failures = StreamController<ApiFailure>.broadcast();
  final _active = <CancelToken>{};
  final _cache = <String, _CachedResponse>{};
  int _generation = 0;
  Stream<ApiFailure> get failures => _failures.stream;

  OasHttpClient({Dio? dio, ServerProfile? profile})
      : dio = dio ??
            Dio(BaseOptions(
                connectTimeout: const Duration(seconds: 3),
                receiveTimeout: const Duration(seconds: 8))),
        profile = profile ??
            ServerProfile.manual(const String.fromEnvironment(
                'OASX_DEFAULT_ADDRESS',
                defaultValue: '127.0.0.1:22288'));

  void selectProfile(ServerProfile value) {
    if (profile.id == value.id && profile.baseUri == value.baseUri) return;
    _generation++;
    for (final token in _active.toList()) {
      token.cancel('服务地址已切换');
    }
    _active.clear();
    profile = value;
  }

  static Object? _copyJson(Object? value) =>
      value is Map || value is List ? jsonDecode(jsonEncode(value)) : value;

  Future<Result<T>> request<T>(
    String method,
    String path, {
    Map<String, dynamic>? queryParameters,
    Object? data,
    Options? options,
    BaseNetModel? decodeType,
    CancelToken? cancelToken,
  }) async {
    final selected = profile;
    final generation = _generation;
    final token = cancelToken ?? CancelToken();
    final ttl = options?.extra?['cacheTtlMs'] as int? ?? 0;
    final uri = selected.resolve(path);
    final key = '${selected.id}|$uri|${jsonEncode(queryParameters ?? {})}';
    Object? decode(Object? value) => decodeType == null
        ? value
        : decodeType.fromJson(Map<String, dynamic>.from(value as Map));
    try {
      final cached = _cache[key];
      if (method == 'GET' &&
          ttl > 0 &&
          cached != null &&
          DateTime.now().isBefore(cached.expires)) {
        return Result.success(decode(_copyJson(cached.data)) as T?);
      }
      _active.add(token);
      final response = await dio.request<Object?>(uri.toString(),
          queryParameters: queryParameters,
          data: data,
          options: (options ?? Options()).copyWith(method: method),
          cancelToken: token);
      if (generation != _generation) {
        return Result.failure(
            ApiFailure(selected.id, '服务地址已切换', cancelled: true));
      }
      final raw = response.data;
      if (method != 'GET') {
        _cache.removeWhere((key, _) => key.startsWith('${selected.id}|'));
      }
      if (method == 'GET' && ttl > 0) {
        _cache[key] = _CachedResponse(
            _copyJson(raw), DateTime.now().add(Duration(milliseconds: ttl)));
        while (_cache.length > 64) {
          _cache.remove(_cache.keys.first);
        }
      }
      return Result.success(decode(raw) as T?);
    } on DioException catch (error) {
      final failure = ApiFailure(selected.id,
          CancelToken.isCancel(error) ? '请求已取消' : '连接服务失败，请检查地址或网络',
          code: error.response?.statusCode,
          cancelled: CancelToken.isCancel(error));
      if (!failure.cancelled && generation == _generation) {
        _failures.add(failure);
      }
      return Result.failure(failure);
    } on Object {
      final failure = ApiFailure(selected.id, '服务返回的数据格式不正确');
      if (generation == _generation) _failures.add(failure);
      return Result.failure(failure);
    } finally {
      _active.remove(token);
    }
  }

  void close() {
    for (final token in _active) {
      token.cancel('连接已关闭');
    }
    _active.clear();
    dio.close(force: true);
    _failures.close();
    _cache.clear();
  }
}
