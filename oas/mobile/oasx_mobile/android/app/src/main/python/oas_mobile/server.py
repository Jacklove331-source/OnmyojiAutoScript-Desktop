"""OAS Mobile 本地服务：给 Flutter(OASX) 界面用的最小 HTTP 接口。

设计取舍：
- 优先用 aiohttp（异步、后续要挂 WebSocket 给 OASX 推送日志）；
- 若 aiohttp 未打进 APK（阶段 2a 为了先验证「Python + Kotlin 桥」而没装依赖），
  自动退回 Python 标准库 `http.server`，接口保持一致，保证阶段二能立刻在真机上验证。

接口：
    GET  /health          {ok, version, bridge_available, bridge_reason, server}
    GET  /screenshot.png  当前屏幕 PNG
    POST /tap?x=&y=       点击
    POST /swipe?x1=&y1=&x2=&y2=
"""

from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import __version__, bridge

logger = logging.getLogger("oas_mobile.server")

DEFAULT_PORT = 22267  # 与 OAS 桌面 WebUI 相同端口，方便 OASX 复用默认地址

# 当前使用的虚拟屏 id（-1 表示未创建）。后台挂机时游戏跑在这块屏上，主屏留给用户。
VIRTUAL_DISPLAY_ID = -1

# 默认被自动化 App（阴阳师）
DEFAULT_TARGET_PACKAGE = "com.netease.onmyoji.wyzymnqsd_cps"


def _ensure_display(package: str = DEFAULT_TARGET_PACKAGE) -> int:
    """确保虚拟屏可用。

    overlay 虚拟屏在部分模拟器/ROM 上会被系统悄悄销毁（实测 MuMu：游戏搬到副屏后一段时间就没了），
    所以每次截图/注入前都要确认它还活着；不在了就重建并把任务再搬过去。
    """
    global VIRTUAL_DISPLAY_ID
    if VIRTUAL_DISPLAY_ID >= 0 and bridge.display_alive(VIRTUAL_DISPLAY_ID):
        return VIRTUAL_DISPLAY_ID
    display = bridge.display_ensure_app(package)
    if display >= 0:
        VIRTUAL_DISPLAY_ID = display
    return display


def _set_config_value(script_name: str, task_name: str, group_name: str,
                      argument: str, raw_value, value_type: str = "") -> bool:
    """走 OAS 官方入口写配置值（校验 + 正确序列化）。"""
    try:
        from .task_runner import prepare_workspace
        prepare_workspace()
        from module.config.config import Config

        value = raw_value
        if value_type == "integer":
            value = int(float(value))
        elif value_type == "number":
            value = float(value)
        elif value_type == "boolean":
            value = str(value).lower() in ("true", "1", "yes")

        config = Config(script_name)
        ok = bool(config.model.script_set_arg(task_name, group_name, argument, value))
        logger.info(f'[mobile] config set {script_name}/{task_name}/{group_name}/{argument}={value!r} -> {ok}')
        return ok
    except Exception as error:  # noqa: BLE001
        logger.exception(f'[mobile] config set failed: {error!r}')
        return False


def _task_args(script_name: str, task_name: str) -> dict:
    """`Config(script).model.script_task(task)` → OASX 需要的参数树。"""
    from module.config.config import Config

    config = Config(script_name)
    model = getattr(config, "model", None)
    if model is None or not hasattr(model, "script_task"):
        return {}
    return model.script_task(task_name)


def _workspace() -> str:
    """应用私有工作目录（config/ log/ 所在）；桌面环境退回 cwd。"""
    try:
        import os
        from java import jclass  # type: ignore

        application = jclass("com.chaquo.python.Python").getPlatform().getApplication()
        base = application.getFilesDir().getAbsolutePath()
        return os.path.join(base, "oas")
    except Exception:  # noqa: BLE001
        import os
        return os.getcwd()


