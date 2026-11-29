import 'dart:async';
import 'package:oasx/core/network/http_client.dart';
import 'package:oasx/core/network/server_profile.dart';
import 'package:oasx/config/constants.dart';
import './github_version_model.dart';
import './home_model.dart';
import './update_info_model.dart';
export 'package:oasx/core/network/http_client.dart' show ApiResult;

class ApiClient {
  // 单例
  static final ApiClient _instance = ApiClient._internal();
  factory ApiClient() => _instance;
  ApiClient._internal() : _http = OasHttpClient();
  final OasHttpClient _http;
  String get address => _http.profile.address;
  ServerProfile get profile => _http.profile;
  Stream<ApiFailure> get failures => _http.failures;
  void setAddress(String value) => setProfile(ServerProfile.manual(value));
  void setProfile(ServerProfile value) => _http.selectProfile(value);

  Future<Result<T>> get<T>(String path,
          {Map<String, dynamic>? queryParameters,
          Options? options,
          BaseNetModel? decodeType,
          CancelToken? cancelToken}) =>
      _http.request<T>('GET', path,
          queryParameters: queryParameters,
          options: options,
          decodeType: decodeType,
          cancelToken: cancelToken);
  Future<Result<T>> post<T>(String path,
          {Map<String, dynamic>? queryParameters,
          Object? data,
          Options? options,
          CancelToken? cancelToken}) =>
      _http.request<T>('POST', path,
          queryParameters: queryParameters,
          data: data,
          options: options,
          cancelToken: cancelToken);
  Future<Result<T>> put<T>(String path,
          {Map<String, dynamic>? queryParameters,
          Object? data,
          Options? options,
          CancelToken? cancelToken}) =>
      _http.request<T>('PUT', path,
          queryParameters: queryParameters,
          data: data,
          options: options,
          cancelToken: cancelToken);
  Future<Result<T>> delete<T>(String path,
          {Map<String, dynamic>? queryParameters,
          Options? options,
          CancelToken? cancelToken}) =>
      _http.request<T>('DELETE', path,
          queryParameters: queryParameters,
          options: options,
          cancelToken: cancelToken);

  Future<ApiResult<T>> request<T>(Future<Result<T>> Function() apiFn) async {
    try {
      final result = await apiFn();
      return result.when(
          success: (data) => ApiResult.success(data),
          failure: (message, code) => ApiResult.failure(message, code));
    } on Object {
      return ApiResult.failure('请求未能完成');
    }
  }

  Future<bool> testAddress() async {
    final res = await request(() => get('/test'));
    return res.isSuccess && res.data == 'success';
  }

  Future<Map<String, dynamic>?> getSystemHealth() async {
    final res = await request(() => get('/api/v2/system/health'));
    return res.isSuccess && res.data is Map
        ? Map<String, dynamic>.from(res.data as Map)
        : null;
  }

  Future<List<Map<String, dynamic>>> getTelemetrySummary(
      {String? instance, double since = 0}) async {
    final res = await request(() => get(
          '/api/v2/telemetry/summary',
          queryParameters: {
            if (instance != null) 'instance': instance,
            'since': since,
          },
        ));
    if (!res.isSuccess || res.data is! Map) return const [];
    final items = (res.data as Map)['items'] as List? ?? const [];
    return items
        .whereType<Map>()
        .map((e) => Map<String, dynamic>.from(e))
        .toList();
  }

  Future<List<Map<String, dynamic>>> getDiagnosticsRecent(
      {String? instance, int limit = 30}) async {
    final res = await request(() => get(
          '/api/v2/diagnostics/recent',
          queryParameters: {
            if (instance != null) 'instance': instance,
            'limit': limit,
          },
        ));
    if (!res.isSuccess || res.data is! Map) return const [];
    final items = (res.data as Map)['items'] as List? ?? const [];
    return items
        .whereType<Map>()
        .map((e) => Map<String, dynamic>.from(e))
        .toList();
  }

  Future<Map<String, dynamic>?> getConfigV2Status(String name) async {
    final res = await request(
        () => get('/api/v2/config/${Uri.encodeComponent(name)}/status'));
    return res.isSuccess && res.data is Map
        ? Map<String, dynamic>.from(res.data as Map)
        : null;
  }

  Future<bool> killServer() async {
    final res = await request(() => get('/home/kill_server'));
    return res.isSuccess && res.data == 'success';
  }

// ----------------------------------   杂接口  --------------------------------------------
  Future<bool> notifyTest(String setting, String title, String content) async {
    final result = await request(() => post('/home/notify_test',
            queryParameters: {
              'setting': setting,
              'title': title,
              'content': content
            }));
    return result.isSuccess && result.data == true;
  }

