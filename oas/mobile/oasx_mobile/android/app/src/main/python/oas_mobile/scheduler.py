"""手机端轻量调度器：按顺序循环执行任务，跑完等间隔再跑（无人值守）。

为什么不在 APK 里直接用 OAS 的 scheduler：它依赖 config 里的时间表 + WebUI 状态，
手机端只需要「按周期跑我关心的任务」。
接口：
    POST /scheduler/start?tasks=WantedQuests,DailyTrifles&interval=1800
    POST /scheduler/stop
    GET  /scheduler/status
"""

from __future__ import annotations

import threading
import time

from module.logger import logger

SCHEDULER = {
    "running": False,
    "tasks": [],
    "interval": 1800,
    "current": "",
    "round": 0,
    "last_finished": 0,
    "next_at": 0,
    "log": [],
}

_LOCK = threading.Lock()
_STOP = threading.Event()
_THREAD = None


def _log(message: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {message}"
    with _LOCK:
        SCHEDULER["log"].append(line)
        del SCHEDULER["log"][:-30]
    logger.info(f'[scheduler] {message}')


def status() -> dict:
    with _LOCK:
        return dict(SCHEDULER)


def start(tasks, interval: int = 1800, config_name: str = "oas1") -> dict:
    global _THREAD
    if isinstance(tasks, str):
        tasks = [name for name in tasks.split(',') if name.strip()]
    tasks = [str(name).strip() for name in tasks if str(name).strip()]
    if not tasks:
        return {"ok": False, "error": "tasks required"}

    with _LOCK:
        if SCHEDULER["running"]:
            return {"ok": False, "error": "scheduler already running", "status": status()}
        SCHEDULER.update({"running": True, "tasks": tasks, "interval": int(interval),
                          "round": 0, "current": "", "next_at": 0, "log": []})
    _STOP.clear()

    def worker() -> None:
        from .task_runner import run_task, status as task_status

        round_index = 0
        while not _STOP.is_set():
            round_index += 1
            for name in tasks:
                if _STOP.is_set():
                    break
                with _LOCK:
                    SCHEDULER.update({"current": name, "round": round_index})
                _log(f'round {round_index}: run {name}')
                try:
                    run_task(name, config_name, login=True)
                except Exception as error:  # noqa: BLE001
                    _log(f'{name} start failed: {error!r}')
                    continue
                # 等它跑完（最多 40 分钟，防呆）
                deadline = time.time() + 40 * 60
                while time.time() < deadline and not _STOP.is_set():
                    state = task_status()
                    if not state.get("running"):
                        _log(f"{name} finished: ok={state.get('ok')} err={str(state.get('error'))[:80]}")
                        break
                    time.sleep(5)
                else:
                    _log(f'{name} timeout or stopped')
                with _LOCK:
                    SCHEDULER["last_finished"] = int(time.time())
                if _STOP.is_set():
                    break
            wait_s = max(30, int(interval))
            with _LOCK:
                SCHEDULER["next_at"] = int(time.time()) + wait_s
            _log(f'wait {wait_s}s before next round')
            end = time.time() + wait_s
            while time.time() < end and not _STOP.is_set():
                time.sleep(2)
        with _LOCK:
            SCHEDULER.update({"running": False, "current": "", "next_at": 0})
        _log('scheduler stopped')

    _THREAD = threading.Thread(target=worker, name='oas-scheduler', daemon=True)
    _THREAD.start()
    return {"ok": True, "started": True, "tasks": tasks, "interval": interval}


def stop() -> dict:
    _STOP.set()
    with _LOCK:
        SCHEDULER.update({"running": False, "current": "", "next_at": 0})
    return {"ok": True, "stopped": True}
