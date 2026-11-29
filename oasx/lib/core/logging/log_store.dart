import 'dart:async';
import 'dart:convert';

class LogEntry {
  final String text;
  final String level;
  final String? task;
  final String? timestamp;
  const LogEntry(this.text, this.level, {this.task, this.timestamp});
  factory LogEntry.parse(String raw) {
    final text = raw.length > 16384 ? '${raw.substring(0, 16384)}…' : raw;
    try {
      final value = jsonDecode(text);
      if (value is Map && value['message'] is String) {
        return LogEntry(value['message'] as String,
            '${value['level'] ?? 'INFO'}'.toUpperCase(),
            task: value['task']?.toString(),
            timestamp: value['timestamp']?.toString());
      }
    } on FormatException {/* Plain text remains a valid log entry. */}
    final level = RegExp(r'\b(TRACE|DEBUG|INFO|WARNING|ERROR|CRITICAL)\b')
            .firstMatch(text)
            ?.group(1) ??
        'INFO';
    return LogEntry(text, level);
  }
  Map<String, Object?> toJson() => {
        'message': text,
        'level': level,
        if (task != null) 'task': task,
        if (timestamp != null) 'timestamp': timestamp,
      };
}

/// Fixed-size ring; incoming logs never shift a list or notify per line.
class LogStore {
  final int capacity;
  final Duration batchInterval;
  late final List<LogEntry?> _ring = List.filled(capacity, null);
  late final StreamController<void> _changes = StreamController<void>.broadcast(
      sync: true, onListen: _schedule, onCancel: _cancelTimer);
  Timer? _timer;
  int _next = 0;
  int _length = 0;
  bool _dirty = false;
  bool _disposed = false;
  int get length => _length;
  bool get hasListeners => _changes.hasListener;
  Stream<void> get changes => _changes.stream;
  LogStore(
      {this.capacity = 2000,
      this.batchInterval = const Duration(milliseconds: 100)}) {
    if (capacity <= 0) throw ArgumentError.value(capacity, 'capacity');
  }
  void append(String text) {
    if (_disposed) return;
    _ring[_next] = LogEntry.parse(text);
    _next = (_next + 1) % capacity;
    if (_length < capacity) _length++;
    _dirty = true;
    _schedule();
  }

  void _schedule() {
    if (_disposed || !_dirty || !_changes.hasListener || _timer != null) return;
    _timer = Timer(batchInterval, () {
      _timer = null;
      if (!_dirty || _disposed || !_changes.hasListener) return;
      _dirty = false;
      _changes.add(null);
    });
  }

  void _cancelTimer() {
    _timer?.cancel();
    _timer = null;
  }

  List<LogEntry> snapshot({String level = 'ALL', String search = ''}) {
    final result = <LogEntry>[];
    final needle = search.toLowerCase();
    for (var i = 0; i < _length; i++) {
      final entry = _ring[(_next - _length + i + capacity) % capacity]!;
      if ((level == 'ALL' || entry.level == level) &&
          (needle.isEmpty ||
              entry.text.toLowerCase().contains(needle) ||
              (entry.task?.toLowerCase().contains(needle) ?? false))) {
        result.add(entry);
      }
    }
    return result;
  }

  void clear() {
    _ring.fillRange(0, capacity, null);
    _next = _length = 0;
    _dirty = true;
    _schedule();
  }

  String exportJson() => jsonEncode(snapshot().map((e) => e.toJson()).toList());
  void dispose() {
    if (_disposed) return;
    _disposed = true;
    _cancelTimer();
    _changes.close();
  }
}

/// History is isolated by backend and instance; retain up to 64 recent stores.
class ScriptLogStores {
  static final instance = ScriptLogStores();
  final int maxStores;
  final _stores = <String, LogStore>{};
  ScriptLogStores({this.maxStores = 64});
  LogStore forScript(String profileId, String name) {
    final key = jsonEncode([profileId, name]);
    final existing = _stores.remove(key);
    if (existing != null) {
      _stores[key] = existing;
      return existing;
    }
    if (_stores.length >= maxStores) {
      final idle = _stores.entries.where((e) => !e.value.hasListeners);
      final oldest = idle.isEmpty ? _stores.keys.first : idle.first.key;
      _stores.remove(oldest)!.dispose();
    }
    return _stores[key] = LogStore();
  }
}
