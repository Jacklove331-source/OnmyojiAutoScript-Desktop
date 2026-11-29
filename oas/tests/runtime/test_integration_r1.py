import asyncio
from datetime import datetime
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, PropertyMock, Mock, patch

from module.config.config_model import ConfigModel
from module.config.store import JsonConfigStore
from module.device.device import Device
from module.device.desktop_device import DesktopDevice
from module.device.control import Control
from module.device.method.minitouch import MinitouchNotInstalledError
from module.runtime.supervisor import RuntimeSupervisor, StopResult
from module.server.script_process import ScriptProcess, ScriptState


class ModelCompatibility(unittest.TestCase):
    def test_idle_release_uses_schema_device_method_and_rearms_primary(self):
        from types import SimpleNamespace
        from module.device.transports.input import InputTransport
        device = Device.__new__(Device)
        device.config = SimpleNamespace(script=SimpleNamespace(device=SimpleNamespace(screenshot_method='nemu_ipc')))
        device.nemu_ipc_release = Mock()
        client = Mock()
        transport = InputTransport({})
        transport.disabled.add('minitouch')
        device.__dict__.update(input_transport=transport, _minitouch_client=client, minitouch_builder=object())
        with patch.object(Device, 'is_desktop', new_callable=PropertyMock, return_value=False):
            device.release_during_wait()
        device.nemu_ipc_release.assert_called_once()
        client.close.assert_called_once()
        self.assertNotIn('minitouch_builder', device.__dict__)
        self.assertNotIn('minitouch', transport.disabled)

    def test_device_facade_click_long_swipe_drag_survive_missing_minitouch(self):
        from types import SimpleNamespace
        control = Control.__new__(Control)
        control.config = SimpleNamespace(script=SimpleNamespace(device=SimpleNamespace(control_method='minitouch')))
        calls = []
        control.click_adb = lambda *a, **kw: calls.append(('click', a))
        control.long_click_adb = lambda *a, **kw: calls.append(('long_click', a))
        control.swipe_adb = lambda *a, **kw: calls.append(('swipe', a))
        with patch.object(Control, 'is_desktop', new_callable=PropertyMock, return_value=False), \
             patch.object(Control, 'minitouch_builder', new_callable=PropertyMock,
                          side_effect=MinitouchNotInstalledError('injected missing binary')):
            control.click(10, 20)
            control.long_click(10, 20, duration=0.6)
            control.swipe((10, 20), (110, 120), duration=0.2)
            control.drag((10, 20), (110, 120))
        self.assertEqual([name for name, _ in calls], ['click', 'long_click', 'swipe', 'swipe'])
        self.assertEqual(control.input_transport.active, 'ADB')

    def test_cleanup_releases_touch_and_handles_even_after_connection_errors(self):
        actions = []
        class Ipc:
            def up(self):
                actions.append('up')
                raise OSError('disconnected')
            def disconnect(self): actions.append('disconnect')
        class Socket:
            def sendall(self, value): raise BrokenPipeError()
            def close(self): actions.append('close')
        device = Device.__new__(Device)
        device.__dict__.update(nemu_ipc=Ipc(), _minitouch_client=Socket())
        device.close()
        device.close()
        self.assertEqual(actions, ['up', 'disconnect', 'close'])

    def test_real_stale_models_preserve_ui_scheduler_and_unknown_fields(self):
        original = Path.cwd()
        with tempfile.TemporaryDirectory() as folder:
            os.chdir(folder)
            try:
                store = JsonConfigStore(Path(folder, 'config', 'account.json'))
                store.replace({'orochi': {'scheduler': {'enable': True}}, 'future_custom': {'keep': 1}})
                ui, scheduler = ConfigModel('account'), ConfigModel('account')
                ui.orochi.scheduler.enable = False
                ui.save()
                scheduler.orochi.scheduler.next_run = datetime(2030, 1, 2, 3, 4, 5)
                scheduler.save()
                scheduler.running_task = 'Orochi'  # the auto-save path must also merge
                result = store.read()
                self.assertFalse(result['orochi']['scheduler']['enable'])
                self.assertEqual(result['orochi']['scheduler']['next_run'], '2030-01-02 03:04:05')
                self.assertEqual(result['future_custom'], {'keep': 1})
            finally:
                os.chdir(original)

    def test_device_instances_do_not_share_watchdog_or_click_history(self):
        # Stop construction at the external-device boundary; no ADB/window calls.
        with patch.object(DesktopDevice, '__init__', lambda self, *a, **kw: None), \
             patch.object(Device, 'is_desktop', new_callable=PropertyMock, return_value=True), \
             patch.object(Device, '_init_desktop', return_value=None):
            left, right = Device(), Device()
        left.detect_record.add('one')
        left.click_record.append('one')
        self.assertEqual(right.detect_record, set())
        self.assertEqual(list(right.click_record), [])
        self.assertIsNot(left.stuck_timer, right.stuck_timer)
        self.assertIsNot(left._screenshot_interval, right._screenshot_interval)


class FakeProcess:
    pid = 123
    exitcode = 0
    def __init__(self, *a, **kw):
        self.alive = False
        self.closed = False
    def start(self): self.alive = True
    def is_alive(self): return self.alive
    def join(self, timeout=None): pass
    def close(self): self.closed = True


class ManagerLifecycle(unittest.IsolatedAsyncioTestCase):
    async def test_duplicate_start_stop_and_restart_rebuild_ipc(self):
        with patch('module.server.script_process.ConfigManager.all_script_files', return_value=['test']):
            worker = ScriptProcess('test')
        worker.broadcast_state = AsyncMock()
        created = []
        def factory(*a, **kw):
            process = FakeProcess()
            created.append(process)
            return process
        async def fake_stop(process, token):
            token.cancel()
            if process is not None: process.alive = False
            return StopResult(True, False, True, process.pid if process else None)
        with patch('module.server.script_process.multiprocessing.Process', side_effect=factory), \
             patch('module.server.script_process.stop_worker', side_effect=fake_stop):
            await asyncio.gather(worker.start(), worker.start())
            self.assertEqual(len(created), 1)
            first_pipe = worker.log_pipe_out
            await worker.stop()
            self.assertTrue(first_pipe.closed)
            self.assertTrue(created[0].closed)
            await worker.start()
            self.assertFalse(worker.log_pipe_out.closed)
            self.assertIsNot(first_pipe, worker.log_pipe_out)
            # A natural exit must also close its old process/IPC before starting again.
            created[-1].alive = False
            second_pipe = worker.log_pipe_out
            await worker.start()
            self.assertTrue(second_pipe.closed)
            self.assertTrue(created[1].closed)
            await RuntimeSupervisor({'test': worker}).shutdown()
            self.assertEqual(worker.state, ScriptState.INACTIVE)
            with self.assertRaises(RuntimeError):
                await worker.start()


if __name__ == '__main__':
    unittest.main()
