from copy import deepcopy
import json
import multiprocessing as mp
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from module.config.migrations.v2 import ConfigV2Store, ConfigStateError
from module.config.store import JsonConfigStore


def _writer(path, number):
    store = ConfigV2Store(path)
    before = store.read()
    for value in range(25):
        current = deepcopy(before)
        current['script'][f'writer{number}'] = value
        current[f'task{number}']['scheduler']['next_run'] = f'run-{value}'
        store.merge_changes(before, current)
        before = current


class ConfigV3Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name, 'account.json')
        self.original = {'running_task': 'task0', 'script': {'device': 'fixture'},
            'unknown_future_option': {'keep': True},
            'task0': {'scheduler': {'enable': True, 'next_run': 'original-0'}},
            'task1': {'scheduler': {'enable': False, 'next_run': 'original-1'}}}
        self.path.write_text(json.dumps(self.original, ensure_ascii=False), encoding='utf-8')
        self.bytes = self.path.read_bytes()
        self.store = ConfigV2Store(self.path)

    def test_migration_is_explicit_backs_up_exact_bytes_and_preserves_unknowns(self):
        self.assertEqual(self.store.read(), self.original)
        self.assertFalse(self.path.parent.joinpath('backups').exists())
        backup = self.store.migrate()
        self.assertEqual(backup.read_bytes(), self.bytes)
        physical = json.loads(self.path.read_text(encoding='utf-8'))
        self.assertNotIn('next_run', physical['task0']['scheduler'])
        self.assertNotIn('running_task', physical)
        self.assertEqual(self.store.read()['task0'], self.original['task0'])
        self.assertEqual(self.store.read()['unknown_future_option'], {'keep': True})
        self.assertIsNone(self.store.migrate())

    def test_dynamic_update_does_not_rewrite_static_configuration(self):
        self.store.migrate()
        static = self.path.read_bytes()
        before = self.store.read()
        current = deepcopy(before)
        current['task0']['scheduler']['next_run'] = 'later'
        self.store.merge_changes(before, current)
        self.assertEqual(self.path.read_bytes(), static)
        self.assertEqual(ConfigV2Store(self.path).read()['task0']['scheduler']['next_run'], 'later')

    def test_committed_config_can_be_renamed_without_losing_its_runtime_state(self):
        self.store.migrate()
        renamed = self.path.with_name('renamed.json')
        self.path.rename(renamed)
        self.assertEqual(ConfigV2Store(renamed).read()['task0'], self.original['task0'])
        self.assertEqual(list(self.path.parent.glob('*.json')), [renamed])

    def test_stale_ui_and_scheduler_snapshots_merge_without_losing_either(self):
        self.store.migrate()
        baseline = self.store.read()
        ui, scheduler = deepcopy(baseline), deepcopy(baseline)
        ui['task0']['scheduler']['enable'] = False
        scheduler['task0']['scheduler']['next_run'] = 'next'
        self.store.merge_changes(baseline, scheduler)
        self.store.merge_changes(baseline, ui)
        self.assertEqual(self.store.read()['task0']['scheduler'], {'enable': False, 'next_run': 'next'})

    def test_ordinary_migration_failure_restores_legacy_and_keeps_backup(self):
        original_write = JsonConfigStore._write
        def fail_static(store, value):
            if store.path == self.path and value.get('schema_version') == 2:
                raise OSError('injected replace failure')
            return original_write(store, value)
        with patch.object(JsonConfigStore, '_write', fail_static):
            with self.assertRaises(OSError): self.store.migrate()
        self.assertEqual(self.path.read_bytes(), self.bytes)
        self.assertEqual(self.store.read(), self.original)
        self.assertFalse(self.store.journal.path.exists())
        self.assertEqual(next(self.path.parent.joinpath('backups').glob('*')).read_bytes(), self.bytes)

    def _interrupt_migration(self):
        original_write = JsonConfigStore._write
        def crash(store, value):
            if store.path == self.path and value.get('schema_version') == 2:
                raise KeyboardInterrupt('simulated process death before static replace')
            return original_write(store, value)
        with patch.object(JsonConfigStore, '_write', crash):
            with self.assertRaises(KeyboardInterrupt): self.store.migrate()

    def test_process_death_is_recovered_under_the_shared_config_lock(self):
        self._interrupt_migration()
        self.assertTrue(self.store.journal.path.exists())
        recovered = ConfigV2Store(self.path).read()
        self.assertEqual(recovered['schema_version'], 2)
        self.assertEqual(recovered['task0'], self.original['task0'])
        self.assertFalse(self.store.journal.path.exists())

    def test_recovery_never_overwrites_an_external_edit(self):
        self._interrupt_migration()
        external = deepcopy(self.original)
        external['script']['changed_by_other_tool'] = True
        self.path.write_text(json.dumps(external), encoding='utf-8')
        with self.assertRaises(ConfigStateError): self.store.read()
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8')), external)

    def test_missing_runtime_state_does_not_silently_reset_schedule(self):
        self.store.migrate()
        next(self.path.parent.joinpath('runtime_state').glob('*.json')).unlink()
        with self.assertRaises(ConfigStateError): self.store.read()

    def test_downgrade_exports_the_latest_runtime_values_for_legacy_reader(self):
        self.store.migrate()
        self.store.transaction(lambda value: {**value, 'running_task': 'task1'})
        self.store.downgrade()
        legacy = JsonConfigStore(self.path).read()
        self.assertNotIn('schema_version', legacy)
        self.assertNotIn('_runtime_state_id', legacy)
        self.assertEqual(legacy['running_task'], 'task1')
        self.assertEqual(legacy['task0'], self.original['task0'])

    def test_future_schema_is_rejected_without_downgrade_or_backup(self):
        future = {**self.original, 'schema_version': 99}
        self.path.write_text(json.dumps(future), encoding='utf-8')
        with self.assertRaises(ConfigStateError): self.store.migrate()
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8')), future)

    def test_two_processes_preserve_static_and_runtime_edits(self):
        self.store.migrate()
        context = mp.get_context('spawn')
        workers = [context.Process(target=_writer, args=(str(self.path), i)) for i in range(2)]
        try:
            for worker in workers: worker.start()
            for worker in workers:
                worker.join(30)
                self.assertEqual(worker.exitcode, 0)
        finally:
            for worker in workers:
                if worker.is_alive(): worker.terminate(); worker.join(5)
                worker.close()
        final = self.store.read()
        for i in range(2):
            self.assertEqual(final['script'][f'writer{i}'], 24)
            self.assertEqual(final[f'task{i}']['scheduler']['next_run'], 'run-24')


if __name__ == '__main__':
    unittest.main()
