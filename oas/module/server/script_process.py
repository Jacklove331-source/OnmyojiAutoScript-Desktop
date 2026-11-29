# This Python file uses the following encoding: utf-8
# @author runhey
# 脚本进程
# github https://github.com/runhey
import sys, os
import signal
import multiprocessing
import threading
import time
from contextlib import asynccontextmanager
from threading import Lock
from asyncio import QueueEmpty, CancelledError, sleep
from queue import Empty as MultiprocessingQueueEmpty
from enum import Enum

from module.logger import logger
from module.server.config_manager import ConfigManager
from module.server.script_websocket import ScriptWSManager
from module.runtime.cancel_token import CancelToken, TaskCancelled, bind_cancel_token
from module.runtime.supervisor import stop_worker
from module.server.event_bus import server_event_bus


class ScriptState(int, Enum):
    INACTIVE = 0
    RUNNING = 1
    WARNING = 2
    UPDATING = 3


class ScriptProcess(ScriptWSManager):

    def __init__(self, config_name: str) -> None:
        super().__init__()
        if config_name not in ConfigManager.all_script_files():
            raise FileNotFoundError(f'{config_name}.json not found')
        self.config_name = config_name  # config_name
        self.log_pipe_out, self.log_pipe_in = multiprocessing.Pipe(False)
        self.state_queue = multiprocessing.Queue()
        self.state: ScriptState = ScriptState.INACTIVE
        self._process = None
        self._ipc_closed = False
        self.accept_starts = True
        self._cancel_token = CancelToken(multiprocessing.Event())
        self.last_heartbeat = None
        self.last_stop_result = None
        self._lifecycle_lock = Lock()

    @asynccontextmanager
    async def _lifecycle(self):
        # Start/stop can also be called by the manager's background event loop.
        while not self._lifecycle_lock.acquire(blocking=False):
            await sleep(0.01)
        try:
            yield
        finally:
            self._lifecycle_lock.release()

    async def start(self):
        async with self._lifecycle():
            if not self.accept_starts:
                raise RuntimeError('Server is stopping; new workers are disabled')
            if self._process and self._process.is_alive():
                self.state = ScriptState.RUNNING
                await self.broadcast_state({"state": self.state})
                logger.info(f'Script {self.config_name} is already running; keep the existing process')
                return
            if self._process is not None:
                self._process.join(timeout=0)
                self._process.close()
                self._process = None
                self._close_ipc()
            if self._ipc_closed:
                self.log_pipe_out, self.log_pipe_in = multiprocessing.Pipe(False)
                self.state_queue = multiprocessing.Queue()
                self._ipc_closed = False
            try:
                self._cancel_token = CancelToken(multiprocessing.Event())
                process = multiprocessing.Process(target=func,
                                                  args=(self.config_name, self.state_queue, self.log_pipe_in,
                                                        self._cancel_token.event),
                                                  name=self.config_name,
                                                  daemon=True)
                process.start()
            except Exception:
                self._process = None
                self.state = ScriptState.WARNING
                await self.broadcast_state({"state": self.state})
                raise
            self._process = process
            self.state = ScriptState.RUNNING
            await self.broadcast_state({"state": self.state})

    async def stop(self):
        async with self._lifecycle():
            process = self._process
            result = await stop_worker(process, self._cancel_token)
            self.last_stop_result = result
            if not result.exited:
                self.state = ScriptState.WARNING
                await self.broadcast_state({'state': self.state, 'error': {
                    'code': 'STOP_TIMEOUT', 'reason': 'Worker did not exit',
                    'fix_hint': 'Inspect this worker PID; other processes were left alone'}})
                return result
            if process is not None:
                process.close()
            self._process = None
            # Never reuse a pipe/queue after force termination: Windows may have
            # stopped a writer in the middle of a frame.
            self._close_ipc()
            self.state = ScriptState.INACTIVE
            await self.broadcast_state({"state": self.state})
            return result

    async def broadcast_state(self, data: dict):
        try:
            topic = 'schedule.updated' if 'schedule' in data else (
                'heartbeat' if 'heartbeat' in data else 'state.changed'
            )
            server_event_bus.publish(self.config_name, topic, data)
        except Exception:  # noqa: BLE001
            pass
        await super().broadcast_state(data)

    async def broadcast_log(self, log: str):
        try:
            server_event_bus.publish(self.config_name, 'log.line', {'message': str(log)})
        except Exception:  # noqa: BLE001
            pass
        await super().broadcast_log(log)

    def _close_ipc(self):
        if not self._ipc_closed:
            self.log_pipe_out.close()
            self.log_pipe_in.close()
            self.state_queue.cancel_join_thread()
            self.state_queue.close()
            self._ipc_closed = True

    async def coroutine_broadcast_state(self):
        try:
            while 1:
                if self.state == ScriptState.INACTIVE or self._ipc_closed:
                    await sleep(1)
                    continue
                await sleep(0.1)
                try:
                    if self._ipc_closed:
                        await sleep(0.5)
                        continue
                    if self._process is not None and not self._process.is_alive():
                        self.state = ScriptState.WARNING
                        await self.broadcast_state({'state': self.state, 'error': {
                            'code': 'WORKER_EXITED', 'reason': str(self._process.exitcode),
                            'fix_hint': 'Inspect the last worker log'}})
                    data = self.state_queue.get_nowait()
                    if not data:
                        await sleep(0.5)
                        continue
                    if 'heartbeat' in data:
                        self.last_heartbeat = data['heartbeat']
                    if 'state' in data:
                        self.state = ScriptState(data['state'])
                    await self.broadcast_state(data)
                except (QueueEmpty, MultiprocessingQueueEmpty):
                    await sleep(0.5)
                    continue
                except Exception as e:
                    logger.error(f'State queue error ({type(e).__name__}): {e}')
                    await sleep(0.5)
                    continue
        except CancelledError as e:
            logger.warning(f'{self.config_name} state coroutine is cancelled')
            return

    async def coroutine_broadcast_log(self):
        try:
            while 1:
                if self.state == ScriptState.INACTIVE or self._ipc_closed:
                    await sleep(1)
                    continue
                await sleep(0.05)
                try:
                    if self._ipc_closed:
                        await sleep(0.5)
                        continue
                    if not self.log_pipe_out.poll():
                        await sleep(0.3)
                        continue
                    log = self.log_pipe_out.recv()
                    if not log:
                        await sleep(0.5)
                        continue
                    await self.broadcast_log(log)
                except EOFError as e:
                    await sleep(0.5)
                    logger.warning(f'EOFError: {e}')
                    continue
                except Exception as e:
                    logger.error(f'Log Error: {e}')
                    continue
        except CancelledError as e:
            logger.warning(f'{self.config_name} log coroutine is cancelled')
            return