  Future<GithubVersionModel> getGithubVersion() async {
    final res = await request(() => get(
          updateUrlGithub,
          options: buildCacheOptions(const Duration(days: 7)),
          decodeType: GithubVersionModel(),
        ));
    return res.isSuccess ? res.data : GithubVersionModel();
  }

  Future<ReadmeGithubModel> getGithubReadme() async {
    final res = await request(() => get(
          readmeUrlGithub,
          options: buildCacheOptions(const Duration(days: 7),
              options: Options(extra: {"cache": true})),
          decodeType: ReadmeGithubModel(),
        ));
    return res.isSuccess ? res.data : ReadmeGithubModel();
  }

  Future<UpdateInfoModel> getUpdateInfo() async {
    final res = await request(() => get(
          '/home/update_info',
          decodeType: UpdateInfoModel(),
        ));
    return res.isSuccess ? res.data : UpdateInfoModel();
  }

  Future<String?> getExecuteUpdate() async {
    final result = await request(() => get('/home/execute_update'));
    return result.isSuccess ? result.data?.toString() : null;
  }

  Future<bool> putChineseTranslate(Map<String, String> translations) async {
    final res = await request(() => put(
          '/home/chinese_translate',
          data: translations,
        ));
    return res.isSuccess && res.data == true;
  }

  Future<Map<String, Map<String, String>>> getAdditionalTranslate() async {
    final res = await request(() => get('/home/additional_translate'));
    Map<String, Map<String, String>> result = {};
    if (res.isSuccess) {
      result["zh-CN"] = res.data["zh-CN"].cast<String, String>();
      result["en-US"] = res.data["en-US"].cast<String, String>();
    }
    return result;
  }

// ----------------------------------   菜单项管理   ----------------------------------
  Future<Map<String, List<String>>> getScriptMenu() async {
    final res = await request(() => get('/script_menu'));
    return ((res.data ?? {}) as Map).map((k, v) =>
        MapEntry(k.toString(), (v as List).map((e) => e.toString()).toList()));
  }

  Future<Map<String, List<String>>> getHomeMenu() async {
    final res = await request(() => get('/home/home_menu'));
    return ((res.data ?? {}) as Map).map((k, v) =>
        MapEntry(k.toString(), (v as List).map((e) => e.toString()).toList()));
  }

// ----------------------------------   配置文件管理   ----------------------------------
  Future<List<String>> getConfigList() async {
    final res = await request(() => get('/config_list'));
    return ['Home', ...(res.data?.cast<String>() ?? [])];
  }

  Future<List<String>> getScriptList() async {
    final res = await request(() => get('/config_list'));
    return [...(res.data?.cast<String>() ?? [])];
  }

  Future<String> getNewConfigName() async {
    final res = await request(() => get('/config_new_name'));
    return res.isSuccess ? res.data : '';
  }

  Future<List<String>> configCopy(String newName, String template) async {
    final res = await request(() => post(
          '/config_copy',
          queryParameters: {'file': newName, 'template': template},
        ));
    return ['Home', ...(res.data?.cast<String>() ?? [])];
  }

  Future<List<String>> getConfigAll() async {
    final res = await request(() => get('/config_all'));
    return res.data?.cast<String>() ?? ['template'];
  }

  Future<bool> deleteConfig(String name) async {
    final res = await request(() => delete(
          '/config',
          queryParameters: {'name': name},
        ));
    return res.isSuccess && res.data;
  }

  Future<bool> renameConfig(String oldName, String newName) async {
    final res = await request(() => put(
          '/config',
          queryParameters: {'old_name': oldName, 'new_name': newName},
        ));
    return res.isSuccess && res.data;
  }

// ---------------------------------   脚本实例管理   ----------------------------------

  Future<Map<String, dynamic>> getScriptTask(
      String scriptName, String taskName) async {
    final res = await request(() => get('/$scriptName/$taskName/args'));
    return res.data ?? {};
  }

  Future<bool> putScriptArg(
    String scriptName,
    String taskName,
    String groupName,
    String argumentName,
    String type,
    dynamic value,
  ) async {
    final res = await request(() => put(
          '/$scriptName/$taskName/$groupName/$argumentName/value',
          queryParameters: {'types': type, 'value': value},
        ));
    return res.isSuccess && res.data == true;
  }

// ---------------------------------   Snackbar --------------------------------
}
