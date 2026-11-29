from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest

from module.runtime.task_result import TaskResult, TaskStatus
from module.runtime.telemetry import TelemetryStore, bind_run, record_metric


class TelemetryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = TelemetryStore(Path(self.temp.name, 'telemetry.db'))

    def test_context_metrics_are_isolated_and_finish_is_idempotent(self):
        first, second = self.store.begin('a', 'Soul'), self.store.begin('b', 'Chess')
        with bind_run(first):
            record_metric('screenshots', 2)
            with bind_run(second): record_metric('clicks')
            record_metric('screenshots')
        record_metric('ignored_without_a_task')
        first.finish(TaskResult(metrics={'ocr': 2}))
        first.finish(TaskResult(status=TaskStatus.FAILED))
        second.finish({'status': 'cancelled', 'summary': 'user stop'})
        self.assertEqual(self.store.recent('a')[0]['metrics'], {'screenshots': 3, 'ocr': 2})
        self.assertEqual(self.store.recent('b')[0]['metrics'], {'clicks': 1})
        self.assertEqual(len(self.store.recent()), 2)

    def test_result_validation_rejects_nonfinite_and_malformed_metrics(self):
        for metrics in ({'x': float('nan')}, {'x': -1}, {'x': True}, {'x': '1'}):
            with self.assertRaises(ValueError): TaskResult(metrics=metrics)
        with self.assertRaises(ValueError): TaskResult(status='unknown')

    def test_legacy_returns_and_structured_statuses_keep_distinct_meaning(self):
        self.assertEqual(TaskResult.from_return(None).status, TaskStatus.SUCCESS)
        self.assertEqual(TaskResult.from_return(True).status, TaskStatus.SUCCESS)
        self.assertEqual(TaskResult.from_return({'status': 'deferred'}).status, TaskStatus.DEFERRED)

    def test_concurrent_writes_and_summary_survive_reopening(self):
        def write(number):
            run = self.store.begin(f'account{number % 2}', 'fixture')
            run.add_metric('screenshots')
            run.finish()
        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(write, range(40)))
        reopened = TelemetryStore(self.store.path)
        self.assertEqual(len(reopened.recent()), 40)
        self.assertEqual(sum(row['runs'] for row in reopened.summary()), 40)
        self.assertEqual(sum(row['runs'] for row in reopened.summary(instance='account0')), 20)


if __name__ == '__main__':
    unittest.main()
