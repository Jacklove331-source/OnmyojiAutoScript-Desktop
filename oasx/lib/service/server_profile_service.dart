import 'package:get/get.dart';
import 'package:oasx/api/api_client.dart';
import 'package:oasx/core/network/server_profile.dart';
import 'package:oasx/core/store/app_storage.dart';
import 'package:oasx/views/login/login_view.dart';
import 'package:oasx/service/script_service.dart';
import 'package:oasx/service/websocket_service.dart';
import 'package:oasx/views/args/args_view.dart';
import 'package:oasx/views/nav/view_nav.dart';

class ServerProfileService extends GetxService {
  final profiles = <ServerProfile>[].obs;
  final selectedId = ''.obs;

  Future<void> restore() async {
    final values = AppStorage.instance.read<List>('runtime2_profiles') ?? [];
    for (final value in values) {
      try {
        profiles.add(
            ServerProfile.fromJson(Map<String, dynamic>.from(value as Map)));
      } on Object {/* Ignore a damaged saved entry; keep usable connections. */}
    }
    final savedAddress = AppStorage.instance.read<String>('address');
    ServerProfile current = ApiClient().profile;
    if (savedAddress != null && savedAddress.isNotEmpty) {
      try {
        current = ServerProfile.manual(savedAddress);
      } on ArgumentError {/* Use the default. */}
    }
    final savedId =
        AppStorage.instance.read<String>('runtime2_selected_profile');
    final saved =
        profiles.where((profile) => profile.id == savedId).firstOrNull;
    if (saved != null) current = saved;
    if (!profiles.any((profile) => profile.id == current.id)) {
      profiles.add(current);
    }
    selectedId.value = current.id;
    ApiClient().setProfile(current);
  }

  Future<void> add(String label, String address) async {
    final base = ServerProfile.manual(address);
    final profile = ServerProfile(
        id: base.id,
        label: label.trim().isEmpty ? base.baseUri.host : label.trim(),
        address: base.address);
    final index = profiles.indexWhere((value) => value.id == profile.id);
    if (index < 0) {
      profiles.add(profile);
    } else {
      profiles[index] = profile;
    }
    await AppStorage.instance
        .write('runtime2_profiles', profiles.map((p) => p.toJson()).toList());
  }

  Future<void> rememberConnection(String address) async {
    final candidate = ServerProfile.manual(address);
    var profile =
        profiles.where((value) => value.id == candidate.id).firstOrNull;
    if (profile == null) {
      profiles.add(candidate);
      profile = candidate;
    }
    selectedId.value = profile.id;
    ApiClient().setProfile(profile);
    await AppStorage.instance.write('runtime2_selected_profile', profile.id);
    await AppStorage.instance
        .write('runtime2_profiles', profiles.map((p) => p.toJson()).toList());
  }

  Future<void> select(String id) async {
    final profile = profiles.firstWhere((value) => value.id == id);
    if (profile.id == selectedId.value) return;
    if (Get.isRegistered<ScriptService>()) {
      await Get.find<ScriptService>().disconnectForProfileChange();
    } else if (Get.isRegistered<WebSocketService>()) {
      await Get.find<WebSocketService>().closeAll();
    }
    ApiClient().setProfile(profile);
    selectedId.value = id;
    await AppStorage.instance.write('runtime2_selected_profile', id);
    await AppStorage.instance.write('address', profile.address);
    LoginController.logined = false;
    Get.offAllNamed('/login');
    if (Get.isRegistered<ScriptService>()) {
      await Get.delete<ScriptService>(force: true);
    }
    if (Get.isRegistered<NavCtrl>()) await Get.delete<NavCtrl>(force: true);
    if (Get.isRegistered<ArgsController>()) {
      await Get.delete<ArgsController>(force: true);
    }
  }
}
