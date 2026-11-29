"""Composable opt-in task execution middleware pipeline.

Enabled only when OAS_RUNTIME_MIDDLEWARE=1. Legacy task execution stays untouched
when disabled, and middleware hooks never mask primary business exceptions.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import time
from typing import Any, Callable

from module.logger import logger
from module.runtime.task_result import TaskResult, TaskStatus
from module.runtime.telemetry import bind_run, record_metric


@dataclass
class TaskContext:
    instance: str
    task: str
    device: Any = None
    config: Any = None
    started_monotonic: float = field(default_factory=time.monotonic)
    metadata: dict[str, Any] = field(default_factory=dict)
    frames_seen: int = 0
    aborted_reason: str | None = None


class TaskMiddleware:
    """Base hook interface for task lifecycle interception."""

    name: str = 'middleware'

    def before_task(self, ctx: TaskContext) -> None:
        return None

    def on_frame(self, ctx: TaskContext, frame: Any) -> bool:
        """Inspect a frame; return True if middleware handled/interrupted the frame."""
        return False

    def after_task(self, ctx: TaskContext, result: TaskResult, error: BaseException | None) -> None:
        return None


class PreFlightMiddleware(TaskMiddleware):
    """Validates basic device readiness before launching a task."""

    name = 'preflight'

    def __init__(self, check_app_running: bool = False):
        self.check_app_running = check_app_running

    def before_task(self, ctx: TaskContext) -> None:
        device = ctx.device
        if device is None:
            return
        if self.check_app_running and hasattr(device, 'app_is_running'):
            if not device.app_is_running():
                ctx.metadata['preflight_app_not_running'] = True
                logger.warning(f'[Middleware:PreFlight] {ctx.instance}/{ctx.task}: app not running')


class PopupInterceptorMiddleware(TaskMiddleware):
    """Delegates registered non-destructive popup checks on incoming frames.

    Each rule is a callable `(ctx, frame) -> bool` that returns True when a known
    safe dialog was dismissed. Rules are rate-limited to avoid runaway clicks.
    """

    name = 'popup_interceptor'

    def __init__(self, rules: list[Callable[[TaskContext, Any], bool]] | None = None,
                 min_interval_seconds: float = 1.0, max_hits_per_task: int = 12):
        self.rules = list(rules or [])
        self.min_interval_seconds = max(0.0, float(min_interval_seconds))
        self.max_hits_per_task = max(1, int(max_hits_per_task))
        self._last_hit_at = 0.0
        self._hits = 0

    def before_task(self, ctx: TaskContext) -> None:
        self._hits = 0
        self._last_hit_at = 0.0

    def on_frame(self, ctx: TaskContext, frame: Any) -> bool:
        if not self.rules or self._hits >= self.max_hits_per_task:
            return False
        now = time.monotonic()
        if self._last_hit_at and (now - self._last_hit_at) < self.min_interval_seconds:
            return False
        for rule in self.rules:
            try:
                if rule(ctx, frame):
                    self._hits += 1
                    self._last_hit_at = time.monotonic()
                    record_metric('popup_dismissed', 1)
                    ctx.metadata['popup_hits'] = self._hits
                    return True
            except Exception as exc:  # noqa: BLE001
                logger.warning(f'[Middleware:Popup] rule failed: {exc}')
        return False


class TelemetryMiddleware(TaskMiddleware):
    """Records structured TaskResult & per-task metrics without masking business errors."""

    name = 'telemetry'

    def __init__(self, store):
        self.store = store
        self._run = None

    def before_task(self, ctx: TaskContext) -> None:
        if self.store is None:
            return
        try:
            self._run = self.store.begin(ctx.instance, ctx.task)
            ctx.metadata['telemetry_run_id'] = self._run.run_id
        except Exception as exc:  # noqa: BLE001
            logger.warning(f'[Middleware:Telemetry] begin failed (ignored): {exc}')
            self._run = None

    def on_frame(self, ctx: TaskContext, frame: Any) -> bool:
        if self._run is not None:
            self._run.safe_add_metric('frames', 1)
        return False

    def after_task(self, ctx: TaskContext, result: TaskResult, error: BaseException | None) -> None:
        if self._run is None:
            return
        try:
            self._run.safe_finish(result)
        finally:
            self._run = None


class TaskPipeline:
    """Executes a task function wrapped with ordered middlewares."""

    def __init__(self, middlewares: list[TaskMiddleware] | None = None):
        self.middlewares = list(middlewares or [])

    def dispatch_frame(self, ctx: TaskContext, frame: Any) -> bool:
        ctx.frames_seen += 1
        handled = False
        for mw in self.middlewares:
            try:
                if mw.on_frame(ctx, frame):
                    handled = True
            except Exception as exc:  # noqa: BLE001
                logger.warning(f'[Middleware:{mw.name}] on_frame error (ignored): {exc}')
        return handled

    def execute(self, ctx: TaskContext, fn: Callable[[], Any],
                *, task_end_types: tuple[type[BaseException], ...] = (),
                cancelled_types: tuple[type[BaseException], ...] = ()) -> tuple[TaskResult, BaseException | None]:
        """Run `fn` inside middleware hooks.

        Always returns `(TaskResult, original_exception_or_None)`. Any middleware failure
        is logged and never masks `original_exception`.
        """
        telemetry_mw = next((m for m in self.middlewares if isinstance(m, TelemetryMiddleware)), None)
        for mw in self.middlewares:
            try:
                mw.before_task(ctx)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f'[Middleware:{mw.name}] before_task error (ignored): {exc}')

        caught: BaseException | None = None
        result = TaskResult(status=TaskStatus.SUCCESS)

        def _invoke():
            nonlocal caught, result
            try:
                raw = fn()
                result = TaskResult.from_return(raw)
            except BaseException as exc:
                if task_end_types and isinstance(exc, task_end_types):
                    result = TaskResult(status=TaskStatus.SUCCESS, summary='TaskEnd')
                    caught = exc
                elif cancelled_types and isinstance(exc, cancelled_types):
                    result = TaskResult(status=TaskStatus.CANCELLED, summary=str(exc) or 'Cancelled')
                    caught = exc
                else:
                    result = TaskResult(
                        status=TaskStatus.FAILED,
                        summary=f'{type(exc).__name__}: {exc}'[:512],
                    )
                    caught = exc

        if telemetry_mw is not None and telemetry_mw._run is not None:
            with bind_run(telemetry_mw._run):
                _invoke()
        else:
            _invoke()

        for mw in reversed(self.middlewares):
            try:
                mw.after_task(ctx, result, caught)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f'[Middleware:{mw.name}] after_task error (ignored): {exc}')

        return result, caught