def _config_list() -> list:
    """列出工作目录 config/*.json（OASX 的配置下拉）。"""
    try:
        import glob
        import os
        cfg_dir = os.path.join(_workspace(), "config")
        os.makedirs(cfg_dir, exist_ok=True)
        pattern = os.path.join(cfg_dir, "*.json")
        names = sorted(os.path.splitext(os.path.basename(path))[0]
                       for path in glob.glob(pattern))
        if not names:
            # 没有任何配置时落一份最小的 oas1，保证 OASX 下拉可用
            import json
            default_path = os.path.join(cfg_dir, "oas1.json")
            if not os.path.exists(default_path):
                with open(default_path, "w", encoding="utf-8") as handle:
                    json.dump({}, handle)
            names = ["oas1"]
        return names
    except Exception:  # noqa: BLE001
        return []


def _next_config_name() -> str:
    existing = set(_config_list())
    for index in range(1, 100):
        name = f"oas{index}"
        if name not in existing:
            return name
    return "oas_new"


def _script_menu() -> dict:
    """按 tasks 包目录生成菜单：{分组: [任务名]}（OASX 侧边栏用）。"""
    try:
        import os
        import tasks as tasks_package

        import importlib.util

        base = os.path.dirname(getattr(tasks_package, "__file__", "") or "")
        if not base:
            paths = getattr(tasks_package, "__path__", None)
            if paths:
                base = list(paths)[0]
        groups = {}
        for name in sorted(os.listdir(base)):
            if name.startswith("__") or "." in name:
                continue
            # 资产文件系统下 os.path.isfile 不可靠，用 import 机制判断任务是否可加载
            try:
                spec = importlib.util.find_spec(f"tasks.{name}.script_task")
            except Exception:  # noqa: BLE001
                spec = None
            if spec is not None:
                groups.setdefault("Tasks", []).append(name)
        return groups or {"Tasks": []}
    except Exception:  # noqa: BLE001
        return {"Tasks": []}


def _health_payload() -> dict:
    available = bridge.available()
    return {
        "ok": True,
        "version": __version__,
        "bridge_available": available,
        "bridge_reason": None if available else bridge.unavailable_reason(),
        "background_service": bridge.service_running(),
        "paused": bridge.paused(),
    }


def _state_payload() -> dict:
    """后台运行状态：前台是哪个 App、目标游戏是否在前台、是否被用户暂停。"""
    foreground = bridge.foreground_package()
    return {
        "ok": True,
        "foreground": foreground,
        "target_foreground": bridge.is_target_foreground(),
        "background_service": bridge.service_running(),
        "paused": bridge.paused(),
        "can_inject": bridge.is_target_foreground() and not bridge.paused(),
        # 后台挂机（虚拟屏）能力
        "shizuku": bridge.shizuku_status(),
        "shizuku_ready": bridge.shizuku_available(),
        "virtual_display": VIRTUAL_DISPLAY_ID,
    }


def _injection_blocked() -> dict | None:
    """后台运行的核心守卫：目标游戏不在前台/用户暂停时，禁止注入手势。"""
    if bridge.paused():
        return {"ok": False, "paused": True, "reason": "paused by user"}
    if not bridge.is_target_foreground():
        return {"ok": False, "paused": True,
                "reason": f"target app not foreground (foreground={bridge.foreground_package()!r})"}
    return None


# ---------------------------------------------------------------- stdlib 实现


