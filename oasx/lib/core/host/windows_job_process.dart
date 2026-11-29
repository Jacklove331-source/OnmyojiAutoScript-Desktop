import 'dart:ffi';
import 'dart:io';

typedef _CreateNative = Pointer<Void> Function(Pointer<Void>, Pointer<Void>);
typedef _Create = Pointer<Void> Function(Pointer<Void>, Pointer<Void>);
typedef _OpenNative = Pointer<Void> Function(Uint32, Int32, Uint32);
typedef _Open = Pointer<Void> Function(int, int, int);
typedef _AssignNative = Int32 Function(Pointer<Void>, Pointer<Void>);
typedef _Assign = int Function(Pointer<Void>, Pointer<Void>);
typedef _CloseNative = Int32 Function(Pointer<Void>);
typedef _Close = int Function(Pointer<Void>);
typedef _TerminateNative = Int32 Function(Pointer<Void>, Uint32);
typedef _Terminate = int Function(Pointer<Void>, int);

/// Owned process tree. Closing the UI must keep a detached backend running,
/// so KILL_ON_JOB_CLOSE is intentionally absent; termination is explicit only.
class WindowsJobProcess {
  final Pointer<Void> _handle;
  final _Close _close;
  final _Terminate _terminate;
  bool _closed = false;

  WindowsJobProcess._(this._handle, this._close, this._terminate);

  static WindowsJobProcess? attach(int pid) {
    if (!Platform.isWindows) return null;
    final kernel = DynamicLibrary.open('kernel32.dll');
    final create =
        kernel.lookupFunction<_CreateNative, _Create>('CreateJobObjectW');
    final open = kernel.lookupFunction<_OpenNative, _Open>('OpenProcess');
    final assign = kernel
        .lookupFunction<_AssignNative, _Assign>('AssignProcessToJobObject');
    final close = kernel.lookupFunction<_CloseNative, _Close>('CloseHandle');
    final terminate = kernel
        .lookupFunction<_TerminateNative, _Terminate>('TerminateJobObject');
    final job = create(nullptr, nullptr);
    if (job.address == 0) throw StateError('Cannot create backend Job Object');
    final process =
        open(0x0101, 0, pid); // SET_QUOTA | TERMINATE, exact child only
    if (process.address == 0) {
      close(job);
      throw StateError('Cannot open owned backend process $pid');
    }
    try {
      if (assign(job, process) == 0) {
        close(job);
        throw StateError('Cannot attach backend to Job Object');
      }
    } finally {
      close(process);
    }
    return WindowsJobProcess._(job, close, terminate);
  }

  void terminate() {
    if (!_closed && _terminate(_handle, 1) == 0) {
      throw StateError('Cannot terminate owned backend job');
    }
  }

  void close() {
    if (!_closed) {
      _close(_handle);
      _closed = true;
    }
  }
}
