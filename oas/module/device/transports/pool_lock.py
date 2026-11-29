"""Windows session-wide mutex for MuMu's DLL connection handshake only."""
import ctypes
import os
import time
from contextlib import contextmanager

from module.runtime.cancel_token import checkpoint


@contextmanager
def emulator_handshake_lock(timeout=15.0):
    if os.name != 'nt':
        # Non-Windows test/CLI fallback with the same bounded wait semantics.
        from filelock import FileLock
        import tempfile
        with FileLock(os.path.join(tempfile.gettempdir(), 'oas-nemu-handshake.lock'), timeout=timeout):
            yield
        return
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.ReleaseMutex.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateMutexW(None, False, 'Local\\OAS.Runtime2.NemuHandshake')
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    acquired = False
    try:
        deadline = time.monotonic() + timeout
        while True:
            checkpoint()
            wait = kernel.WaitForSingleObject(handle, 100)
            if wait in (0, 0x80):  # WAIT_OBJECT_0 / WAIT_ABANDONED; ownership acquired.
                acquired = True
                break
            if wait != 0x102:
                raise ctypes.WinError(ctypes.get_last_error())
            if time.monotonic() >= deadline:
                raise TimeoutError('MuMu IPC handshake mutex timed out')
        yield
    finally:
        if acquired:
            kernel.ReleaseMutex(handle)
        kernel.CloseHandle(handle)
