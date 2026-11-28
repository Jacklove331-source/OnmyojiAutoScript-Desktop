"""阶段三预热：在 APK 里自检图像栈（numpy / cv2）是否真的可用。

这是把 OAS 的识别代码搬进手机前的硬前提：OAS 的 appear/OCR 全靠 numpy + cv2。
本模块被 Kotlin 通过 `/selftest` 调用，返回 JSON 字符串。
"""

from __future__ import annotations

import json


def run() -> str:
    result = {"ok": False, "python": None, "numpy": None, "cv2": None, "checks": {}}
    try:
        import sys
        result["python"] = sys.version.split()[0]
    except Exception as error:  # noqa: BLE001
        result["checks"]["python"] = f"error: {error!r}"

    try:
        import numpy as np
        result["numpy"] = np.__version__
        result["checks"]["numpy"] = "import ok"
    except Exception as error:  # noqa: BLE001
        result["checks"]["numpy"] = f"error: {error!r}"
        return json.dumps(result, ensure_ascii=False)

    try:
        import cv2
        result["cv2"] = cv2.__version__
    except Exception as error:  # noqa: BLE001
        result["checks"]["cv2"] = f"error: {error!r}"
        return json.dumps(result, ensure_ascii=False)

    import numpy as np
    import cv2

    try:
        # 1) resize / cvtColor
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        frame[:] = (30, 60, 90)
        small = cv2.resize(frame, (640, 360))
        gray = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)
        result["checks"]["resize_cvtColor"] = f"{small.shape} {gray.shape}"

        # 2) 模板匹配（OAS 识图核心）
        template = np.zeros((40, 40, 3), dtype=np.uint8)
        template[:] = (200, 10, 10)
        frame[100:140, 200:240] = template
        match = cv2.matchTemplate(frame, template, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(match)
        result["checks"]["matchTemplate"] = f"score={max_val:.4f} loc={max_loc}"

        # 3) PNG 编解码（截图链路）
        ok, encoded = cv2.imencode(".png", frame)
        decoded = cv2.imdecode(encoded, cv2.IMREAD_COLOR) if ok else None
        result["checks"]["png_codec"] = f"encoded={len(encoded) if ok else 0} decoded={None if decoded is None else decoded.shape}"

        result["ok"] = bool(max_val > 0.99 and ok and decoded is not None)
    except Exception as error:  # noqa: BLE001
        result["checks"]["runtime"] = f"error: {error!r}"

    return json.dumps(result, ensure_ascii=False)
