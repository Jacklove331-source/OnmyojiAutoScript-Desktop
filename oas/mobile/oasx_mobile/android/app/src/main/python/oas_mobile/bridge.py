"""Kotlin 执行层桥接：截图 / 点击 / 滑动。

在真机上由 Chaquopy 的 `java` 模块直接调用 `com.oas.oasx.OasAccessibilityService`
的静态方法；在桌面端（开发机无 Android）导入本模块会走 fallback，返回明确的不可用错误，
避免把桌面环境的结果当成真机结果。
"""

from __future__ import annotations

import time

_JAVA_IMPORT_ERROR = None
_SERVICE = None

try:  # 只有在 Android(Chaquopy) 里才存在 java 模块
    from java import jclass  # type: ignore

    _SERVICE = jclass("com.oas.oasx.OasAccessibilityService")
except Exception as error:  # noqa: BLE001 - 桌面环境预期会失败
    _JAVA_IMPORT_ERROR = error
    _SERVICE = None


def available() -> bool:
    """执行层是否可用（Android + 无障碍服务已连接）。"""
    if _SERVICE is None:
        return False
    try:
        return bool(_SERVICE.isServiceReady())
    except Exception:  # noqa: BLE001
        return False


def unavailable_reason() -> str:
    if _SERVICE is None:
        return f"not on Android/Chaquopy: {_JAVA_IMPORT_ERROR!r}"
    return "accessibility service not connected (user must enable it in system settings)"


def capture_png() -> bytes:
    """截取当前屏幕，返回 PNG 字节。失败抛 RuntimeError 并说明原因。"""
    if _SERVICE is None:
        raise RuntimeError(f"screenshot unavailable: {unavailable_reason()}")
    data = _SERVICE.capturePng()
    if data is None:
        raise RuntimeError(f"screenshot failed: {unavailable_reason()}")
    return bytes(data)


def tap(x: int, y: int, duration_ms: int = 60) -> bool:
    if _SERVICE is None:
        raise RuntimeError(f"tap unavailable: {unavailable_reason()}")
    return bool(_SERVICE.tap(int(x), int(y), int(duration_ms)))


