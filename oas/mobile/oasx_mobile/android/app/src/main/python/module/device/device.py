"""手机端 `module.device`（OAS 设备层的 Android 重实现）。

设计：
- 截图/点击/滑动 → 走 `oas_mobile.bridge`（Shizuku 虚拟屏：screencap -d / input -d）。
- App 生命周期 → 走 Shizuku shell 的 `am start` / `am force-stop` / `pidof`。
- 桌面端独有的东西（minitouch、scrcpy、窗口消息点击、登录弹窗、录像等）一律 no-op，
  但**保留同名方法**，让 OAS 的任务代码不用改。

坐标约定：OAS 的素材按 1280x720 制作，虚拟屏也建 1280x720，所以坐标直接透传。
"""

from __future__ import annotations

import os
import threading
import time

import numpy as np

from oas_mobile import bridge

from module.atom.ocr import RuleOcr
from module.logger import logger

# 与 OAS 桌面端保持同名常量
ORIENTATION_LANDSCAPE = "landscape"
ORIENTATION_PORTRAIT = "portrait"

# 系统弹窗（退出游戏确认）检测与关闭
O_EXIT_DIALOG = RuleOcr(
    roi=(300, 240, 700, 240), area=(300, 240, 700, 240),
    mode='Single', method='Default', keyword='', name='mobile_exit_dialog')
C_DIALOG_CANCEL = (800, 438)

TARGET_PACKAGE = "com.netease.onmyoji.wyzymnqsd_cps"


