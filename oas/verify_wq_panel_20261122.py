# -*- coding: utf-8 -*-
"""2026-11-22b 悬赏封印回归验证（源码探针 + 生产日志反例）。

跑法（在本目录下，用自带解释器）：
    toolkit\python.exe verify_wq_panel_20261122.py

四个探针：
  P1 探针 4 关键字收紧：只允许 ('悬赏封印', '下次刷新')
  P2 新增 _wq2_ensure_main_for_seal，且 ensure_panel / open_panel 都调用它
  P3 run_v2 有「读到 0 张卡不判已完成」的硬闸
  P4 用今天真实日志里三条「wide OCR 确认面板」的文本当反例：收紧后必须判 False；
     再用面板真实文本当正例：必须判 True
"""
import io
import re
import sys

ROOT = r'D:\3D\YYS2\OnmyojiAutoScript-easy-install-1'
WQ = ROOT + r'\tasks\WantedQuests\ui_wq_v2.py'
ST = ROOT + r'\tasks\WantedQuests\script_task.py'
LOG = ROOT + r'\log\2026-11-22_oas3.txt'

fails = []


def check(name, ok, detail=''):
    print(('PASS ' if ok else 'FAIL ') + name + ((' | ' + detail) if detail else ''))
    if not ok:
        fails.append(name)


ui = io.open(WQ, encoding='utf-8').read()
st = io.open(ST, encoding='utf-8').read()

# ---------------------------------------------------------------- P1
m = re.search(r"for key in \(([^)]*)\)\)?:\s*\n\s*self\._wq2_ocr_probe_record\(True\)", ui)
keys = [k.strip().strip("'\"") for k in m.group(1).split(',')] if m else []
check('P1 宽扫描关键字 == 悬赏封印/下次刷新', keys == ['悬赏封印', '下次刷新'], f'实际={keys}')
check('P1 已移除噪声词 击败/剩余', not ({'击败', '剩余'} & set(keys)))

# ---------------------------------------------------------------- P2
has_def = 'def _wq2_ensure_main_for_seal' in ui
check('P2 定义 _wq2_ensure_main_for_seal', has_def)
check('P2 ensure_panel 调用', ui.count('self._wq2_ensure_main_for_seal()') >= 2,
      f'调用次数={ui.count("self._wq2_ensure_main_for_seal()")}')
check('P2 用 page_main 直判而不是只靠 I_CHECK_EXPLORATION',
      'match_page_once(page_main)' in ui)

# ---------------------------------------------------------------- P3
guard = '判到面板但一张任务卡都没读到' in st
check('P3 run_v2 零卡硬闸存在', guard)
check('P3 硬闸在 pending 判定之前',
      guard and st.index('判到面板但一张任务卡都没读到') < st.index('pending = next('))

# ---------------------------------------------------------------- P4
if not (io is None):
    log = io.open(LOG, encoding='utf-8', errors='replace').read()


def panel_by_wide_ocr(texts: str) -> bool:
    """复刻 _wq2_panel_visible 探针 4 的判定（收紧后）。"""
    return any(key in texts for key in ('悬赏封印', '下次刷新'))


samples = re.findall(r'\[WQ\] panel confirmed by wide OCR:\s*\n?(.+)', log)
samples = [s.strip() for s in samples][-3:]
check('P4 取到今日 3 条真实误命中样本', len(samples) == 3, f'条数={len(samples)}')
bad = [s for s in samples if panel_by_wide_ocr(s)]
check('P4 收紧后真实探索页/聊天文本全部判 False', not bad,
      ('仍有误命中: ' + str(bad[:1])) if bad else '3/3 正确排除')
pos = ['悬赏封印自己击败孟婆3/5下次刷新', '下次刷新21:00']
check('P4 面板真实文本仍判 True', all(panel_by_wide_ocr(s) for s in pos),
      str([panel_by_wide_ocr(s) for s in pos]))

print('-' * 60)
print('RESULT: ' + ('ALL OK' if not fails else 'FAILED -> ' + ', '.join(fails)))
sys.exit(0 if not fails else 1)
