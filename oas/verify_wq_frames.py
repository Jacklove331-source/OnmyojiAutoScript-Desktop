# -*- coding: utf-8 -*-
"""悬赏封印「面板判据」离线回归：用真实游戏帧跑真规则，不碰设备。

用法：
    toolkit\python.exe verify_wq_frames.py [png ...]
    不带参数时用默认两帧：
      正例 log\capture\wq_panel_now.png                     （真·悬赏封印面板，2026-11-01）
      负例 log\error\1795346134679\2026-11-22_19-15-34-582504.png（2026-11-22 19:15 WQ 失败现场）

判定：
    正例帧：OLD 与 NEW 都必须 True，且能读到 >=1 张任务卡（卡片扫描区没漂）
    负例帧：OLD 可以为 True（旧代码的误命中），NEW 必须 False（收紧后不再误判）
"""
import io
import os
import re
import sys

ROOT = r'D:\3D\YYS2\OnmyojiAutoScript-easy-install-1'
sys.path.insert(0, ROOT)

POS = os.path.join(ROOT, r'log\capture\wq_panel_now.png')
NEG = os.path.join(ROOT, r'log\error\1795346134679\2026-11-22_19-15-34-582504.png')

import cv2  # noqa: E402

from tasks.WantedQuests.ui_wq_v2 import (  # noqa: E402
    O_WQ_INVITE_SCAN, O_WQ_PANEL_SCAN, O_WQ_PANEL_TITLE, O_WQ_PROGRESS_SCAN, O_WQ_REFRESH,
)

OLD_KEYS = ('悬赏封印', '下次刷新', '击败', '剩余')   # 收紧前
NEW_KEYS = ('悬赏封印', '下次刷新')                   # 收紧后（= 现在源码里的）
PROGRESS_RE = re.compile(r'(\d+)\s*[/7]\s*(\d+)')


def joined_ocr(rule, image):
    try:
        items = rule.detect_and_ocr(image) or []
    except Exception as error:  # noqa: BLE001
        print(f'   [warn] {rule.name} 扫描失败: {error!r}')
        return ''
    return ''.join(''.join(str(getattr(i, 'ocr_text', '') or '').split()) for i in items)


def cards_on(image):
    """卡片扫描区里能读到的进度 a/b 条数（近似 wq2_cards 的产出数量）。"""
    try:
        items = O_WQ_PANEL_SCAN.detect_and_ocr(image) or []
    except Exception as error:  # noqa: BLE001
        print(f'   [warn] panel scan 失败: {error!r}')
        return 0, []
    texts = []
    count = 0
    for item in items:
        raw = str(getattr(item, 'ocr_text', '') or '').strip()
        if not raw:
            continue
        texts.append(raw)
        value = raw.replace('V', '0').replace('O', '0').replace('l', '1').replace('／', '/').replace(' ', '')
        if PROGRESS_RE.search(value):
            count += 1
            continue
        digits = re.sub(r'\D', '', value)
        if len(digits) == 2:
            count += 1
    return count, texts


def probe(path, label, expect_new):
    print('=' * 78)
    print(f'{label}: {path}')
    if not os.path.exists(path):
        print('   SKIP 文件不存在')
        return None
    image = cv2.imread(path)
    if image is None:
        print('   FAIL 读不出图像')
        return False
    print(f'   frame={image.shape[1]}x{image.shape[0]}')
    title = str(O_WQ_PANEL_TITLE.ocr(image) or '')
    refresh = str(O_WQ_REFRESH.ocr(image) or '')
    wide = joined_ocr(O_WQ_INVITE_SCAN, image)
    blob = ''.join([title, refresh, wide])
    old_hit = [k for k in OLD_KEYS if k in blob]
    new_hit = [k for k in NEW_KEYS if k in blob]
    cards, texts = cards_on(image)
    print(f'   旧关键字命中={old_hit or "无"}')
    print(f'   新关键字命中={new_hit or "无"}')
    print(f'   卡片区进度条数={cards}  文本样本={texts[:6]}')
    ok = (bool(new_hit) == expect_new)
    print(('   PASS ' if ok else '   FAIL ') + f'期望 新判据={expect_new}，实际={bool(new_hit)}')
    if expect_new and cards < 1:
        print('   FAIL 正例帧却一张卡都没读到（卡片扫描区可能已经漂了）')
        ok = False
    return ok


def main() -> int:
    args = sys.argv[1:]
    results = []
    if args:
        for path in args:
            results.append(probe(path, '自定义帧', True))
    else:
        results.append(probe(POS, '正例（真面板）', True))
        results.append(probe(NEG, '负例（今日 WQ 失败现场）', False))
    print('-' * 78)
    if any(r is False for r in results):
        print('RESULT: FAILED')
        return 1
    print('RESULT: ALL OK')
    return 0


if __name__ == '__main__':
    sys.exit(main())
