import 'dart:async';
import 'dart:io';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/services.dart';
import 'package:get/get.dart';
import 'package:oasx/config/translation/i18n_content.dart';
import 'package:oasx/core/logging/log_store.dart';

mixin LogMixin on GetxController {
  LogStore? _ownedStore;
  LogStore get logStore => _ownedStore ??= LogStore();
  StreamSubscription<void>? _logSubscription;
  final logs = <String>[].obs;
  final autoScroll = true.obs;
  final collapseLog = false.obs;
  final logLevel = 'ALL'.obs;
  String _search = '';
  double _savedScrollOffset = 0;
  int _viewCount = 0;
  void Function({bool isJump, bool force, int scrollOffset})? scrollLogs;
  @override
  void onInit() {
    _refresh();
    super.onInit();
  }

  void attachLogView() {
    if (_viewCount++ == 0) {
      _logSubscription = logStore.changes.listen((_) => _refresh());
      _refresh();
    }
  }

  void detachLogView() {
    if (_viewCount > 0 && --_viewCount == 0) {
      _logSubscription?.cancel();
      _logSubscription = null;
    }
  }

  void _refresh() {
    logs.assignAll(logStore
        .snapshot(level: logLevel.value, search: _search)
        .map((e) => e.text));
    if (autoScroll.value) scrollLogs?.call();
  }

  void filterLogs({String? level, String? search}) {
    if (level != null) logLevel.value = level;
    if (search != null) _search = search;
    _refresh();
  }

  @override
  void onClose() {
    _logSubscription?.cancel();
    _ownedStore?.dispose();
    scrollLogs = null;
    super.onClose();
  }

  void addLog(String log) => logStore.append(log);
  void clearLog() {
    logStore.clear();
    _refresh();
  }

  void copyLogs() {
    Clipboard.setData(ClipboardData(text: logs.join('\n')));
    Get.snackbar(I18n.tip.tr, I18n.copy_success.tr,
        duration: const Duration(seconds: 1));
  }

  Future<void> exportLogs() async {
    final data = logStore.exportJson();
    final path = await FilePicker.platform.saveFile(
        dialogTitle: '导出日志',
        fileName: 'oas-diagnostics.json',
        type: FileType.custom,
        allowedExtensions: ['json']);
    if (path != null) await File(path).writeAsString(data, flush: true);
  }

  void toggleAutoScroll() {
    autoScroll.value = !autoScroll.value;
    if (autoScroll.value) scrollLogs?.call(force: true, scrollOffset: -1);
  }

  void toggleCollapse() => collapseLog.value = !collapseLog.value;
  double get savedScrollOffsetVal => _savedScrollOffset;
  void saveScrollOffset(double offset) => _savedScrollOffset = offset;
}