class _Handler(BaseHTTPRequestHandler):
    server_version = "OASMobile/0.1"

    def log_message(self, fmt: str, *args) -> None:  # 打到 logcat，方便 adb logcat 过滤
        logger.info("%s - %s", self.address_string(), fmt % args)

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, code: int, payload: dict) -> None:
        self._send(code, json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8"),
                   "application/json")

    def _handle_websocket(self, name: str) -> None:
        """`/ws/<config>`：握手后进入连接循环，推送状态/日志并响应 start/stop/get_state。"""
        from . import ws as ws_mod

        key = self.headers.get("Sec-WebSocket-Key", "")
        if not key:
            self.send_error(400, "missing Sec-WebSocket-Key")
            return
        self.wfile.write(ws_mod.handshake_response(key))
        self.wfile.flush()
        sock = self.connection

        def on_message(config_name: str, text: str):
            from . import scheduler as sched
            from . import task_runner

            if text == "__tick__":
                state = "running" if task_runner.status().get("running") else "idle"
                lines = [json.dumps({"state": state})]
                for entry in (task_runner.status().get("log_tail") or [])[-3:]:
                    lines.append(entry)
                return lines
            if text == "get_state":
                state = "running" if task_runner.status().get("running") else "idle"
                return [json.dumps({"state": state})]
            if text == "start":
                task_runner.run_task("WantedQuests", config_name, login=True)
                return [json.dumps({"state": "running"}), "[ws] WantedQuests started"]
            if text == "stop":
                sched.stop()
                return [json.dumps({"state": "idle"}), "[ws] stop requested"]
            return []

        ws_mod.serve_connection(sock, name, on_message)

    def do_GET(self) -> None:  # noqa: N802
        route = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(route.query).items()}

        if route.path.startswith("/ws/"):
            self._handle_websocket(route.path[len("/ws/"):])
            return
        if route.path == "/health":
            payload = _health_payload()
            payload["server"] = "stdlib"
            self._send_json(200, payload)
            return
        if route.path == "/vd/screenshot":
            # 隐藏屏必须从 App 自己的 ImageReader 抓帧
            try:
                if bridge.hidden_ready():
                    requested = int(query.get("display", -1))
                    hidden_id = bridge.hidden_display()
                    if requested in (-1, hidden_id):
                        data = bridge.hidden_screenshot()
                        if data:
                            self._send(200, data, "image/png")
                            return
                        logger.warning('[mobile] hidden capture returned empty')
            except Exception as error:  # noqa: BLE001
                logger.warning(f'[mobile] hidden screenshot failed: {error!r}')
            display = int(query.get("display", _ensure_display()))
            try:
                data = bridge.display_screenshot(display)
            except Exception as error:  # noqa: BLE001
                self._send_json(503, {"ok": False, "error": str(error)})
                return
            if not data:
                self._send_json(503, {"ok": False, "error": f"empty frame (display={display})"})
                return
            self._send(200, data, "image/png")
            return
        if route.path == "/assets":
            from .matcher import list_assets
            self._send_json(200, {"ok": True, "assets": list_assets()})
            return
        if route.path == "/match":
            from .matcher import match
            asset = query.get("asset", "")
            display = int(query.get("display", _ensure_display()))
            try:
                frame = bridge.display_screenshot(display)
            except Exception as error:  # noqa: BLE001
                self._send_json(503, {"ok": False, "error": str(error)})
                return
            self._send_json(200, match(asset, frame))
            return
        if route.path == "/match_self":
            # 自检：从当前虚拟屏帧里裁一块再匹配回去，命中位置必须等于裁剪原点
            # （证明「截图 → 解码 → 裁剪 → 模板匹配 → 坐标」整条链路在设备上正确）
            import cv2
            import numpy as np

            display = int(query.get("display", _ensure_display()))
            try:
                x = int(query.get("x", 100))
                y = int(query.get("y", 100))
                w = int(query.get("w", 120))
                h = int(query.get("h", 80))
            except ValueError:
                self._send_json(400, {"ok": False, "error": "bad crop args"})
                return
            frame_png = bridge.display_screenshot(display)
            frame = cv2.imdecode(np.frombuffer(frame_png, np.uint8), cv2.IMREAD_COLOR)
            if frame is None:
                self._send_json(503, {"ok": False, "error": "empty frame"})
                return
            patch = frame[y:y + h, x:x + w]
            if patch.size == 0:
                self._send_json(400, {"ok": False, "error": "crop out of frame"})
                return
            scores = []
            for scale in (0.9, 1.0, 1.1):
                scaled = patch if abs(scale - 1.0) < 1e-6 else cv2.resize(patch, None, fx=scale, fy=scale)
                if scaled.shape[0] > frame.shape[0] or scaled.shape[1] > frame.shape[1]:
                    continue
                res = cv2.matchTemplate(frame, scaled, cv2.TM_CCOEFF_NORMED)
                _, max_val, _, max_loc = cv2.minMaxLoc(res)
                scores.append((float(max_val), (int(max_loc[0]), int(max_loc[1])), scale))
            best = max(scores)
            ok = best[0] > 0.98 and abs(best[1][0] - x) <= 2 and abs(best[1][1] - y) <= 2
            self._send_json(200, {"ok": ok, "score": round(best[0], 4),
                                  "found": list(best[1]), "crop": [x, y, w, h],
                                  "scale": best[2]})
            return
        if route.path == "/debug_paths":
            import os as _os
            info = {"cwd": _os.getcwd(), "workspace": _workspace(),
                    "workspace_exists": _os.path.isdir(_workspace()),
                    "workspace_entries": [], "tasks_dir": None, "tasks_entries": []}
            try:
                info["workspace_entries"] = sorted(_os.listdir(_workspace()))[:20]
                cfg_dir = _os.path.join(_workspace(), "config")
                info["config_files"] = sorted(_os.listdir(cfg_dir))[:20] if _os.path.isdir(cfg_dir) else []
            except Exception as error:  # noqa: BLE001
                info["workspace_error"] = repr(error)
            try:
                import tasks as _tasks
                base = _os.path.dirname(getattr(_tasks, "__file__", "") or "")
                if not base:
                    paths = getattr(_tasks, "__path__", None)
                    if paths:
                        base = list(paths)[0]
                info["tasks_dir"] = base
                info["tasks_entries"] = sorted(_os.listdir(base))[:20]
            except Exception as error:  # noqa: BLE001
                info["tasks_error"] = repr(error)
            self._send_json(200, info)
            return
        if route.path == "/home/additional_translate":
            self._send_json(200, {"zh-CN": {}, "en-US": {}})
            return
        if route.path == "/debug_args":
            import traceback as _tb
            script_name = query.get("script", "oas1")
            task_name = query.get("task", "WantedQuests")
            info = {"script": script_name, "task": task_name}
            try:
                from .task_runner import prepare_workspace
                prepare_workspace()
                from module.config.config import Config
                cfg = Config(script_name)
                info["config_ok"] = True
                model = getattr(cfg, "model", None)
                info["model_type"] = type(model).__name__ if model is not None else None
                info["has_script_task"] = hasattr(model, "script_task")
                if hasattr(model, "script_task"):
                    result = model.script_task(task_name)
                    info["result_type"] = type(result).__name__
                    info["result_keys"] = list(result.keys())[:8] if hasattr(result, "keys") else None
                info["model_attrs"] = [a for a in dir(model) if not a.startswith("_")][:25]
                try:
                    from module.config.utils import filepath_config as _fpc, read_file as _rf
                    _path = _fpc(script_name)
                    _data = _rf(_path) or {}
                    info["config_path"] = str(_path)
                    info["config_top_keys"] = list(_data.keys())[:8]
                    _task = _data.get(task_name) or {}
                    info["task_keys"] = list(_task.keys())[:8] if hasattr(_task, "keys") else None
                    _group = (_task or {}).get("wanted_quests_config") if hasattr(_task, "get") else None
                    info["coop_value_in_file"] = (_group or {}).get("cooperation_only") if hasattr(_group, "get") else None
                except Exception as _probe_error:  # noqa: BLE001
                    info["config_error"] = repr(_probe_error)
            except Exception as error:  # noqa: BLE001
                info["error"] = repr(error)
                info["trace"] = _tb.format_exc().strip().splitlines()[-6:]
            self._send_json(200, info)
            return
        if route.path == "/debug_cfg":
            import os as _os
            script_name = query.get("script", "oas1")
            try:
                from .task_runner import prepare_workspace
                prepare_workspace()
                from module.config.utils import read_file, filepath_config
                info = {"cwd": _os.getcwd(), "ws": _workspace()}
                rel = read_file(filepath_config(script_name)) or {}
                abs_path = _os.path.join(_workspace(), "config", script_name + ".json")
                abs_data = read_file(abs_path) or {}
                info["rel_path"] = filepath_config(script_name)
                info["abs_path"] = abs_path
                info["rel_top"] = list(rel.keys())[:6]
                info["abs_top"] = list(abs_data.keys())[:6]
                for label, data in (("rel", rel), ("abs", abs_data)):
                    for task_key in ("WantedQuests", "wanted_quests"):
                        section = data.get(task_key) if hasattr(data, "get") else None
                        if isinstance(section, dict):
                            group = section.get("wanted_quests_config")
                            if isinstance(group, dict):
                                info[f"{label}:{task_key}:coop"] = group.get("cooperation_only")
                self._send_json(200, info)
            except Exception as error:  # noqa: BLE001
                self._send_json(200, {"error": repr(error)})
            return
        if route.path == "/hidden":
            action = query.get("action", "status")
            try:
                if action == "ensure":
                    payload = {"ok": bridge.hidden_ensure(), "status": bridge.hidden_status()}
                elif action == "create":
                    display = bridge.hidden_create(int(query.get("width", 1280)),
                                                   int(query.get("height", 720)))
                    payload = {"ok": display >= 0, "display": display,
                               "status": bridge.hidden_status()}
                elif action == "release":
                    payload = {"ok": bridge.hidden_release()}
                elif action == "prefer":
                    bridge.hidden_set_preferred(query.get("value", "1") not in ("0", "false"))
                    payload = {"ok": True, "preferred": bridge.hidden_preferred()}
                else:
                    payload = {"ok": bridge.hidden_ready(),
                               "display": bridge.hidden_display(),
                               "status": bridge.hidden_status()}
            except Exception as error:  # noqa: BLE001
                payload = {"ok": False, "error": repr(error)}
            self._send_json(200, payload)
            return
        if route.path == "/test":
            self._send(200, b"success", "text/plain")
            return
        if route.path == "/config_list":
            self._send_json(200, _config_list())
            return
        if route.path == "/config_new_name":
            self._send_json(200, _next_config_name())
            return
        if route.path == "/home/home_menu":
            self._send_json(200, {"Home": ["Scheduler", "Update"]})
            return
        if route.path == "/script_menu":
            self._send_json(200, _script_menu())
            return
        if route.path.endswith("/args") and route.path.count("/") == 3:
            # OASX: GET /<script>/<task>/args —— 用 OAS 自己的 Config 模型生成参数表
            parts = route.path.strip("/").split("/")
            script_name, task_name = parts[0], parts[1]
            try:
                from .task_runner import prepare_workspace
                prepare_workspace()
                payload = _task_args(script_name, task_name)
            except Exception as error:  # noqa: BLE001
                logger.exception(f'[mobile] task args failed: {error!r}')
                payload = {}
            self._send_json(200, payload)
            return
        if route.path == "/vd/frame":
            try:
                data = bridge.vdhost_screenshot()
            except Exception as error:  # noqa: BLE001
                logger.warning(f'[mobile] vdhost frame failed: {error!r}')
                data = b""
            if not data:
                self._send_json(503, {"ok": False, "error": "no frame from vdhost"})
                return
            self._send(200, data, "image/png")
            return
        if route.path == "/scheduler/status":
            from .scheduler import status as scheduler_status
            self._send_json(200, scheduler_status())
            return
        if route.path == "/task/status":
            from .task_runner import status as task_status
            self._send_json(200, task_status())
            return
        if route.path == "/core_import":
            try:
                from .core_import import run as run_core_import
                payload = run_core_import()
                self._send(200, payload.encode("utf-8"), "application/json")
            except Exception as error:  # noqa: BLE001
                self._send_json(500, {"ok": False, "error": str(error)})
            return
        if route.path == "/ocr_selftest":
            import numpy as np
            import cv2

            display = int(query.get("display", _ensure_display()))
            try:
                png = bridge.display_screenshot(display)
                frame = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
                frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                from ppocronnx.predict_system import TextSystem
                system = TextSystem()
                results = system.detect_and_ocr(frame)
                payload = {
                    "ok": True,
                    "display": display,
                    "count": len(results),
                    "texts": [{"text": r.ocr_text, "score": round(float(r.score), 3),
                               "box": [float(v) for v in np.asarray(r.box).reshape(-1)[:4]]}
                              for r in results[:20]],
                }
            except Exception as error:  # noqa: BLE001
                payload = {"ok": False, "error": repr(error)}
            self._send_json(200, payload)
            return
        if route.path == "/ocr_roi":
            import numpy as np
            import cv2

            display = int(query.get("display", _ensure_display()))
            x = int(query.get("x", 0)); y = int(query.get("y", 0))
            w = int(query.get("w", 200)); h = int(query.get("h", 80))
            try:
                png = bridge.display_screenshot(display)
                frame = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
                frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                roi = frame[y:y + h, x:x + w]
                from ppocronnx.predict_system import TextSystem, _recognize
                system = TextSystem()
                variants = {}
                for index, variant in enumerate(system._preprocess_variants(roi)):
                    res = _recognize(np.ascontiguousarray(variant))
                    variants[f"v{index}"] = [{"text": r.ocr_text, "score": round(float(r.score), 3)}
                                             for r in res[:4]]
                text, score = system.ocr_single_line(roi)
                payload = {"ok": True, "roi": [x, y, w, h],
                           "single_line": {"text": text, "score": round(float(score), 3)},
                           "variants": variants}
            except Exception as error:  # noqa: BLE001
                payload = {"ok": False, "error": repr(error)}
            self._send_json(200, payload)
            return
        if route.path == "/selftest":
            try:
                from .selftest import run as run_selftest
                payload = run_selftest()
            except Exception as error:  # noqa: BLE001
                payload = f'{{"ok": false, "error": {str(error)!r}}}'
            self._send(200, payload.encode("utf-8"), "application/json")
            return
        if route.path == "/state":
            self._send_json(200, _state_payload())
            return
        if route.path == "/screenshot.png":
            try:
                data = bridge.capture_png()
            except Exception as error:  # noqa: BLE001
                self._send_json(503, {"ok": False, "error": str(error)})
                return
            self._send(200, data, "image/png")
            return
        self._send_json(404, {"ok": False, "error": "not found"})

    def do_PUT(self) -> None:  # noqa: N802
        """两种 PUT：中文词库（忽略）与任务参数值（写进 config json）。"""
        route = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(route.query).items()}
        length = int(self.headers.get("Content-Length") or 0)
        body = b""
        if length:
            try:
                body = self.rfile.read(length)
            except OSError:
                body = b""

        parts = route.path.strip("/").split("/")
        # /<script>/<task>/<group>/<argument>/value
        if len(parts) == 5 and parts[4] == "value":
            script_name, task_name, group_name, argument = parts[0], parts[1], parts[2], parts[3]
            raw_value = query.get("value")
            if raw_value is None and body:
                raw_value = body.decode("utf-8", "replace").strip().strip('"')
            ok = _set_config_value(script_name, task_name, group_name, argument,
                                   raw_value, query.get("types", ""))
            self._send(200, b"true" if ok else b"false", "text/plain")
            return
        self._send(200, b"true", "text/plain")

    def do_POST(self) -> None:  # noqa: N802
        global VIRTUAL_DISPLAY_ID
        route = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(route.query).items()}
        blocked = _injection_blocked()
        try:
            if route.path == "/pause":
                bridge.set_paused(True)
                self._send_json(200, {"ok": True, "paused": True})
                return
            if route.path == "/resume":
                bridge.set_paused(False)
                self._send_json(200, {"ok": True, "paused": False})
                return
            if route.path in ("/tap", "/swipe") and blocked:
                self._send_json(200, blocked)
                return
            if route.path == "/target":
                package = query.get("package", "").strip()
                if not package:
                    self._send_json(400, {"ok": False, "error": "package required"})
                    return
                bridge.set_target_package(package)
                self._send_json(200, {"ok": True, "target": package})
                return
            if route.path == "/scheduler/start":
                from .scheduler import start as scheduler_start
                tasks = query.get("tasks", "")
                try:
                    interval = int(query.get("interval", 1800))
                except ValueError:
                    interval = 1800
                config_name = query.get("config", "oas1")
                result = scheduler_start(tasks, interval, config_name)
                self._send_json(200, result)
                return
            if route.path == "/scheduler/stop":
                from .scheduler import stop as scheduler_stop
                self._send_json(200, scheduler_stop())
                return
            if route.path == "/task/run":
                from .task_runner import run_task
                name = query.get("name", "")
                config_name = query.get("config", "oas1")
                if not name:
                    self._send_json(400, {"ok": False, "error": "name required"})
                    return
                do_login = query.get("login", "1") not in ("0", "false", "False")
                result = run_task(name, config_name, login=do_login)
                self._send_json(200, result)
                return
            if route.path == "/vd/create":
                width = int(query.get("width", 1280))
                height = int(query.get("height", 720))
                display = bridge.display_create(width, height)
                if display >= 0:
                    VIRTUAL_DISPLAY_ID = display
                self._send_json(200, {"ok": display >= 0, "display": display})
                return
            if route.path == "/vd/host":
                action = query.get("action", "status")
                try:
                    if action == "start":
                        display = bridge.vdhost_start(int(query.get("width", 1280)),
                                                      int(query.get("height", 720)))
                        payload = {"ok": display >= 0, "display": display,
                                   "status": bridge.vdhost_status()}
                    elif action == "stop":
                        payload = {"ok": bridge.vdhost_stop()}
                    else:
                        payload = {"ok": bridge.vdhost_ready(),
                                   "display": bridge.vdhost_display(),
                                   "status": bridge.vdhost_status()}
                except Exception as error:  # noqa: BLE001
                    payload = {"ok": False, "error": repr(error)}
                self._send_json(200, payload)
                return
            if route.path == "/vd/launch":
                display = int(query.get("display", VIRTUAL_DISPLAY_ID))
                package = query.get("package", "")
                ok = bridge.display_launch(package, display)
                self._send_json(200, {"ok": ok, "display": display, "package": package})
                return
            if route.path == "/vd/ensure":
                package = query.get("package", DEFAULT_TARGET_PACKAGE)
                width = int(query.get("width", 1280))
                height = int(query.get("height", 720))
                # 优先隐藏虚拟屏（主屏完全看不到）；没授权就先弹一次授权，最多等 10s
                try:
                    if not bridge.hidden_ready():
                        bridge.hidden_ensure()
                        for _ in range(20):
                            time.sleep(0.5)
                            if bridge.hidden_ready():
                                break
                    if bridge.hidden_ready():
                        hidden_id = bridge.hidden_display()
                        bridge.display_ensure_app(package, width, height)
                        VIRTUAL_DISPLAY_ID = hidden_id
                        logger.info(f'[mobile] using hidden display {hidden_id}')
                        self._send_json(200, {"ok": True, "display": hidden_id,
                                              "package": package, "hidden": True})
                        return
                except Exception as error:  # noqa: BLE001
                    logger.warning(f'[mobile] hidden display unavailable: {error!r}')
                display = bridge.display_ensure_app(package, width, height)
                if display >= 0:
                    VIRTUAL_DISPLAY_ID = display
                self._send_json(200, {"ok": display >= 0, "display": display,
                                      "package": package})
                return
            if route.path == "/vd/move":
                display = int(query.get("display", VIRTUAL_DISPLAY_ID))
                package = query.get("package", DEFAULT_TARGET_PACKAGE)
                ok = bridge.display_move_task(package, display)
                self._send_json(200, {"ok": ok, "display": display, "package": package})
                return
            if route.path == "/vd/tap":
                display = int(query.get("display", _ensure_display()))
                ok = bridge.display_tap(display, int(query["x"]), int(query["y"]))
                self._send_json(200, {"ok": ok, "display": display})
                return
            if route.path == "/vd/swipe":
                display = int(query.get("display", _ensure_display()))
                ok = bridge.display_swipe(display, int(query["x1"]), int(query["y1"]),
                                          int(query["x2"]), int(query["y2"]))
                self._send_json(200, {"ok": ok, "display": display})
                return
            if route.path == "/vd/release":
                ok = bridge.display_release()
                self._send_json(200, {"ok": ok})
                return
            if route.path == "/shizuku/request":
                ok = bridge.shizuku_request_permission()
                self._send_json(200, {"ok": ok, "status": bridge.shizuku_status()})
                return
            if route.path == "/tap":
                ok = bridge.tap(int(query["x"]), int(query["y"]))
                self._send_json(200, {"ok": ok})
                return
            if route.path == "/swipe":
                ok = bridge.swipe(int(query["x1"]), int(query["y1"]),
                                  int(query["x2"]), int(query["y2"]))
                self._send_json(200, {"ok": ok})
                return
        except KeyError as error:
            self._send_json(400, {"ok": False, "error": f"missing param: {error}"})
            return
        except Exception as error:  # noqa: BLE001
            self._send_json(500, {"ok": False, "error": str(error)})
            return
        self._send_json(404, {"ok": False, "error": "not found"})


