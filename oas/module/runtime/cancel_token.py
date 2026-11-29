"""Cooperative cancellation that also works with Windows multiprocessing spawn."""
import threading
from contextvars import ContextVar


class TaskCancelled(BaseException):
    """Control flow, deliberately outside legacy ``except Exception`` handlers."""


class CancelToken:
    def __init__(self, event=None):
        self.event = event if event is not None else threading.Event()

    @property
    def cancelled(self):
        return self.event.is_set()

    def cancel(self):
        self.event.set()

    def checkpoint(self):
        if self.cancelled:
            raise TaskCancelled()

    def sleep(self, seconds):
        self.checkpoint()
        if self.event.wait(max(0.0, float(seconds))):
            raise TaskCancelled()


_current = ContextVar('oas_cancel_token', default=None)


def bind_cancel_token(token):
    """Bind inside the worker's executing thread, never in a parent thread."""
    return _current.set(token)


def checkpoint():
    token = _current.get()
    if token is not None:
        token.checkpoint()


def cancellable_sleep(seconds):
    token = _current.get()
    if token is None:
        import time
        time.sleep(max(0.0, float(seconds)))
    else:
        token.sleep(seconds)
