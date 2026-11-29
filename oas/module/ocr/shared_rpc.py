"""Runtime 2 OCR facade; legacy RPC is imported only when explicitly needed."""
import atexit
import importlib
import multiprocessing
import os
from pathlib import Path
import threading

from module.runtime.features import enabled
from module.vision.inference_pool import SharedInferencePool, SharedModelProxy, InferenceError

_pool = None
_legacy = None
_lock = threading.RLock()


def legacy_module():
    global _legacy
    if _legacy is None:
        _legacy = importlib.import_module('module.ocr.legacy_rpc')
    return _legacy


def ensure_ocr_server_started():
    global _pool
    if enabled('SHARED_OCR'):
        with _lock:
            inherited = os.environ.get('OAS_OCR_POOL_REGISTRY')
            if _pool is None and inherited and Path(inherited).is_file():
                return True  # Client of a pool owned by this worker's parent.
            if _pool is None:
                if multiprocessing.current_process().daemon:
                    raise InferenceError('Start the backend inference pool before starting workers')
                registry = Path.cwd() / 'config' / 'runtime' / f'inference_{os.getpid()}.json'
                _pool = SharedInferencePool(registry)
            _pool.start()
            return True
    from module.server.setting import State
    if not State.deploy_config.StartOcrServer:
        return False
    return legacy_module().ensure_ocr_server_started()


def shutdown_ocr_server(timeout=5):
    global _pool
    stopped = False
    with _lock:
        if _pool is not None:
            _pool.stop(timeout=timeout)
            _pool = None
            stopped = True
        if _legacy is not None:
            stopped = _legacy.shutdown_ocr_server(timeout=timeout) or stopped
    return stopped


class ModelProxy:
    def __new__(cls, address):
        if enabled('SHARED_OCR'):
            ensure_ocr_server_started()
            return SharedModelProxy(os.environ['OAS_OCR_POOL_REGISTRY'])
        return legacy_module().ModelProxy(address)


atexit.register(shutdown_ocr_server)