def _serve_stdlib(port: int) -> None:
    httpd = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
    logger.info("stdlib server listening on 127.0.0.1:%s", port)
    httpd.serve_forever()


# ---------------------------------------------------------------- aiohttp 实现


def _serve_aiohttp(port: int) -> None:
    import asyncio

    from aiohttp import web

    async def health(request: web.Request) -> web.Response:
        payload = _health_payload()
        payload["server"] = "aiohttp"
        return web.json_response(payload)

    async def screenshot(request: web.Request) -> web.Response:
        loop = asyncio.get_running_loop()
        try:
            data = await loop.run_in_executor(None, bridge.capture_png)
        except Exception as error:  # noqa: BLE001
            return web.json_response({"ok": False, "error": str(error)}, status=503)
        return web.Response(body=data, content_type="image/png")

    async def tap(request: web.Request) -> web.Response:
        x = int(request.query["x"])
        y = int(request.query["y"])
        loop = asyncio.get_running_loop()
        return web.json_response({"ok": await loop.run_in_executor(None, bridge.tap, x, y)})

    async def swipe(request: web.Request) -> web.Response:
        args = (int(request.query["x1"]), int(request.query["y1"]),
                int(request.query["x2"]), int(request.query["y2"]))
        loop = asyncio.get_running_loop()
        return web.json_response(
            {"ok": await loop.run_in_executor(None, bridge.swipe, *args)})

    async def state(request: web.Request) -> web.Response:
        return web.json_response(_state_payload())

    async def target(request: web.Request) -> web.Response:
        package = request.query.get("package", "").strip()
        if not package:
            return web.json_response({"ok": False, "error": "package required"}, status=400)
        bridge.set_target_package(package)
        return web.json_response({"ok": True, "target": package})

    async def pause(request: web.Request) -> web.Response:
        bridge.set_paused(True)
        return web.json_response({"ok": True, "paused": True})

    async def resume(request: web.Request) -> web.Response:
        bridge.set_paused(False)
        return web.json_response({"ok": True, "paused": False})

    async def guarded_tap(request: web.Request) -> web.Response:
        blocked = _injection_blocked()
        if blocked:
            return web.json_response(blocked)
        return await tap(request)

    async def guarded_swipe(request: web.Request) -> web.Response:
        blocked = _injection_blocked()
        if blocked:
            return web.json_response(blocked)
        return await swipe(request)

    app = web.Application()
    app.add_routes([web.get("/health", health), web.get("/state", state),
                    web.get("/screenshot.png", screenshot),
                    web.post("/tap", guarded_tap), web.post("/swipe", guarded_swipe),
                    web.post("/pause", pause), web.post("/resume", resume),
                    web.post("/target", target)])

    async def run() -> None:
        runner = web.AppRunner(app)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", port).start()
        logger.info("aiohttp server listening on 127.0.0.1:%s", port)
        while True:
            await asyncio.sleep(3600)

    asyncio.run(run())


def start(port: int = DEFAULT_PORT) -> str:
    """供 Kotlin 调用：起后台线程跑服务，返回带实现的启动结果。"""
    logging.basicConfig(level=logging.INFO)
    try:
        import aiohttp  # noqa: F401
        impl = "aiohttp"
        target = _serve_aiohttp
    except Exception:  # noqa: BLE001 - 依赖没打进包时退回标准库
        impl = "stdlib"
        target = _serve_stdlib

    thread = threading.Thread(target=target, args=(int(port),),
                              name="oas-mobile-http", daemon=True)
    thread.start()
    message = f"started({impl}) on 127.0.0.1:{port}"
    logger.info(message)
    return message


def ping() -> str:
    """最小自检：Kotlin 侧可用它确认「Python 已跑起来」。"""
    return f"pong v{__version__} bridge={'ok' if bridge.available() else 'unavailable'}"
