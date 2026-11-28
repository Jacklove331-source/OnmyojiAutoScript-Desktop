import 'dart:async';
import 'dart:collection';

import 'package:dio/dio.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:oasx/component/monitor_file.dart';
import 'package:oasx/component/oas_panel.dart';
import 'package:oasx/config/theme.dart';

DateTime? parseMonitorDate(String? value) {
  if (value == null) return null;
  const months = [
    'Jan',
    'Feb',
    'Mar',
    'Apr',
    'May',
    'Jun',
    'Jul',
    'Aug',
    'Sep',
    'Oct',
    'Nov',
    'Dec'
  ];
  final parts = value.trim().split(RegExp(r'\s+'));
  if (parts.length != 6) return null;
  final month = months.indexOf(parts[2]) + 1;
  final clock = parts[4].split(':');
  if (month == 0 || clock.length != 3) return null;
  try {
    return DateTime.utc(int.parse(parts[3]), month, int.parse(parts[1]),
        int.parse(clock[0]), int.parse(clock[1]), int.parse(clock[2]));
  } on FormatException {
    return null;
  }
}

class LiveMonitor extends StatefulWidget {
  const LiveMonitor(
      {super.key,
      required this.server,
      required this.config,
      this.taskRunning,
      this.client});
  final String server;
  final String config;
  final bool? taskRunning;
  final Dio? client;

  @override
  State<LiveMonitor> createState() => _LiveMonitorState();
}

