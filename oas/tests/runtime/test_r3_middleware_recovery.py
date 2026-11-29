"""R3 backend tests: unified ConfigV2 lifecycle, Telemetry retention, Middleware & RecoveryV2."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import time
import unittest

import numpy as np

from module.config.migrations.v2 import (
    ConfigStateError,
    ConfigV2Store,
    copy_config,
    delete_config,
    rename_config,
)
from module.runtime.diagnostics import DiagnosticStore, FrameRingBuffer
from module.runtime.middleware import (
    PopupInterceptorMiddleware,
    PreFlightMiddleware,
    TaskContext,
    TaskPipeline,
    TelemetryMiddleware,
)
from module.runtime.recovery import (
    ProgressSnapshot,
    RecoveryArbiter,
    RecoveryLevel,
    TieredRecoveryController,
)
from module.runtime.task_result import TaskResult, TaskStatus
from module.runtime.telemetry import TelemetryStore, record_metric


def _sample_config():
    return {
        'config_name': 'oas_test',
        'running_task': 'Orochi',
        'script': {'device': {'serial': '127.0.0.1:16384'}},
        'orochi': {
            'scheduler': {
                'enable': True,
                'next_run': '2026-11-29 01:00:00',
                'failure_count': 0,
            },
            'orochi_config': {'limit_count': 30},
        },
    }


class R3ConfigLifecycleTests(unittest.TestCase):
    def test_copy_v2_allocates_independent_state_or_v1_clean_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'a.json'
            dst_v1 = Path(tmp) / 'b.json'
            dst_v2 = Path(tmp) / 'c.json'
            ConfigV2Store(src).replace(_sample_config())
            ConfigV2Store(src).migrate()

            self.assertTrue(copy_config(src, dst_v1, keep_v2=False))
            self.assertTrue(copy_config(src, dst_v2, keep_v2=True))

            raw_src = json.loads(src.read_text(encoding='utf-8'))
            raw_v1 = json.loads(dst_v1.read_text(encoding='utf-8'))
            raw_v2 = json.loads(dst_v2.read_text(encoding='utf-8'))

            self.assertNotIn('_runtime_state_id', raw_v1)
            self.assertEqual(raw_v1['orochi']['scheduler']['next_run'], '2026-11-29 01:00:00')
            self.assertEqual(raw_v2['schema_version'], 2)
            self.assertNotEqual(raw_src['_runtime_state_id'], raw_v2['_runtime_state_id'])

            # Mutating c's schedule must never affect a's schedule.
            ConfigV2Store(dst_v2).transaction(
                lambda d: {**d, 'running_task': 'RealmRaid'}
            )
            self.assertEqual(ConfigV2Store(src).read()['running_task'], 'Orochi')
            self.assertEqual(ConfigV2Store(dst_v2).read()['running_task'], 'RealmRaid')

    def test_rename_recovers_pending_journal_and_delete_cleans_detached_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_p = Path(tmp) / 'old.json'
            new_p = Path(tmp) / 'new.json'
            store = ConfigV2Store(old_p)
            store.replace(_sample_config())
            store.migrate()
            state_id = json.loads(old_p.read_text(encoding='utf-8'))['_runtime_state_id']
            state_file = Path(tmp) / 'runtime_state' / f'{state_id}.json'
            self.assertTrue(state_file.exists())

            self.assertTrue(rename_config(old_p, new_p))
            self.assertFalse(old_p.exists())
            self.assertTrue(new_p.exists())
            self.assertEqual(ConfigV2Store(new_p).read()['running_task'], 'Orochi')

            # Export portable without runtime fields
            portable = ConfigV2Store(new_p).export_portable(include_runtime=False)
            self.assertNotIn('_runtime_state_id', portable)
            self.assertNotIn('running_task', portable)
            self.assertNotIn('next_run', portable['orochi']['scheduler'])

            # Delete removes static file + detached UUID state file
            self.assertTrue(delete_config(new_p))
            self.assertFalse(new_p.exists())
            self.assertFalse(state_file.exists())


class R3MiddlewareTelemetryRecoveryTests(unittest.TestCase):
    def test_telemetry_retention_and_non_masking_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / 'telemetry.sqlite3'
            store = TelemetryStore(db)
            for i in range(8):
                run = store.begin('oas1', f'Task{i}')
                run.add_metric('clicks', i + 1)
                run.finish(TaskResult(status=TaskStatus.SUCCESS))
            removed = store.prune(max_age_days=30, max_rows=3)
            self.assertEqual(removed, 5)
            self.assertEqual(len(store.recent(limit=20)), 3)

            # Simulate broken DB path in TelemetryMiddleware: business exception must NOT be masked.
            class BrokenStore:
                def begin(self, inst, task):
                    r = store.begin(inst, task)
                    r.store = self
                    return r

                def _finish(self, *args, **kwargs):
                    raise RuntimeError('disk_full_simulated')

            class BusinessError(Exception):
                pass

            mw = TelemetryMiddleware(BrokenStore())
            pipe = TaskPipeline([mw])
            ctx = TaskContext(instance='oas1', task='Orochi')
            res, err = pipe.execute(ctx, lambda: (_ for _ in ()).throw(BusinessError('real_bug')))
            self.assertIsInstance(err, BusinessError)
            self.assertEqual(res.status, TaskStatus.FAILED)

    def test_popup_middleware_rate_limit_and_metrics(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TelemetryStore(Path(tmp) / 't.sqlite3')
            hits = []
            popup = PopupInterceptorMiddleware(
                rules=[lambda ctx, f: (hits.append(f) or True)],
                min_interval_seconds=0.0,
                max_hits_per_task=2,
            )
            pipe = TaskPipeline([PreFlightMiddleware(), popup, TelemetryMiddleware(store)])
            ctx = TaskContext(instance='oas1', task='RealmRaid')

            def run_fn():
                for i in range(4):
                    pipe.dispatch_frame(ctx, f'frame_{i}')
                record_metric('battles', 3)
                return TaskResult(status=TaskStatus.SUCCESS, summary='done')

            res, err = pipe.execute(ctx, run_fn)
            self.assertIsNone(err)
            self.assertEqual(len(hits), 2)
            rows = store.recent('oas1', limit=5)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]['metrics']['popup_dismissed'], 2)
            self.assertEqual(rows[0]['metrics']['battles'], 3)
            self.assertEqual(rows[0]['metrics']['frames'], 4)

    def test_recovery_gates_arbiter_and_l3_diagnostic_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            diag = DiagnosticStore(Path(tmp) / 'diag', max_bundles=5)
            arbiter = RecoveryArbiter()
            ctrl = TieredRecoveryController(
                arbiter=arbiter,
                diagnostics=diag,
                l1_threshold_s=15.0,
                l2_threshold_s=35.0,
                l3_threshold_s=60.0,
                min_cooldown_s=0.0,
                max_l1_per_task=2,
                max_l2_per_task=1,
            )

            # 1. Explicit long wait & active battle are suppressed.
            self.assertEqual(
                ctrl.evaluate(ProgressSnapshot(stalled_seconds=90, in_explicit_long_wait=True)).level,
                RecoveryLevel.NONE,
            )
            self.assertEqual(
                ctrl.evaluate(ProgressSnapshot(stalled_seconds=90, in_battle=True)).level,
                RecoveryLevel.NONE,
            )
            # 2. Ambiguous last touch never triggers L1 replay.
            self.assertEqual(
                ctrl.evaluate(ProgressSnapshot(stalled_seconds=20, ambiguous_last_touch=True)).level,
                RecoveryLevel.NONE,
            )
            # 3. Single-owner arbiter blocks RecoveryV2 while legacy AI recovery owns it.
            with arbiter.claim('legacy_ai') as ok:
                self.assertTrue(ok)
                dec = ctrl.handle(ProgressSnapshot(stalled_seconds=75), instance='oas1', task='Chess')
                self.assertEqual(dec.level, RecoveryLevel.NONE)
                self.assertEqual(dec.reason, 'arbiter_busy')

            # 4. L3 creates bounded diagnostic bundle (<=3 frames, <=20 actions) and blocks path traversal.
            ring = FrameRingBuffer(maxlen=3)
            for i in range(5):
                ring.push(np.full((64, 64, 3), i * 40, dtype=np.uint8))
            dec_l3 = ctrl.handle(
                ProgressSnapshot(stalled_seconds=75),
                instance='oas1',
                task='Chess',
                frames=ring.snapshot(),
                actions=[f'act_{i}' for i in range(30)],
                device_state={'input_transport': 'ADB'},
            )
            self.assertEqual(dec_l3.level, RecoveryLevel.L3_RESTART)
            self.assertIsNotNone(dec_l3.bundle_id)
            bundle = diag.get_bundle(dec_l3.bundle_id)
            self.assertEqual(len(bundle['frames']), 3)
            self.assertEqual(len(bundle['actions']), 20)
            self.assertIsNotNone(diag.get_frame_bytes(dec_l3.bundle_id, 'frame_0.jpg'))
            self.assertIsNone(diag.get_bundle('../escape'))
            self.assertIsNone(diag.get_frame_bytes(dec_l3.bundle_id, '../manifest.json'))


if __name__ == '__main__':
    unittest.main()
