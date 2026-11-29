"""Local task telemetry with per-task context and short SQLite transactions."""
from contextlib import closing, contextmanager
from contextvars import ContextVar
import json
from pathlib import Path
import sqlite3
import time
import uuid

from module.runtime.task_result import TaskResult, validate_metrics

_active_run = ContextVar('oas_runtime_task_run', default=None)


def record_metric(name, amount=1):
    run = _active_run.get()
    if run is not None:
        run.add_metric(name, amount)


@contextmanager
def bind_run(run):
    token = _active_run.set(run)
    try:
        yield run
    finally:
        _active_run.reset(token)


class TelemetryStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            connection.execute('PRAGMA journal_mode=WAL')
            connection.executescript('''
                CREATE TABLE IF NOT EXISTS task_runs (
                    run_id TEXT PRIMARY KEY, instance TEXT NOT NULL, task TEXT NOT NULL,
                    started REAL NOT NULL, finished REAL NOT NULL, duration REAL NOT NULL,
                    status TEXT NOT NULL, next_run TEXT, metrics TEXT NOT NULL, summary TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS task_runs_recent ON task_runs(instance, finished DESC);
            ''')

    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        return connection

    def begin(self, instance, task):
        if (not isinstance(instance, str) or not instance or len(instance) > 128 or
                not isinstance(task, str) or not task or len(task) > 128):
            raise ValueError('Invalid task identity')
        return TaskRun(self, instance, task)

    def _finish(self, run, result, duration, metrics):
        with closing(self._connect()) as connection, connection:
            connection.execute('''INSERT OR IGNORE INTO task_runs VALUES (?,?,?,?,?,?,?,?,?,?)''',
                (run.run_id, run.instance, run.task, run.started, time.time(), duration,
                 result.status.value, result.next_run.isoformat() if result.next_run else None,
                 json.dumps(metrics, ensure_ascii=False, allow_nan=False), result.summary))

    def recent(self, instance=None, limit=100):
        limit = max(1, min(200, int(limit)))
        with closing(self._connect()) as connection:
            query = 'SELECT * FROM task_runs'
            params = []
            if instance is not None:
                query += ' WHERE instance=?'
                params.append(instance)
            rows = connection.execute(query + ' ORDER BY finished DESC LIMIT ?', [*params, limit]).fetchall()
        return [{**dict(row), 'metrics': json.loads(row['metrics'])} for row in rows]

    def summary(self, since=0, instance=None):
        query = 'SELECT instance,task,status,COUNT(*) AS runs,AVG(duration) AS average_seconds FROM task_runs WHERE started>=?'
        params = [float(since)]
        if instance is not None:
            query += ' AND instance=?'
            params.append(instance)
        with closing(self._connect()) as connection:
            rows = connection.execute(query + ' GROUP BY instance,task,status ORDER BY instance,task,status', params).fetchall()
        return [dict(row) for row in rows]

    def prune(self, *, max_age_days: float = 30.0, max_rows: int = 10000) -> int:
        """Delete expired or excess historical rows so the SQLite DB stays bounded."""
        removed = 0
        with closing(self._connect()) as connection, connection:
            if max_age_days is not None and max_age_days > 0:
                cutoff = time.time() - float(max_age_days) * 86400.0
                cur = connection.execute('DELETE FROM task_runs WHERE finished < ?', (cutoff,))
                removed += max(0, cur.rowcount)
            if max_rows is not None and max_rows > 0:
                cur = connection.execute(
                    '''DELETE FROM task_runs WHERE run_id NOT IN (
                           SELECT run_id FROM task_runs ORDER BY finished DESC LIMIT ?
                       )''',
                    (int(max_rows),),
                )
                removed += max(0, cur.rowcount)
        return removed


class TaskRun:
    def __init__(self, store, instance, task):
        self.store, self.instance, self.task = store, instance, task
        self.run_id = uuid.uuid4().hex
        self.started = time.time()
        self._clock = time.monotonic()
        self.metrics = {}
        self.finished = False

    def add_metric(self, name, amount=1):
        if self.finished:
            return
        validate_metrics({name: amount})
        updated = {**self.metrics, name: self.metrics.get(name, 0) + amount}
        self.metrics = validate_metrics(updated)

    def safe_add_metric(self, name, amount=1) -> bool:
        try:
            self.add_metric(name, amount)
            return True
        except Exception:  # noqa: BLE001
            return False

    def finish(self, value=None):
        if self.finished:
            return
        result = TaskResult.from_return(value)
        metrics = dict(self.metrics)
        for name, amount in result.metrics.items():
            metrics[name] = metrics.get(name, 0) + amount
        metrics = validate_metrics(metrics)
        self.store._finish(self, result, max(0, time.monotonic() - self._clock), metrics)
        self.finished = True

    def safe_finish(self, value=None) -> bool:
        """Persist task run without ever masking a business exception."""
        try:
            self.finish(value)
            return True
        except Exception:  # noqa: BLE001
            self.finished = True
            return False
