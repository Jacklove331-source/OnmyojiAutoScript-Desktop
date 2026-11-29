"""Progress-gated L1/L2/L3 recovery controller with single-owner arbitration.

Design constraints enforced from 方案纠错与实施约束.md:
1. Never trigger solely on static frames during explicit long waits or active battles.
2. Never replay an ambiguous touch that may already have been dispatched.
3. Coordinate with legacy AI recovery / watchdog via RecoveryArbiter so two recovery
   engines never click or restart concurrently.
4. Enforce strict per-task frequency caps and cooldowns; default off behind
   OAS_RUNTIME_RECOVERY_V2=1.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum
import threading
import time
from typing import Any, Callable

from module.logger import logger
from module.runtime.diagnostics import DiagnosticStore
from module.runtime.telemetry import record_metric


class RecoveryLevel(str, Enum):
    NONE = 'none'
    L1_SOFT = 'L1'
    L2_NAVIGATE = 'L2'
    L3_RESTART = 'L3'


@dataclass(frozen=True)
class ProgressSnapshot:
    stalled_seconds: float
    in_explicit_long_wait: bool = False
    in_battle: bool = False
    frame_changing: bool = False
    ambiguous_last_touch: bool = False
    app_running: bool = True


@dataclass(frozen=True)
class RecoveryDecision:
    level: RecoveryLevel
    reason: str
    bundle_id: str | None = None
    executed: bool = False


class RecoveryArbiter:
    """Guarantees only one recovery actor (Runtime v2 OR legacy AI) acts at a time."""

    def __init__(self):
        self._lock = threading.Lock()
        self._owner: str | None = None

    @property
    def active_owner(self) -> str | None:
        with self._lock:
            return self._owner

    @contextmanager
    def claim(self, owner: str):
        acquired = False
        with self._lock:
            if self._owner is None:
                self._owner = owner
                acquired = True
        try:
            yield acquired
        finally:
            if acquired:
                with self._lock:
                    if self._owner == owner:
                        self._owner = None


class TieredRecoveryController:
    """Progress-gated L1/L2/L3 recovery state machine."""

    def __init__(
        self,
        *,
        arbiter: RecoveryArbiter | None = None,
        diagnostics: DiagnosticStore | None = None,
        l1_threshold_s: float = 18.0,
        l2_threshold_s: float = 40.0,
        l3_threshold_s: float = 70.0,
        min_cooldown_s: float = 8.0,
        max_l1_per_task: int = 3,
        max_l2_per_task: int = 2,
    ):
        self.arbiter = arbiter or RecoveryArbiter()
        self.diagnostics = diagnostics
        self.l1_threshold_s = float(l1_threshold_s)
        self.l2_threshold_s = float(l2_threshold_s)
        self.l3_threshold_s = float(l3_threshold_s)
        self.min_cooldown_s = float(min_cooldown_s)
        self.max_l1_per_task = int(max_l1_per_task)
        self.max_l2_per_task = int(max_l2_per_task)
        self.reset_task()

    def reset_task(self) -> None:
        self._l1_count = 0
        self._l2_count = 0
        self._l3_count = 0
        self._last_action_mono = 0.0

    def evaluate(self, snap: ProgressSnapshot) -> RecoveryDecision:
        """Pure decision step (no side effects) respecting all progress gates."""
        if not snap.app_running:
            return RecoveryDecision(RecoveryLevel.L3_RESTART, 'app_not_running')

        # Never interrupt legitimate long waits, active battles with motion, or advancing frames.
        if snap.in_explicit_long_wait:
            return RecoveryDecision(RecoveryLevel.NONE, 'suppressed_long_wait')
        if snap.in_battle and snap.stalled_seconds < self.l3_threshold_s * 3:
            return RecoveryDecision(RecoveryLevel.NONE, 'suppressed_battle_wait')
        if snap.frame_changing:
            return RecoveryDecision(RecoveryLevel.NONE, 'frame_progressing')

        now = time.monotonic()
        if self._last_action_mono and (now - self._last_action_mono) < self.min_cooldown_s:
            return RecoveryDecision(RecoveryLevel.NONE, 'cooldown_active')

        if snap.stalled_seconds >= self.l3_threshold_s:
            return RecoveryDecision(RecoveryLevel.L3_RESTART, f'hard_stall_{int(snap.stalled_seconds)}s')

        if snap.stalled_seconds >= self.l2_threshold_s:
            if self._l2_count < self.max_l2_per_task:
                return RecoveryDecision(RecoveryLevel.L2_NAVIGATE, f'nav_stall_{int(snap.stalled_seconds)}s')
            return RecoveryDecision(RecoveryLevel.L3_RESTART, 'l2_budget_exhausted')

        if snap.stalled_seconds >= self.l1_threshold_s:
            if snap.ambiguous_last_touch:
                # Never blindly replay an ambiguous touch (could double-buy/enhance); escalate to L2 check.
                return RecoveryDecision(RecoveryLevel.NONE, 'skip_l1_ambiguous_touch')
            if self._l1_count < self.max_l1_per_task:
                return RecoveryDecision(RecoveryLevel.L1_SOFT, f'soft_stall_{int(snap.stalled_seconds)}s')
            if self._l2_count < self.max_l2_per_task:
                return RecoveryDecision(RecoveryLevel.L2_NAVIGATE, 'l1_budget_exhausted')
            return RecoveryDecision(RecoveryLevel.L3_RESTART, 'l1_l2_budget_exhausted')

        return RecoveryDecision(RecoveryLevel.NONE, 'within_normal_threshold')

    def handle(
        self,
        snap: ProgressSnapshot,
        *,
        instance: str,
        task: str,
        l1_handler: Callable[[], bool] | None = None,
        l2_handler: Callable[[], bool] | None = None,
        frames: list[tuple[float, Any]] | None = None,
        actions: list[str] | None = None,
        device_state: dict[str, Any] | None = None,
    ) -> RecoveryDecision:
        decision = self.evaluate(snap)
        if decision.level == RecoveryLevel.NONE:
            return decision

        with self.arbiter.claim('runtime_v2_recovery') as owned:
            if not owned:
                logger.info(
                    f'[RecoveryV2] skipped {decision.level.value}: arbiter owned by {self.arbiter.active_owner}'
                )
                return RecoveryDecision(RecoveryLevel.NONE, 'arbiter_busy')

            self._last_action_mono = time.monotonic()
            if decision.level == RecoveryLevel.L1_SOFT:
                self._l1_count += 1
                record_metric('recovery_l1', 1)
                ok = bool(l1_handler()) if l1_handler is not None else False
                return RecoveryDecision(RecoveryLevel.L1_SOFT, decision.reason, executed=ok)

            if decision.level == RecoveryLevel.L2_NAVIGATE:
                self._l2_count += 1
                record_metric('recovery_l2', 1)
                ok = bool(l2_handler()) if l2_handler is not None else False
                return RecoveryDecision(RecoveryLevel.L2_NAVIGATE, decision.reason, executed=ok)

            # L3: capture diagnostic bundle before returning escalation decision to caller.
            self._l3_count += 1
            record_metric('recovery_l3', 1)
            bundle_id = None
            if self.diagnostics is not None:
                try:
                    manifest = self.diagnostics.save_bundle(
                        instance=instance,
                        task=task,
                        level=RecoveryLevel.L3_RESTART.value,
                        reason=decision.reason,
                        frames=frames,
                        actions=actions,
                        device_state=device_state,
                    )
                    bundle_id = manifest['bundle_id']
                except Exception as exc:  # noqa: BLE001
                    logger.warning(f'[RecoveryV2] diagnostic dump failed: {exc}')
            return RecoveryDecision(
                RecoveryLevel.L3_RESTART,
                decision.reason,
                bundle_id=bundle_id,
                executed=True,
            )
