"""Structured task results, independent of task-specific exception handling."""
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
import math


class TaskStatus(str, Enum):
    SUCCESS = 'success'
    FAILED = 'failed'
    DEFERRED = 'deferred'
    CANCELLED = 'cancelled'


def validate_metrics(metrics):
    if not isinstance(metrics, dict) or len(metrics) > 64:
        raise ValueError('Task metrics must contain at most 64 numeric fields')
    result = {}
    for name, value in metrics.items():
        if (not isinstance(name, str) or not name or len(name) > 80 or
                type(value) not in (int, float) or not math.isfinite(value) or value < 0):
            raise ValueError('Invalid task metric')
        result[name] = value
    return result


@dataclass(frozen=True)
class TaskResult:
    status: TaskStatus = TaskStatus.SUCCESS
    next_run: datetime | None = None
    metrics: dict = field(default_factory=dict)
    summary: str = ''

    def __post_init__(self):
        object.__setattr__(self, 'status', TaskStatus(self.status))
        object.__setattr__(self, 'metrics', validate_metrics(self.metrics))
        if self.next_run is not None and not isinstance(self.next_run, datetime):
            raise ValueError('next_run must be a datetime')
        if not isinstance(self.summary, str):
            raise ValueError('summary must be text')
        object.__setattr__(self, 'summary', self.summary[:8192])

    @classmethod
    def from_return(cls, value):
        if value is None:
            return cls()
        if isinstance(value, cls):
            return value
        if isinstance(value, dict) and 'status' in value:
            return cls(**{key: value[key] for key in ('status', 'next_run', 'metrics', 'summary') if key in value})
        # Legacy tasks may return a private sentinel; preserve their success semantics.
        return cls()
