import 'package:get_storage/get_storage.dart';
export 'package:get_storage/get_storage.dart' show GetStorage;

/// Test builds get a distinct settings file; production keeps its established name.
class AppStorage {
  static const container =
      String.fromEnvironment('OASX_STORAGE_NAME', defaultValue: 'GetStorage');
  static GetStorage get instance => GetStorage(container);
  static String get cacheSuffix =>
      container == 'GetStorage' ? '' : '/$container';
  static Future<bool> initialize() => GetStorage.init(container);
}