def func(config: str, state_queue: multiprocessing.Queue, log_pipe_in, cancel_event=None) -> None:
    token = CancelToken(cancel_event)
    bind_cancel_token(token)
    finished = threading.Event()
    script = None

    def signal_handler(signum, frame):
        token.cancel()

    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)

    def start_log() -> None:
        try:
            from module.logger import set_file_logger, set_func_logger
            set_file_logger(name=config)
            # 管道对端（GUI 服务进程）可能已经退出：写入前先判流状态，
            # 关闭后由 logger 自动降级为只写文件日志，而不是抛 BrokenPipeError 打断任务
            set_func_logger(log_pipe_in.send, is_open=lambda: not log_pipe_in.closed)
        except Exception as e:
            logger.exception(f'Start log error')
            logger.error(f'Error: {e}')
            raise
    def report(data):
        try:
            state_queue.put_nowait(data)
        except Exception:
            pass

    def heartbeat():
        last_frame_count = 0
        last_tick = time.monotonic()
        try:
            import psutil
            worker_process = psutil.Process(os.getpid())
        except ImportError:
            worker_process = None
        while not finished.wait(1.0):
            device = script.__dict__.get('device') if script is not None else None
            model = script.__dict__.get('config') if script is not None else None
            now = time.monotonic()
            frames = device.__dict__.get('runtime_frame_count', 0) if device is not None else 0
            transport = device.__dict__.get('input_transport') if device is not None else None
            try:
                mem_mb = worker_process.memory_info().rss / 1024 ** 2 if worker_process is not None else None
            except Exception:
                mem_mb = None
            settings = getattr(getattr(model, 'script', None), 'device', None) if model is not None else None
            capture = getattr(settings, 'screenshot_method', None)
            report({'heartbeat': {'ts': time.time(), 'state': 'stopping' if token.cancelled else 'running',
                                  'task': str(getattr(model, 'task', '') or ''),
                                  'fps': max(0, frames - last_frame_count) / max(0.001, now - last_tick),
                                  'mem_mb': mem_mb,
                                  'last_action_ts': getattr(transport, 'last_action_ts', None),
                                  'capture_driver': getattr(capture, 'value', capture),
                                  'input_driver': getattr(transport, 'active', None)}})
            last_frame_count, last_tick = frames, now

    try:
        start_log()
        token.checkpoint()
        from script import Script
        script = Script(config_name=config)
        script.state_queue = state_queue
        threading.Thread(target=heartbeat, daemon=True, name='runtime-heartbeat').start()
        script.loop()
    except TaskCancelled:
        logger.info(f'Script {config} stopped cooperatively')
    except SystemExit as e:
        if e.code not in (None, 0):
            report({'state': ScriptState.WARNING, 'error': {
                'code': 'WORKER_EXIT', 'reason': str(e.code),
                'fix_hint': 'Inspect instance logs and device configuration'}})
            raise
    except Exception as e:
        report({'state': ScriptState.WARNING, 'error': {
            'code': 'WORKER_FAILED', 'reason': f'{type(e).__name__}: {e}',
            'fix_hint': 'Inspect instance logs and device configuration'}})
        logger.exception(f'Run script {config} error')
        raise
    finally:
        finished.set()
        if script is not None:
            try:
                script.close()
            except Exception as e:
                logger.warning(f'Worker cleanup failed: {e}')
        if token.cancelled:
            report({'state': ScriptState.INACTIVE})
        log_pipe_in.close()
        state_queue.close()
        # Do not wait forever for a disconnected parent's queue reader.
        state_queue.cancel_join_thread()


if __name__ == '__main__':
    p = ScriptProcess('oas1')
    p.start()
    from time import sleep
    sleep(10)
    logger.info(p._process.exitcode)