def swipe(x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> bool:
    if _SERVICE is None:
        raise RuntimeError(f"swipe unavailable: {unavailable_reason()}")
    return bool(_SERVICE.swipe(int(x1), int(y1), int(x2), int(y2), int(duration_ms)))


# ---------------------------------------------------------------- 后台运行相关

try:  # 前台服务类（Chaquopy 里可用；桌面环境为 None）
    _FOREGROUND_SERVICE = jclass("com.oas.oasx.OasForegroundService")
except Exception:  # noqa: BLE001
    _FOREGROUND_SERVICE = None


def foreground_package() -> str:
    """当前前台应用包名（无障碍事件更新）。"""
    if _SERVICE is None:
        return ""
    try:
        return str(_SERVICE.currentForegroundPackage())
    except Exception:  # noqa: BLE001
        try:
            return str(_SERVICE.foregroundPackage)
        except Exception:  # noqa: BLE001
            return ""


def set_target_package(package: str) -> None:
    """设置目标游戏包名（默认阴阳师），用于判断「游戏是否在前台」。"""
    if _SERVICE is None:
        return
    try:
        _SERVICE.setTargetPackage(package)
    except Exception:  # noqa: BLE001
        pass


def is_target_foreground() -> bool:
    """目标游戏是否在前台——后台运行时用它决定能不能注入手势。"""
    if _SERVICE is None:
        return False
    try:
        return bool(_SERVICE.isTargetForeground())
    except Exception:  # noqa: BLE001
        return False


def service_running() -> bool:
    """前台服务（承载 Python 与任务循环）是否在跑。"""
    if _FOREGROUND_SERVICE is None:
        return False
    try:
        return bool(_FOREGROUND_SERVICE.isRunning())
    except Exception:  # noqa: BLE001
        return False


def paused() -> bool:
    if _FOREGROUND_SERVICE is None:
        return False
    try:
        return bool(_FOREGROUND_SERVICE.getPaused())
    except Exception:  # noqa: BLE001
        try:
            return bool(_FOREGROUND_SERVICE.paused)
        except Exception:  # noqa: BLE001
            return False


def set_paused(value: bool) -> bool:
    if _FOREGROUND_SERVICE is None:
        return False
    try:
        _FOREGROUND_SERVICE.updatePaused(bool(value))
        return True
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- Shizuku 虚拟屏（后台挂机）

try:  # Shizuku shell 通道（需要用户在 App 里授权）
    _SHIZUKU = jclass("com.oas.oasx.shizuku.ShizukuShell")
except Exception:  # noqa: BLE001
    _SHIZUKU = None


def shizuku_available() -> bool:
    if _SHIZUKU is None:
        return False
    try:
        return bool(_SHIZUKU.hasPermission())
    except Exception:  # noqa: BLE001
        return False


def shizuku_status() -> str:
    if _SHIZUKU is None:
        return "not on Android"
    try:
        return str(_SHIZUKU.status())
    except Exception as error:  # noqa: BLE001
        return f"error: {error!r}"


def shizuku_request_permission() -> bool:
    if _SHIZUKU is None:
        return False
    try:
        _SHIZUKU.requestPermission(10086)
        return True
    except Exception:  # noqa: BLE001
        return False


def display_create(width: int = 1280, height: int = 720, dpi: int = 240) -> int:
    """建虚拟屏，返回 displayId；失败 -1。"""
    if _SHIZUKU is None:
        return -1
    try:
        return int(_SHIZUKU.createOverlayDisplay(int(width), int(height), int(dpi)))
    except Exception:  # noqa: BLE001
        return -1


def display_launch(package: str, display_id: int) -> bool:
    if _SHIZUKU is None:
        return False
    try:
        return bool(_SHIZUKU.launchOnDisplay(package, int(display_id)))
    except Exception:  # noqa: BLE001
        return False


def display_screenshot(display_id: int) -> bytes:
    if _SHIZUKU is None:
        raise RuntimeError("shizuku not available")
    data = _SHIZUKU.screenshot(int(display_id))
    return bytes(data) if data is not None else b""


def display_tap(display_id: int, x: int, y: int) -> bool:
    if _SHIZUKU is None:
        return False
    try:
        return bool(_SHIZUKU.tap(int(display_id), int(x), int(y)))
    except Exception:  # noqa: BLE001
        return False


def display_swipe(display_id: int, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> bool:
    if _SHIZUKU is None:
        return False
    try:
        return bool(_SHIZUKU.swipe(int(display_id), int(x1), int(y1), int(x2), int(y2), int(duration_ms)))
    except Exception:  # noqa: BLE001
        return False


def display_ensure_app(package: str, width: int = 1280, height: int = 720) -> int:
    """确保目标 App 跑在虚拟屏上（建屏→启动→搬到虚拟屏），返回 displayId；失败 -1。"""
    if _SHIZUKU is None:
        return -1
    try:
        # 优先隐藏屏（用户完全看不见）：已建好就把游戏搬过去；被禁用则跳过
        hidden = hidden_display() if hidden_preferred() else -1
        if hidden >= 0:
            display_launch(package, hidden)
            display_move_task(package, hidden)
            return hidden
        return int(_SHIZUKU.ensureAppOnVirtualDisplay(package, int(width), int(height)))
    except Exception:  # noqa: BLE001
        return -1


def display_move_task(package: str, display_id: int) -> bool:
    if _SHIZUKU is None:
        return False
    try:
        return bool(_SHIZUKU.moveTaskToDisplay(package, int(display_id)))
    except Exception:  # noqa: BLE001
        return False


def display_release() -> bool:
    if _SHIZUKU is None:
        return False
    try:
        return bool(_SHIZUKU.releaseOverlayDisplays())
    except Exception:  # noqa: BLE001
        return False


def display_alive(display_id: int) -> bool:
    # 隐藏屏（MediaProjection）由 App 自己持有，用 hidden_ready 判断
    try:
        if hidden_display() == int(display_id) and hidden_ready():
            return True
    except Exception:  # noqa: BLE001
        pass
    if _SHIZUKU is None:
        return False
    try:
        return bool(_SHIZUKU.isDisplayAlive(int(display_id)))
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- 隐藏虚拟屏（MediaProjection）

try:  # 只有 Android(Chaquopy) 里存在
    _HIDDEN = jclass("com.oas.oasx.HiddenDisplayBridge")
except Exception:  # noqa: BLE001
    _HIDDEN = None


# 是否优先使用隐藏屏（默认关闭：overlay 路径已验证可用）
_HIDDEN_PREFERRED = False


def hidden_set_preferred(value: bool) -> None:
    global _HIDDEN_PREFERRED
    _HIDDEN_PREFERRED = bool(value)


def hidden_preferred() -> bool:
    return bool(_HIDDEN_PREFERRED and not _HIDDEN_DISABLED)


_HIDDEN_DISABLED = False


def hidden_disable() -> None:
    """隐藏屏抓不到帧时由设备层调用：之后不再优先使用它。"""
    global _HIDDEN_DISABLED
    _HIDDEN_DISABLED = True


def hidden_disabled() -> bool:
    return bool(_HIDDEN_DISABLED)


# ---------------------------------------------------------------- 无头虚拟屏宿主（shell app_process）
try:
    _VDHOST = jclass("com.oas.oasx.VdHostBridge")
except Exception:  # noqa: BLE001
    _VDHOST = None


def vdhost_start(width: int = 1280, height: int = 720, dpi: int = 240) -> int:
    """用 Shizuku 起 shell 侧 app_process 宿主，返回 displayId（-1 失败）。

    这块屏的 owner 是 shell 进程，应用切后台不影响它，主屏也看不到。
    """
    if _VDHOST is None:
        return -1
    try:
        return int(_VDHOST.start(int(width), int(height), int(dpi)))
    except Exception:  # noqa: BLE001
        return -1


def vdhost_display() -> int:
    if _VDHOST is None:
        return -1
    try:
        return int(_VDHOST.displayId())
    except Exception:  # noqa: BLE001
        return -1


def vdhost_ready() -> bool:
    if _VDHOST is None:
        return False
    try:
        return bool(_VDHOST.ready())
    except Exception:  # noqa: BLE001
        return False


def vdhost_status() -> str:
    if _VDHOST is None:
        return "not on Android"
    try:
        return str(_VDHOST.status())
    except Exception as error:  # noqa: BLE001
        return f"error: {error!r}"


def vdhost_screenshot() -> bytes:
    """从宿主帧服务取一帧 PNG（真后台 + 主屏不可见）。"""
    if _VDHOST is None:
        return b""
    try:
        data = _VDHOST.capturePng()
        if data is None:
            return b""
        return bytes(data)
    except Exception:  # noqa: BLE001
        return b""


def vdhost_stop() -> bool:
    if _VDHOST is None:
        return False
    try:
        return bool(_VDHOST.stop())
    except Exception:  # noqa: BLE001
        return False


def hidden_status() -> str:
    if _HIDDEN is None:
        return "not on Android"
    try:
        return str(_HIDDEN.status())
    except Exception as error:  # noqa: BLE001
        return f"error: {error!r}"


def hidden_ensure() -> bool:
    """请求录屏授权（首次会弹系统窗，用户点一次即可）。"""
    if _HIDDEN is None:
        return False
    try:
        return bool(_HIDDEN.ensure())
    except Exception:  # noqa: BLE001
        return False


def hidden_create(width: int = 1280, height: int = 720, dpi: int = 240) -> int:
    """建隐藏屏并返回 displayId（-1 表示还没授权/创建失败）。"""
    if _HIDDEN is None:
        return -1
    try:
        return int(_HIDDEN.create(int(width), int(height), int(dpi)))
    except Exception:  # noqa: BLE001
        return -1


def hidden_display() -> int:
    if _HIDDEN is None:
        return -1
    try:
        return int(_HIDDEN.displayId())
    except Exception:  # noqa: BLE001
        return -1


def hidden_ready() -> bool:
    if _HIDDEN is None:
        return False
    try:
        return bool(_HIDDEN.ready())
    except Exception:  # noqa: BLE001
        return False


def hidden_screenshot() -> bytes:
    """从隐藏屏的 ImageReader 抓一帧 PNG（MediaProjection 屏不能用 screencap -d）。"""
    if _HIDDEN is None:
        return b""
    try:
        data = _HIDDEN.capturePng()
        if data is None:
            return b""
        return bytes(data)
    except Exception:  # noqa: BLE001
        return b""


def hidden_release() -> bool:
    if _HIDDEN is None:
        return False
    try:
        return bool(_HIDDEN.release())
    except Exception:  # noqa: BLE001
        return False


def wait_ready(timeout_s: float = 30.0) -> bool:
    """等服务连接（用户开无障碍后通常几秒内就绪）。"""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if available():
            return True
        time.sleep(0.5)
    return available()
