import 'dart:async';
import 'package:get/get.dart';
import 'package:oasx/api/api_client.dart';
import 'package:oasx/core/network/http_client.dart';

/// UI owns notifications. Network clients remain usable without Get or widgets.
class NetworkNoticeService extends GetxService {
  StreamSubscription<ApiFailure>? _subscription;
  DateTime? _lastNotice;
  @override
  void onInit() {
    _subscription = ApiClient().failures.listen((failure) {
      final now = DateTime.now();
      if (failure.cancelled ||
          (_lastNotice != null &&
              now.difference(_lastNotice!) < const Duration(seconds: 5))) {
        return;
      }
      _lastNotice = now;
      Get.snackbar('连接提示', failure.message,
          duration: const Duration(seconds: 2));
    });
    super.onInit();
  }

  @override
  void onClose() {
    _subscription?.cancel();
    super.onClose();
  }
}
