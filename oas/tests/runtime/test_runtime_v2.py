"""Offline runtime regression. No game, ADB, installed config or live port access."""
import asyncio
import json
import multiprocessing as mp
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from module.config.store import JsonConfigStore
from module.device.transports.input import InputTransport, InputUnavailable
from module.device.transports.pool_lock import emulator_handshake_lock
from module.runtime.cancel_token import CancelToken, TaskCancelled, bind_cancel_token
from module.runtime.supervisor import stop_worker


def edit_config(path, key, count):
    store = JsonConfigStore(path)
    for value in range(count):
        def update(data):
            data.setdefault('task', {})[key] = value
            return data
        store.transaction(update)


def cancellable_worker(event, ready, cleaned):
    token = CancelToken(event)
    ready.set()
    try:
        token.sleep(60)
    except TaskCancelled:
        pass
    finally:
        Path(cleaned).write_text('clean', encoding='utf-8')


def mutex_worker(path, queue):
    with emulator_handshake_lock():
        start = time.monotonic()
        time.sleep(0.08)
        queue.put((start, time.monotonic()))


class ConfigTransactions(unittest.TestCase):
    def test_500_writes_from_four_processes_preserve_all_fields(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'config.json')
            JsonConfigStore(path).replace({'sentinel': {'keep': True}})
            workers = [mp.Process(target=edit_config, args=(path, key, 125))
                       for key in ('enabled', 'next_run', 'priority', 'threshold')]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(30)
                self.assertEqual(worker.exitcode, 0)
                worker.close()
            data = JsonConfigStore(path).read()
            self.assertEqual(data['sentinel'], {'keep': True})
            self.assertEqual(data['task'], dict.fromkeys(('enabled', 'next_run', 'priority', 'threshold'), 124))

    def test_stale_models_merge_only_edited_leaves(self):
        with tempfile.TemporaryDirectory() as folder:
            store = JsonConfigStore(Path(folder, 'config.json'))
            baseline = {'task': {'enabled': True, 'next_run': 'old'}, 'unknown': 'keep'}
            store.replace(baseline)
            ui = {'task': {'enabled': False, 'next_run': 'old'}, 'unknown': 'keep'}
            worker = {'task': {'enabled': True, 'next_run': 'new'}, 'unknown': 'keep'}
            store.merge_changes(baseline, ui)
            store.merge_changes(baseline, worker)
            # A second save from that same stale worker must not undo the UI edit.
            store.merge_changes(worker, {**worker, 'counter': 1})
            self.assertEqual(store.read(), {'task': {'enabled': False, 'next_run': 'new'},
                                            'unknown': 'keep', 'counter': 1})

    def test_failed_replace_keeps_valid_previous_file_and_cleans_temporary(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'config.json')
            store = JsonConfigStore(path)
            store.replace({'good': True})
            with patch('module.config.store.os.replace', side_effect=PermissionError('injected')):
                with self.assertRaises(PermissionError):
                    store.replace({'good': False})
            self.assertEqual(store.read(), {'good': True})
            self.assertEqual(list(Path(folder).glob('*.tmp')), [])

    def test_invalid_json_is_never_silently_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'config.json')
            path.write_text('{broken', encoding='utf-8')
            with self.assertRaises(json.JSONDecodeError):
                JsonConfigStore(path).replace({'new': True})
            self.assertEqual(path.read_text(), '{broken')


class Lifecycle(unittest.TestCase):
    def test_cancel_bypasses_legacy_exception_handlers(self):
        token = CancelToken()
        token.cancel()
        handled = False
        with self.assertRaises(TaskCancelled):
            try:
                token.checkpoint()
            except Exception:
                handled = True
        self.assertFalse(handled)

    def test_cancel_interrupts_long_wait_promptly(self):
        token = CancelToken()
        timer = threading.Timer(0.03, token.cancel)
        timer.start()
        start = time.monotonic()
        with self.assertRaises(TaskCancelled):
            token.sleep(30)
        timer.join()
        self.assertLess(time.monotonic() - start, 0.5)

    def test_twenty_real_spawn_stop_cycles_run_finally(self):
        with tempfile.TemporaryDirectory() as folder:
            for index in range(20):
                event, ready = mp.Event(), mp.Event()
                cleaned = Path(folder, f'cleaned-{index}')
                process = mp.Process(target=cancellable_worker, args=(event, ready, cleaned))
                process.start()
                self.assertTrue(ready.wait(10))
                result = asyncio.run(stop_worker(process, CancelToken(event)))
                self.assertTrue(result.graceful)
                self.assertTrue(result.exited)
                self.assertEqual(process.exitcode, 0)
                self.assertEqual(cleaned.read_text(), 'clean')
                process.close()

    def test_forced_stop_is_scoped_to_original_process_handle(self):
        process = mp.Process(target=time.sleep, args=(30,))
        unrelated = mp.Process(target=time.sleep, args=(30,))
        process.start()
        unrelated.start()
        try:
            result = asyncio.run(stop_worker(process, CancelToken(), grace_seconds=0.02))
            self.assertTrue(result.forced)
            self.assertTrue(result.exited)
            self.assertTrue(unrelated.is_alive())
        finally:
            if process.is_alive():
                process.terminate()
            unrelated.terminate()
            process.join(5)
            unrelated.join(5)
            process.close()
            unrelated.close()

    def test_nemu_handshakes_serialize_across_real_processes(self):
        queue = mp.Queue()
        workers = [mp.Process(target=mutex_worker, args=('', queue)) for _ in range(4)]
        for worker in workers:
            worker.start()
        intervals = sorted(queue.get(timeout=15) for _ in workers)
        for worker in workers:
            worker.join(10)
            self.assertEqual(worker.exitcode, 0)
            worker.close()
        queue.close()
        queue.join_thread()
        for before, after in zip(intervals, intervals[1:]):
            self.assertLessEqual(before[1], after[0])


class InputFallback(unittest.TestCase):
    def test_pre_dispatch_failure_falls_through_to_adb(self):
        actions = []
        def missing():
            raise InputUnavailable('missing binary')
        transport = InputTransport({'minitouch': {'preflight': missing,
                                                  'click': lambda *a: actions.append('wrong')},
                                    'ADB': {'click': lambda *a: actions.append(a)}})
        transport.execute('minitouch', 'click', 10, 20)
        self.assertEqual(actions, [(10, 20)])
        self.assertEqual(transport.active, 'ADB')

    def test_ambiguous_disconnection_never_replays_touch(self):
        actions = []
        def sent_then_disconnected(*args):
            actions.append('sent')
            raise ConnectionResetError('delivery unknown')
        transport = InputTransport({'minitouch': {'click': sent_then_disconnected},
                                    'ADB': {'click': lambda *a: actions.append('duplicate')}})
        with self.assertRaises(ConnectionResetError):
            transport.execute('minitouch', 'click', 10, 20)
        self.assertEqual(actions, ['sent'])


if __name__ == '__main__':
    unittest.main()
