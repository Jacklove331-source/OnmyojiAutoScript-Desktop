# -*- coding: utf-8 -*-
"""悬赏封印「任务卡解析」离线回归：解析器单测 + 真面板帧跑真代码。

用法：
    toolkit\python.exe verify_wq_cards_20261123.py

判据：
  A. _norm_progress 单测：真进度串必须解出 (a,b)；卡片标题/式神名必须 (None,None)
  B. 真面板帧 log\\capture\\wq_panel_now.png 上跑 wq2_cards()：
     必须读到 4 张卡、每张都有名字、进度是 0/3 0/6 0/3 0/12
  C. 同一帧用「旧兜底逻辑」重算，必须能复现出假卡（证明这次改的是真问题）
"""
import io
import re
import os
import sys
import types

ROOT = r'D:\3D\YYS2\OnmyojiAutoScript-easy-install-1'
sys.path.insert(0, ROOT)

import cv2  # noqa: E402

from tasks.WantedQuests.ui_wq_v2 import (  # noqa: E402
    O_WQ_PANEL_SCAN, WantedQuestsUiV2, wq2_normalize,
)

FRAME = os.path.join(ROOT, r'log\capture\wq_panel_now.png')
fails = []


def check(name, ok, detail=''):
    print(('PASS ' if ok else 'FAIL ') + name + ((' | ' + detail) if detail else ''))
    if not ok:
        fails.append(name)


# ---------------------------------------------------------------- A
CASES = [
    ('0/3', (0, 3)), ('2/12', (2, 12)), ('V/12', (0, 12)), ('O/6', (0, 6)),
    ('0／12', (0, 12)), ('03', (0, 3)), ('12', (1, 2)),
    ('击败12个河童', (None, None)), ('击败3个骨女', (None, None)),
    ('击败6个吸血鬼', (None, None)), ('灯笼鬼', (None, None)),
    ('食材采集', (None, None)),
]
for raw, expect in CASES:
    got = WantedQuestsUiV2._norm_progress(raw)
    check('A _norm_progress(%r)' % raw, got == expect, f'期望{expect} 实际{got}')


# ---------------------------------------------------------------- B
class _Fake(WantedQuestsUiV2):
    def __init__(self, image):
        self.device = types.SimpleNamespace(image=image)
        self.interval_timer = {}


def cards_of(image):
    return _Fake(image).wq2_cards()


def old_parse(text):
    """改前的兜底逻辑（任意两位数字都当 a/b），用来复现假卡。"""
    value = wq2_normalize(text).replace(' ', '')
    value = (value.replace('Oy', '0').replace('O/', '0/').replace('o/', '0/')
                  .replace('O', '0').replace('l', '1').replace('I', '1'))
    m = re.search(r'(\d+)/(\d+)', value)
    if m:
        return int(m.group(1)), int(m.group(2))
    digits = re.sub(r'\D', '', value)
    if len(digits) == 2:
        return int(digits[0]), int(digits[1])
    return None, None


if not os.path.exists(FRAME):
    check('B 真面板帧存在', False, FRAME)
else:
    image = cv2.imread(FRAME)
    cards = cards_of(image)
    summary = ' | '.join(f"#{c['index']} {c['text'][:8]!r} {c['current']}/{c['total']}" for c in cards)
    print('   帧 = %s  %dx%d' % (os.path.basename(FRAME), image.shape[1], image.shape[0]))
    print('   card scan: ' + (summary or '(空)'))
    check('B 读到 4 张卡', len(cards) == 4, f'实际 {len(cards)}')
    check('B 每张卡都有名字', all(c['text'].strip() for c in cards),
          str([c['text'] for c in cards]))
    expect = [(0, 3), (0, 6), (0, 3), (0, 12)]
    got = [(c['current'], c['total']) for c in cards]
    check('B 进度 == 0/3 0/6 0/3 0/12', got == expect, f'实际 {got}')

    # C：同一帧用旧逻辑重算，看会不会冒出「假卡」
    items = O_WQ_PANEL_SCAN.detect_and_ocr(image) or []
    bogus = []
    for item in items:
        text = str(getattr(item, 'ocr_text', '') or '').strip()
        cur, total = old_parse(text)
        if cur is not None and re.search(r'[\u4e00-\u9fff]', text):
            bogus.append(f'{text}->{cur}/{total}')
    check('C 旧逻辑会在中文标题上造假进度（证明真问题）', bool(bogus), str(bogus[:5]))
    print('   旧逻辑假进度样本: ' + (', '.join(bogus[:5]) or '无'))

print('-' * 70)
print('RESULT: ' + ('ALL OK' if not fails else 'FAILED -> ' + ', '.join(fails)))
sys.exit(0 if not fails else 1)
