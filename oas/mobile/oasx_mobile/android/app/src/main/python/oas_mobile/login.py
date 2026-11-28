"""手机端登录流程（用全屏 OCR + 虚拟屏点击，不依赖 OAS 的登录 ROI）。

为什么不用 OAS 自带的 `tasks.Restart.login`：它的 ROI 是按 PC 端游戏版本标定的，
当前版本登录页的「进入游戏」位置/字号已经不同（实测 ROI 只截到「游戏」两个字）。
这里用「全屏 OCR 找按钮文案 → 点它的中心」的方式登录，与分辨率/版本无关。
"""

from __future__ import annotations

import time

import numpy as np

from module.logger import logger

from oas_mobile import bridge

# 出现就点 / 出现就认为已进游戏
CLICK_TEXTS = ("进入游戏", "开始游戏", "点击屏幕", "进入")
HOME_TEXTS = ("探索", "町中", "庭院")
LOGGED_IN_MARKERS = ("探索", "町中")
# 更强的一组「已在游戏内」标志：覆盖悬赏封印/好友邀请等面板（实测这些界面 OCR 能读到）
INGAME_MARKERS = LOGGED_IN_MARKERS + (
    "悬赏封印", "一键追踪", "取消", "邀请", "推荐阴阳师", "跨区", "好友",
    "式神录", "阴阳术", "御魂", "结界", "商店", "町", "庭院",
)

# 被自动化的目标 App
TARGET_PACKAGE = "com.netease.onmyoji.wyzymnqsd_cps"


def _frame_png(display: int) -> bytes:
    return bridge.display_screenshot(display)


def _frame(display: int):
    import cv2
    from oas_mobile import bridge

    png = bridge.display_screenshot(display)
    if not png:
        return None
    frame = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    if frame is None:
        return None
    return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)


def _tap_box(display: int, box) -> None:
    from oas_mobile import bridge

    arr = np.asarray(box)
    xs, ys = arr[:, 0], arr[:, 1]
    cx = int((xs.min() + xs.max()) / 2)
    cy = int((ys.min() + ys.max()) / 2)
    logger.info(f"[mobile] tap '{cx},{cy}'")
    bridge.display_tap(display, cx, cy)


def ensure_logged_in(display: int, timeout: float = 240.0) -> bool:
    """尽力把游戏推进到主界面；返回是否成功（找不到按钮就返回 False）。"""
    from ppocronnx.predict_system import TextSystem

    system = TextSystem()
    deadline = time.time() + timeout
    taps = 0
    idle = 0
    while time.time() < deadline:
        frame = _frame(display)
        if frame is None:
            time.sleep(1.0)
            continue
        try:
            results = system.detect_and_ocr(frame)
        except Exception as error:  # noqa: BLE001
            logger.warning(f"[mobile] ocr failed: {error!r}")
            results = []
        texts = [r.ocr_text for r in results]
        logger.info(f"[mobile] screen texts: {texts[:6]}")

        # 已在游戏内的判定（面板/按钮文案；登录页不会出现这些词）
        joined = "".join(texts)
        if any(marker in joined for marker in INGAME_MARKERS):
            logger.info(f"[mobile] in-game detected via text: {joined[:24]}")
            return True

        # 1) 主界面判定：模板匹配「探索」（比 OCR 关键字可靠得多）
        try:
            from oas_mobile import matcher

            png = _frame_png(display)
            home = matcher.match("home_explore.png", png)
            if home.get("ok") and home.get("score", 0) >= 0.80:
                logger.info(f"[mobile] home detected (score={home['score']})")
                return True
            idle = 0

            # 2) 登录页：模板匹配「进入游戏」，阈值收紧到 0.85 防误点
            enter = matcher.match("login_enter_game.png", png)
            if enter.get("ok") and enter.get("score", 0) >= 0.85:
                lx, ly = enter["loc"]
                tw, th = enter.get("template") or (0, 0)
                cx, cy = int(lx + tw / 2), int(ly + th / 2)
                logger.info(f"[mobile] tap enter-game score={enter['score']} at {cx},{cy}")
                bridge.display_tap(display, cx, cy)
                taps += 1
                if taps > 6:
                    logger.warning("[mobile] too many enter-game taps, giving up")
                    return False
                time.sleep(6.0)
                continue
        except Exception as error:  # noqa: BLE001
            logger.warning(f"[mobile] template match failed: {error!r}")

        # 3) 脱困：既不认主界面也不是登录页 → 先按返回，多次无效就重开游戏
        idle += 1
        if idle % 3 == 0:
            logger.info(f"[mobile] lost screen, press BACK (idle={idle})")
            from oas_mobile.shizuku_exec import exec_shell
            exec_shell("input keyevent 4")
        if idle >= 9:
            logger.warning("[mobile] still lost, restart game")
            from oas_mobile.shizuku_exec import exec_shell
            exec_shell(f"am force-stop {TARGET_PACKAGE}")
            time.sleep(2)
            bridge.display_ensure_app(TARGET_PACKAGE)
            idle = 0
        time.sleep(2.0)
        continue

        clicked = False
        for item in results:
            for keyword in CLICK_TEXTS:
                if keyword in item.ocr_text:
                    _tap_box(display, item.box)
                    clicked = True
                    break
            if clicked:
                break
        time.sleep(4.0 if clicked else 2.0)
    logger.warning("[mobile] ensure_logged_in timeout")
    return False
