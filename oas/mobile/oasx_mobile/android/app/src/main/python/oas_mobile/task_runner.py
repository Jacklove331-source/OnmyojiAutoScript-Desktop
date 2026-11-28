"""在 APK 里真正跑 OAS 任务：加载配置 + 构造手机 Device + 执行 ScriptTask。

这是「阶段三」的入口：`/task/run?name=Restart` 之后，手机上会自己截图、自己点。

关键点：
1. **工作目录**：OAS 的 Config 从 `config/<name>.json` 读，任务从 `config/` 里取参数；
   手机上没有仓库目录 → 首次运行时把打包进 assets 的模板配置释放到应用私有目录，
   并把进程 cwd 指过去。
2. **单例执行**：同一时间只跑一个任务，状态存在模块级变量里，供 `/task/status` 查询。
3. 异常必须落到 status 里（手机上没法看控制台）。
"""

from __future__ import annotations

import json
import os
import threading
import time
import traceback

TASK_STATE = {
    "running": False,
    "task": "",
    "started_at": 0,
    "finished_at": 0,
    "ok": None,
    "error": "",
    "log_tail": [],
    "device": "",
    "cwd": "",
}

_LOCK = threading.Lock()
_THREAD = None


def _log(message: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {message}"
    TASK_STATE["log_tail"].append(line)
    del TASK_STATE["log_tail"][:-40]
    print(line)


def prepare_workspace() -> str:
    """把运行目录准备好（配置模板 + 日志目录），返回工作目录路径。"""
    from java import jclass  # type: ignore - 只有在 Chaquopy 里才存在

    python_cls = jclass("com.chaquo.python.Python")
    application = python_cls.getPlatform().getApplication()
    base = application.getFilesDir().getAbsolutePath()
    oas_dir = os.path.join(base, "oas")
    for sub in ("config", "log", "screenshot"):
        os.makedirs(os.path.join(oas_dir, sub), exist_ok=True)
    if os.getcwd() != oas_dir:
        os.chdir(oas_dir)
    TASK_STATE["cwd"] = oas_dir
    return oas_dir


def status() -> dict:
    with _LOCK:
        return dict(TASK_STATE)


def _make_config(name: str):
    """构造 OAS Config（缺配置文件时先落一份最小配置）。"""
    from module.config.config import Config
    from module.config.utils import filepath_config, read_file

    path = filepath_config(name)
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({}, handle)
    _ = read_file(path)
    return Config(name)


def run_task(name: str, config_name: str = "oas1", wait: bool = False,
             login: bool = True) -> dict:
    """后台启动一个 OAS 任务；wait=True 时阻塞直到结束（调试用）。"""
    global _THREAD

    with _LOCK:
        if TASK_STATE["running"]:
            return {"ok": False, "error": "another task is running", "status": status()}
        TASK_STATE.update({
            "running": True, "task": name, "started_at": time.time(),
            "finished_at": 0, "ok": None, "error": "", "log_tail": [],
        })

    def worker() -> None:
        try:
            prepare_workspace()
            _log(f"workspace ready: {TASK_STATE['cwd']}")
            config = _make_config(config_name)
            _log(f"config loaded: {config_name}")

            from module.device.device import Device
            device = Device(config)
            TASK_STATE["device"] = type(device).__name__
            _log("device ready (virtual display backend)")

            if login:
                from oas_mobile.login import ensure_logged_in
                display = device.app_start() if hasattr(device, "app_start") else -1
                _log(f"login: starting via OCR (display={display})")
                ok_login = ensure_logged_in(device._ensure_display())
                _log(f"login result: {ok_login}")

            module_path = f"tasks.{name}.script_task"
            module = __import__(module_path, fromlist=["ScriptTask"])
            task = module.ScriptTask(config, device)
            _log(f"task instantiated: {module_path}")

            from module.exception import TaskEnd

            try:
                result = task.run() if hasattr(task, "run") else None
                ok = bool(result) if result is not None else True
                detail = f"task finished: {result}"
            except TaskEnd:
                # OAS 的约定：TaskEnd = 任务正常跑完
                ok = True
                detail = "task finished normally (TaskEnd)"
            with _LOCK:
                TASK_STATE.update({"ok": ok, "running": False,
                                   "finished_at": time.time(), "error": ""})
            _log(detail)
        except Exception as error:  # noqa: BLE001
            tb = traceback.format_exc().strip().splitlines()[-12:]
            with _LOCK:
                TASK_STATE.update({"ok": False, "running": False,
                                   "finished_at": time.time(), "error": f"{type(error).__name__}: {error}"})
            for line in tb:
                _log(line)

    _THREAD = threading.Thread(target=worker, name=f"oas-task-{name}", daemon=True)
    _THREAD.start()
    if wait:
        _THREAD.join(timeout=600)
    return {"ok": True, "started": True, "task": name, "status": status()}