class _LiveMonitorState extends State<LiveMonitor> {
  late final Dio _client;
  Timer? _poll;
  Timer? _clock;
  CancelToken? _cancel;
  Uint8List? _bytes;
  DateTime? _captured;
  DateTime? _received;
  Duration _serverAge = Duration.zero;
  String? _signature;
  String? _error;
  final Queue<DateTime> _frames = Queue();
  int _generation = 0;
  int _targetFps = 5;
  int _failures = 0;
  bool _playing = true;
  bool _loading = false;
  bool _missing = false;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    _client = widget.client ??
        Dio(BaseOptions(
            connectTimeout: const Duration(seconds: 3),
            receiveTimeout: const Duration(seconds: 4)));
    _clock = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted) setState(_trimFrames);
    });
    _request();
  }

  @override
  void didUpdateWidget(LiveMonitor oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.server == widget.server &&
        oldWidget.config == widget.config) {
      return;
    }
    _generation++;
    _cancel?.cancel();
    _poll?.cancel();
    _bytes = null;
    _captured = null;
    _received = null;
    _signature = null;
    _error = null;
    _missing = false;
    _loading = false;
    _frames.clear();
    if (_playing) _request();
  }

  void _trimFrames() {
    final cutoff = DateTime.now().subtract(const Duration(seconds: 3));
    while (_frames.isNotEmpty && _frames.first.isBefore(cutoff)) {
      _frames.removeFirst();
    }
  }

  Duration? get _age {
    if (_captured == null || _received == null) return null;
    return _serverAge + DateTime.now().difference(_received!);
  }

  String get _status {
    if (!_playing) return '预览已暂停';
    if (_error != null) return '连接中断';
    if (_missing) return _bytes == null ? '等待首帧' : '等待新帧';
    if (_bytes == null) return '正在连接';
    if (widget.taskRunning == false) return '最后画面';
    if (_age == null) return '帧时间未知';
    if (_age! > const Duration(seconds: 3)) return '画面停更';
    return '画面更新中';
  }

  Future<void> _request() async {
    if (!mounted || !_playing || _loading) return;
    final generation = _generation;
    final cancel = CancelToken();
    _cancel = cancel;
    _loading = true;
    try {
      final server = widget.server.replaceAll(RegExp(r'/+$'), '');
      final response = await _client.get<List<int>>(
          '$server/${Uri.encodeComponent(widget.config)}/frame',
          options: Options(
              responseType: ResponseType.bytes,
              validateStatus: (status) => status == 200 || status == 404,
              headers: {'Cache-Control': 'no-cache'}),
          cancelToken: cancel);
      if (!mounted || generation != _generation) return;
      if (response.statusCode == 404) {
        setState(() {
          _missing = true;
          _error = null;
          _failures = 0;
        });
      } else {
        final data = response.data;
        if (data == null ||
            data.length < 4 ||
            data[0] != 0xff ||
            data[1] != 0xd8 ||
            data[data.length - 2] != 0xff ||
            data[data.length - 1] != 0xd9) {
          throw const FormatException('服务端返回的画面不是有效 JPEG');
        }
        final captured =
            parseMonitorDate(response.headers.value('last-modified'));
        final serverNow = parseMonitorDate(response.headers.value('date'));
        final signature = response.headers.value('etag') ??
            response.headers.value('last-modified');
        setState(() {
          _missing = false;
          _error = null;
          _failures = 0;
          if (_bytes == null || signature == null || signature != _signature) {
            _bytes = Uint8List.fromList(data);
            _signature = signature;
            _captured = captured;
            _received = DateTime.now();
            final age = captured == null
                ? Duration.zero
                : (serverNow ?? DateTime.now().toUtc()).difference(captured);
            _serverAge = age.isNegative ? Duration.zero : age;
            _frames.add(DateTime.now());
            _trimFrames();
          }
        });
      }
    } on DioException catch (error) {
      if (!mounted ||
          generation != _generation ||
          CancelToken.isCancel(error)) {
        return;
      }
      setState(() {
        _error = error.type == DioExceptionType.connectionTimeout ||
                error.type == DioExceptionType.receiveTimeout
            ? '画面服务连接超时，正在重连'
            : '画面服务不可达，正在重连';
        _failures++;
      });
    } catch (_) {
      if (!mounted || generation != _generation) return;
      setState(() {
        _error = '暂时无法读取画面，正在重试';
        _failures++;
      });
    } finally {
      if (mounted && generation == _generation) {
        _loading = false;
        if (_playing) {
          final delay = _failures == 0
              ? Duration(milliseconds: 1000 ~/ _targetFps)
              : Duration(seconds: _failures.clamp(1, 5));
          _poll = Timer(delay, _request);
        }
      }
    }
  }

  void _togglePreview() {
    _poll?.cancel();
    // Freeze the displayed frame even if a response arrives after pausing.
    _generation++;
    _cancel?.cancel('Preview playback changed');
    _cancel = null;
    _loading = false;
    setState(() => _playing = !_playing);
    if (_playing) _request();
  }

  Future<void> _save() async {
    final bytes = _bytes;
    if (bytes == null || _saving) return;
    setState(() => _saving = true);
    try {
      final stamp =
          DateTime.now().toIso8601String().replaceAll(RegExp(r'[:.]'), '-');
      final file = await FilePicker.platform.saveFile(
          dialogTitle: '保存当前监控截图',
          fileName: '${widget.config}_$stamp.jpg',
          type: FileType.custom,
          allowedExtensions: ['jpg'],
          bytes: bytes);
      if (file == null) return;
      if (!kIsWeb) await writeMonitorFile(file, bytes);
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text('截图已保存到 $file')));
      }
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(const SnackBar(content: Text('截图保存失败，请检查目标文件夹')));
      }
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  void _expand() {
    final bytes = _bytes;
    if (bytes == null) return;
    showDialog<void>(
        context: context,
        builder: (context) => Dialog(
              insetPadding: const EdgeInsets.all(24),
              child: Column(mainAxisSize: MainAxisSize.min, children: [
                Padding(
                    padding: const EdgeInsets.fromLTRB(16, 8, 8, 8),
                    child: Row(children: [
                      Expanded(child: Text('${widget.config} · 当前帧原图')),
                      const Text('滚轮或双指缩放'),
                      IconButton(
                          tooltip: '关闭大图',
                          onPressed: () => Navigator.pop(context),
                          icon: const Icon(Icons.close)),
                    ])),
                Flexible(
                    child: InteractiveViewer(
                        minScale: .5,
                        maxScale: 4,
                        child: Image.memory(bytes,
                            fit: BoxFit.contain,
                            filterQuality: FilterQuality.high))),
              ]),
            ));
  }

  @override
  Widget build(BuildContext context) {
    final tone = OasTone.of(context);
    final age = _age;
    final stateColor = _error != null
        ? tone.vermilion
        : _status == '画面更新中'
            ? tone.jade
            : tone.gold;
    final ageText = age == null
        ? '帧时间未知'
        : '最近一帧 ${age.inSeconds < 60 ? '${age.inSeconds} 秒' : '${age.inMinutes} 分钟'}前';
    return OasPanel(
      title: '实时画面',
      icon: Icons.desktop_windows_outlined,
      padding: const EdgeInsets.fromLTRB(10, 10, 10, 8),
      trailing: Text(widget.config,
          style: TextStyle(color: tone.gold, fontWeight: FontWeight.w600)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        AspectRatio(
            aspectRatio: 16 / 9,
            child: ColoredBox(
              color: const Color(0xff12191e),
              child: Stack(fit: StackFit.expand, children: [
                if (_bytes != null)
                  Image.memory(_bytes!,
                      fit: BoxFit.contain,
                      gaplessPlayback: true,
                      filterQuality: FilterQuality.high)
                else
                  Center(
                      child: Column(mainAxisSize: MainAxisSize.min, children: [
                    Icon(Icons.live_tv_outlined, size: 38, color: tone.goldHi),
                    const SizedBox(height: 12),
                    Text(_error ?? '任务开始截图后，画面会显示在这里',
                        style: TextStyle(color: tone.goldHi)),
                  ])),
                if (_bytes != null &&
                    (_error != null ||
                        widget.taskRunning == false ||
                        (age != null && age > const Duration(seconds: 3))))
                  Positioned(
                      left: 10,
                      bottom: 10,
                      child: DecoratedBox(
                          decoration: BoxDecoration(
                              color: const Color(0xe612191e),
                              borderRadius: BorderRadius.circular(4)),
                          child: Padding(
                              padding: const EdgeInsets.symmetric(
                                  horizontal: 9, vertical: 5),
                              child: Text('$_status · $ageText',
                                  style: TextStyle(
                                      color: tone.goldHi, fontSize: 12))))),
              ]),
            )),
        const SizedBox(height: 6),
        Wrap(
            spacing: 3,
            runSpacing: 4,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              TextButton.icon(
                  onPressed: _bytes == null ? null : _expand,
                  icon: const Icon(Icons.open_in_full, size: 16),
                  label: const Text('放大')),
              TextButton.icon(
                  onPressed: _bytes == null || _saving ? null : _save,
                  icon: const Icon(Icons.photo_camera_outlined, size: 16),
                  label: const Text('截图')),
              TextButton.icon(
                  onPressed: _togglePreview,
                  icon: Icon(
                      _playing
                          ? Icons.pause_circle_outline
                          : Icons.play_circle_outline,
                      size: 16),
                  label: Text(_playing ? '暂停预览' : '继续预览')),
              DropdownButton<int>(
                  value: _targetFps,
                  underline: const SizedBox.shrink(),
                  isDense: true,
                  items: [1, 2, 5, 10]
                      .map((fps) => DropdownMenuItem(
                          value: fps,
                          child: Text('目标 $fps fps',
                              style: const TextStyle(fontSize: 12))))
                      .toList(),
                  onChanged: (fps) {
                    if (fps != null) setState(() => _targetFps = fps);
                  }),
            ]),
        const Divider(height: 12),
        Wrap(
            spacing: 14,
            runSpacing: 5,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Row(mainAxisSize: MainAxisSize.min, children: [
                Icon(Icons.circle, size: 7, color: stateColor),
                const SizedBox(width: 5),
                Text(_status,
                    style: TextStyle(color: stateColor, fontSize: 12)),
              ]),
              Text(ageText,
                  style: TextStyle(color: tone.inkSoft, fontSize: 12)),
              Text('更新 ${(_frames.length / 3).toStringAsFixed(1)} fps',
                  style: TextStyle(color: tone.inkSoft, fontSize: 12)),
              Text('原比例显示', style: TextStyle(color: tone.inkDim, fontSize: 12)),
            ]),
      ]),
    );
  }

  @override
  void dispose() {
    _generation++;
    _poll?.cancel();
    _clock?.cancel();
    _cancel?.cancel();
    if (widget.client == null) _client.close(force: true);
    super.dispose();
  }
}