class Device:
    """OAS 设备层的手机实现。"""

    def __init__(self, config=None, *args, **kwargs) -> None:  # noqa: ARG002
        self.config = config
        self._image = None
        self._image_frame_id = 0
        self._lock = threading.Lock()
        self._display_id = -1
        self._target_package = TARGET_PACKAGE
        self._last_save = {}
        self.is_desktop = False

    # ---------------------------------------------------------------- 基础状态
    @property
    def image(self):
        """最近一帧（RGB ndarray）。OAS 的 appear/ocr 都读这个。"""
        return self._image

    @property
    def image_frame_id(self) -> int:
        return self._image_frame_id

    def get_orientation(self) -> str:
        return ORIENTATION_LANDSCAPE

    def check_screen_size_sample(self) -> bool:
        return True

    # ---------------------------------------------------------------- 截图
    _hidden_disabled = False

    def _ensure_display(self) -> int:
        """确保虚拟屏可用（overlay 屏会被系统销毁，重建后把游戏搬回来）。"""
        if self._display_id >= 0 and bridge.display_alive(self._display_id):
            return self._display_id
        # 优先用隐藏屏（MediaProjection，主屏完全看不到）；抓帧失败过就不再尝试
        try:
            if (not getattr(self, '_hidden_disabled', False)
                    and bridge.hidden_preferred() and bridge.hidden_ready()):
                hidden = bridge.hidden_display()
                bridge.display_ensure_app(self._target_package)
                if hidden >= 0:
                    self._display_id = hidden
                    logger.info(f"[mobile] hidden display ready: {hidden}")
                    return hidden
        except Exception as error:  # noqa: BLE001
            logger.warning(f"[mobile] hidden display failed: {error!r}")
        display = bridge.display_ensure_app(self._target_package)
        if display >= 0:
            self._display_id = display
            logger.info(f"[mobile] virtual display ready: {display}")
        else:
            logger.error("[mobile] ensure virtual display failed")
        return self._display_id

    def _dismiss_system_dialog(self) -> bool:
        """检测并关闭系统弹窗（退出游戏确认等）。返回是否关掉了一个弹窗。

        只在截图后按帧号间隔抽检，避免每次截图都跑 OCR。
        """
        if self._image is None:
            return False
        try:
            text = str(O_EXIT_DIALOG.ocr(self._image) or '')
        except Exception:  # noqa: BLE001
            return False
        if '退出游戏' not in text:
            return False
        logger.warning(f'[mobile] system dialog detected: {text!r}, tap cancel')
        display = self._ensure_display()
        # 「取消」按钮位置（实测 1280x720 在 ~ (800, 438)）
        if not bridge.display_tap(display, *C_DIALOG_CANCEL):
            logger.warning('[mobile] tap cancel failed')
        time.sleep(0.8)
        return True

    def screenshot(self):
        """从虚拟屏截一帧，转成 RGB ndarray 并递增帧号。"""
        # 首选无头宿主屏：帧由 shell 宿主进程提供，App 在后台也照样有画面
        try:
            if bridge.vdhost_ready():
                data = bridge.vdhost_screenshot()
                if data:
                    frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
                    if frame is not None:
                        frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                        with self._lock:
                            self._image = frame
                            self._image_frame_id += 1
                            frame_id = self._image_frame_id
                        if frame_id % 4 == 1 and self._dismiss_system_dialog():
                            return self.screenshot()
                        return frame
        except Exception as error:  # noqa: BLE001
            logger.debug(f'[mobile] vdhost capture failed: {error!r}')

        # 隐藏屏（MediaProjection）必须从 App 自己的 ImageReader 抓帧；
        # 这里绝不回退 screencap —— 对 MediaProjection 屏 screencap 只会得到空帧。
        try:
            if bridge.hidden_preferred() and bridge.hidden_ready():
                for attempt in range(10):
                    data = bridge.hidden_screenshot()
                    if data:
                        frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
                        if frame is not None:
                            frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                            with self._lock:
                                self._image = frame
                                self._image_frame_id += 1
                                frame_id = self._image_frame_id
                            if frame_id % 4 == 1 and self._dismiss_system_dialog():
                                return self.screenshot()
                            return frame
                    time.sleep(0.15 * (attempt + 1))
                # 隐藏屏抓不到帧：降级回 overlay 屏（screencap 可抓），保证任务继续
                logger.warning('[mobile] hidden display has no frames, fallback to overlay')
                bridge.hidden_disable()
                self._hidden_disabled = True
                self._display_id = -1
        except Exception as error:  # noqa: BLE001
            logger.warning(f'[mobile] hidden capture failed: {error!r}')
            self._hidden_disabled = True
            self._display_id = -1

        display = self._ensure_display()
        if display < 0:
            raise RuntimeError("virtual display unavailable")
        png = bridge.display_screenshot(display)
        if not png:
            raise RuntimeError(f"empty frame from display {display}")
        import cv2
        frame = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_UNCHANGED)
        if frame is None:
            raise RuntimeError("decode frame failed")
        if frame.ndim == 2:
            frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2RGB)
        elif frame.shape[2] == 4:
            frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2RGB)
        else:
            frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        with self._lock:
            self._image = frame
            self._image_frame_id += 1
            frame_id = self._image_frame_id
        # 抽检系统弹窗（每 4 帧一次；命中会关闭弹窗并重截一帧）
        if frame_id % 4 == 1 and self._dismiss_system_dialog():
            return self.screenshot()
        return frame

    def save_screenshot(self, genre="items", interval=None, to_base_folder=False) -> str:  # noqa: ARG002
        """把当前帧落盘到应用私有目录（OAS 的失败样本保存会用到）。"""
        if self._image is None:
            return ""
        now = time.time()
        if interval and genre in self._last_save and now - self._last_save[genre] < interval:
            return ""
        self._last_save[genre] = now
        folder = os.path.join(os.path.expanduser("~"), "OASMobile", genre)
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"{int(now)}_{self._image_frame_id}.png")
        import cv2
        cv2.imwrite(path, cv2.cvtColor(self._image, cv2.COLOR_RGB2BGR))
        return path

    def screenshot_interval_set(self, interval) -> None:  # noqa: ARG002
        """桌面端用于控制截图间隔；手机端由调度器控制，这里 no-op。"""

    def screenshot_nemu_ipc(self):
        return self.screenshot()

    def screenshot_window_background(self):
        return self.screenshot()

    # ---------------------------------------------------------------- 控制
    def click(self, x: int, y: int, control_check: bool = True, control_name: str = "Click") -> None:  # noqa: ARG002
        display = self._ensure_display()
        if not bridge.display_tap(display, int(x), int(y)):
            logger.warning(f"[mobile] tap failed at ({x}, {y})")

    def click_minitouch(self, x: int, y: int) -> None:
        self.click(x, y)

    def click_window_message(self, x: int, y: int) -> None:
        self.click(x, y)

    def long_click(self, x: int, y: int, duration=(0.5, 2), control_name: str = "LongClick") -> None:  # noqa: ARG002
        seconds = duration[0] if isinstance(duration, (tuple, list)) else float(duration)
        display = self._ensure_display()
        # 虚拟屏没有长按原语 → 用 300ms 的 swipe（同点）模拟
        bridge.display_swipe(display, int(x), int(y), int(x), int(y),
                             max(300, int(seconds * 1000)))

    def swipe(self, p1, p2, duration=(0.1, 0.2), control_name: str = "SWIPE",  # noqa: ARG002
              distance_check: bool = True) -> None:  # noqa: ARG002
        seconds = duration[0] if isinstance(duration, (tuple, list)) else float(duration)
        display = self._ensure_display()
        bridge.display_swipe(display, int(p1[0]), int(p1[1]), int(p2[0]), int(p2[1]),
                             max(120, int(seconds * 1000)))

    def swipe_vector(self, vector, box=None, random_range=None, padding=15,
                     duration=(0.1, 0.2), **kwargs) -> None:  # noqa: ARG002
        """把 (x, y) 向量换算成两点滑动。"""
        box = box or (0, 0, 1280, 720)
        cx = (box[0] + box[2]) // 2
        cy = (box[1] + box[3]) // 2
        self.swipe((cx, cy), (cx + int(vector[0]), cy + int(vector[1])), duration=duration)

    def swipe_adb(self, p1, p2, duration=(0.1, 0.2), **kwargs) -> None:  # noqa: ARG002
        self.swipe(p1, p2, duration=duration)

    def drag(self, p1, p2, **kwargs) -> None:  # noqa: ARG002
        self.swipe(p1, p2)

    def multi_click(self, button, n, interval=(0.1, 0.2)) -> None:  # noqa: ARG002
        for _ in range(int(n)):
            self.click(button[0] if isinstance(button, (tuple, list)) else button)

    # ---------------------------------------------------------------- App 生命周期
    def adb_shell(self, command, **kwargs):  # noqa: ARG002
        """走 Shizuku 的 shell 通道（支持 str 或 list）。"""
        from oas_mobile.shizuku_exec import exec_shell
        return exec_shell(command)

    def app_is_running(self) -> bool:
        from oas_mobile.shizuku_exec import exec_shell
        out = exec_shell(f"pidof {self._target_package} || true").strip()
        return bool(out)

    def app_start(self) -> None:
        self._display_id = bridge.display_ensure_app(self._target_package)
        logger.info(f"[mobile] app_start -> display {self._display_id}")

    def app_stop(self) -> None:
        from oas_mobile.shizuku_exec import exec_shell
        exec_shell(f"am force-stop {self._target_package}")
        logger.info("[mobile] app stopped")

    def app_lost_login(self) -> bool:
        """手机端不做登录态判定（由任务自己的页面识别兜底）。"""
        return False

    def find_desktop_login_popup(self):  # noqa: D401
        return None

    def desktop_confirm_login_popup(self) -> None:
        return None

    def desktop_mark_logged_in(self) -> None:
        return None

    def desktop_stop_client(self) -> None:
        self.app_stop()

    # ---------------------------------------------------------------- 反检测 / 录像 no-op
    def click_record_add(self, button) -> None:  # noqa: ARG002
        return None

    def click_record_clear(self) -> None:
        return None

    def click_record_remove(self, button) -> None:  # noqa: ARG002
        return None

    def click_record_remove_rule(self, rule) -> None:  # noqa: ARG002
        return None

    def click_record_check(self) -> bool:
        return True  # 手机端不做反检测，永远「通过」

    @property
    def detect_record(self) -> dict:
        return {}

    def stuck_record_add(self, button) -> None:  # noqa: ARG002
        return None

    def stuck_record_clear(self) -> None:
        return None

    def uninstall_minicap(self) -> None:
        return None

    def draw_adb(self, image=None, **kwargs):  # noqa: ARG002
        return image

    # ---------------------------------------------------------------- 兼容入口
    def handle_control_check(self, button) -> None:  # noqa: ARG002
        return None

    @property
    def click_methods(self):
        return {"mobile_vd": self.click}

    @property
    def long_click_methods(self):
        return {"mobile_vd": self.long_click}
