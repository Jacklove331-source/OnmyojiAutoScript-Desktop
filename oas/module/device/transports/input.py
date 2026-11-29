"""Switch channels only after a failure known to occur before an action is sent."""
from module.runtime.cancel_token import checkpoint
import time


class InputUnavailable(Exception):
    """A transport's preflight failed; no touch events have been sent."""


class InputTransport:
    def __init__(self, channels, notify=None):
        self.channels = channels
        self.disabled = set()
        self.active = None
        self.last_action_ts = None
        self.action_count = 0
        self.notify = notify or (lambda message: None)

    def execute(self, preferred, operation, *args, **kwargs):
        candidates = [preferred] + [name for name in ('nemu_ipc', 'maatouch', 'ADB') if name != preferred]
        for name in candidates:
            checkpoint()
            channel = self.channels.get(name)
            if channel is None or name in self.disabled or not callable(channel.get(operation)):
                continue
            try:
                preflight = channel.get('preflight')
                if preflight:
                    preflight()
            except InputUnavailable as exc:
                self.disabled.add(name)
                self.notify(f'Input {name} unavailable before dispatch: {exc}')
                continue
            # An exception here has an ambiguous delivery outcome. Never replay it.
            try:
                result = channel[operation](*args, **kwargs)
            except OSError:
                # Delivery is uncertain. Switch only for subsequent actions.
                self.disabled.add(name)
                self.notify(f'Input {name} disconnected; current action was not replayed')
                raise
            if self.active != name:
                self.notify(f'Input transport: {name}')
            self.active = name
            self.last_action_ts = time.time()
            self.action_count += 1
            checkpoint()
            return result
        raise InputUnavailable(f'No input channel supports {operation}')

    def retry_primary(self, name):
        """Called explicitly at a safe idle boundary, never during an action."""
        self.disabled.discard(name)
