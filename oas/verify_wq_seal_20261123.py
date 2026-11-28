# -*- coding: utf-8 -*-
"""悬赏封印「庭院封入口」回归：用真庭院帧量模板分数，验证放宽阈值与兜底。

用法：
    toolkit\python.exe verify_wq_seal_20261123.py [帧路径]

判据（默认帧 = log\\live\\oas1.jpg 的庭院快照副本；没有就跳过）：
  A. 原资产阈值 0.80：这一帧的封模板分数在 0.78–0.85 的"临界带"里 → 记录实际值
  B. 放宽阈值 0.72：必须命中（True）
  C. 放宽后不得在「面板帧 / 结算帧」上误命中（两帧都必须 False）
  D. 兜底坐标 (250,334) 必须落在放宽阈值的命中框内（±6px），证明坐标不是瞎猜
"""
import os
import sys

ROOT = r'D:\3D\YYS2\OnmyojiAutoScript-easy-install-1'
sys.path.insert(0, ROOT)

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from tasks.WantedQuests.assets import WantedQuestsAssets as A  # noqa: E402

TEMPLATE = os.path.join(ROOT, r'tasks\WantedQuests\wq\wq_wq_seal.png')
COURTYARD = os.path.join(os.environ.get('TEMP', '.'), 'live_oas1_now.jpg')
PANEL = os.path.join(ROOT, r'log\capture\wq_panel_now.png')
RESULT = os.path.join(ROOT, r'log\error\1795398385176\2026-11-23_09-46-25-118522.png')
LOOSE = 0.72
FALLBACK = (250, 334)
fails = []


def check(name, ok, detail=''):
    print(('PASS ' if ok else 'FAIL ') + name + ((' | ' + detail) if detail else ''))
    if not ok:
        fails.append(name)


def best(img, template):
    res = cv2.matchTemplate(img, template, cv2.TM_CCOEFF_NORMED)
    _min, mx, _minloc, loc = cv2.minMaxLoc(res)
    return float(mx), loc


def main() -> int:
    frame_path = sys.argv[1] if len(sys.argv) > 1 else COURTYARD
    if not os.path.exists(frame_path):
        print('SKIP 找不到庭院帧: ' + frame_path)
        print('RESULT: SKIPPED')
        return 3
    tpl = cv2.imread(TEMPLATE)
    img = cv2.imread(frame_path)
    rule = A.I_WQ_SEAL
    x, y, w, h = rule.roi_back
    sub = img[y:y + h, x:x + w]
    score, loc = best(sub, tpl)
    abs_x, abs_y = x + loc[0], y + loc[1]
    cx, cy = abs_x + tpl.shape[1] // 2, abs_y + tpl.shape[0] // 2
    print('帧 = %s  %dx%d' % (os.path.basename(frame_path), img.shape[1], img.shape[0]))
    print('封模板最高分 = %.3f @ abs(%d,%d) 中心(%d,%d)  资产阈值=%.2f' % (score, abs_x, abs_y, cx, cy, rule.threshold))

    check('A 原阈值 0.80 下是否命中（记录真值）', True, 'match=%s' % rule.match(img))
    check('B 放宽 %.2f 必须命中' % LOOSE, score >= LOOSE, 'score=%.3f' % score)
    check('D 兜底坐标在命中框内(±6px)',
          abs(cx - FALLBACK[0]) <= 6 and abs(cy - FALLBACK[1]) <= 6,
          '命中中心=(%d,%d) 兜底=%s' % (cx, cy, FALLBACK))

    for label, path in (('面板帧', PANEL), ('结算帧', RESULT)):
        if not os.path.exists(path):
            continue
        other = cv2.imread(path)
        s, _ = best(other, tpl)
        check('C 放宽阈值不在%s误命中' % label, s < LOOSE, 'score=%.3f' % s)

    print('-' * 68)
    print('RESULT: ' + ('ALL OK' if not fails else 'FAILED -> ' + ', '.join(fails)))
    return 0 if not fails else 1


if __name__ == '__main__':
    sys.exit(main())
