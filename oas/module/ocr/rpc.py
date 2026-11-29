"""Compatibility imports for the Runtime 2 OCR facade.

Legacy native-GUI RPC lives in legacy_rpc and is loaded only on demand.
"""
from module.ocr.shared_rpc import ModelProxy, ensure_ocr_server_started, shutdown_ocr_server

__all__ = ['ModelProxy', 'ensure_ocr_server_started', 'shutdown_ocr_server']

def __getattr__(name):
    if name in {'OcrServer', 'run_ocr_server'}:
        from module.ocr.shared_rpc import legacy_module
        return getattr(legacy_module(), name)
    raise AttributeError(name)