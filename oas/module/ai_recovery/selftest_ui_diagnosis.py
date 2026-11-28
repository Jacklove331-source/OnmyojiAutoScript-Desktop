# This file uses the following encoding: utf-8
"""OAS 报错 UI 适配自动诊断回归自测（覆盖 5 类归因、安全阈值微调备份、工作台路由）。"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from module.ai_recovery import ui_diagnosis as UD  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = '') -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f'PASS  {name}')
    else:
        FAIL += 1
        print(f'FAIL  {name}: {detail}')


def _make_textured_patch(seed: int, h: int = 40, w: int = 60) -> np.ndarray:
    rng = np.random.default_rng(seed)
    patch = rng.integers(20, 235, size=(h, w, 3), dtype=np.uint8)
    cv2.rectangle(patch, (4, 4), (w - 5, h - 5), (20, 200, 240), 2)
    return patch


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix='oas_ui_diag_'))
    try:
        # 构造临时任务模板 tasks/DemoTask/image.json
        task_dir = tmp / 'tasks' / 'DemoTask'
        task_dir.mkdir(parents=True, exist_ok=True)
        tpl = _make_textured_patch(42, 40, 60)
        cv2.imwrite(str(task_dir / 'btn_demo.png'), tpl)
        img_json = task_dir / 'image.json'
        img_json.write_text(json.dumps([
            {
                'itemName': 'btn_demo',
                'imageName': 'btn_demo.png',
                'file': 'btn_demo.png',
                'roiFront': '100,100,60,40',
                'roiBack': '80,80,100,80',
                'method': 'Template matching',
                'threshold': 0.90,
            }
        ], ensure_ascii=False, indent=2), encoding='utf-8')

        # 1. 阈值略高 / 皮肤色差场景 (actual_score ~ 0.78 < 0.90)
        inc1 = tmp / 'inc_thr'
        inc1.mkdir()
        screen1 = np.zeros((300, 400, 3), dtype=np.uint8)
        rng = np.random.default_rng(7)
        noisy = np.clip(tpl.astype(np.int16) + rng.integers(-65, 65, size=tpl.shape), 0, 255).astype(np.uint8)
        screen1[100:140, 100:160] = noisy
        cv2.imwrite(str(inc1 / 'before.png'), screen1)
        (inc1 / 'anomaly.json').write_text(json.dumps({'task': 'DemoTask', 'type': 'device_stuck'}), encoding='utf-8')
        r1 = UD.diagnose_incident(inc1, repo_root=tmp)
        check('diag.threshold_or_skin', r1['is_ui_issue'] and r1['category'] == 'threshold_or_skin', str(r1))
        check('diag.threshold_has_fix', bool(r1.get('fixable_threshold')), str(r1.get('fixable_threshold')))

        # 2. 按钮位移 / ROI 偏移场景（图标整体移到了 (260, 200)，落在原 roiBack 之外）
        inc2 = tmp / 'inc_shift'
        inc2.mkdir()
        screen2 = np.zeros((300, 400, 3), dtype=np.uint8)
        screen2[200:240, 260:320] = tpl
        cv2.imwrite(str(inc2 / 'before.png'), screen2)
        (inc2 / 'anomaly.json').write_text(json.dumps({'task': 'DemoTask', 'type': 'device_stuck'}), encoding='utf-8')
        r2 = UD.diagnose_incident(inc2, repo_root=tmp)
        check('diag.coord_or_roi_shift', r2['is_ui_issue'] and r2['category'] == 'coord_or_roi_shift', str(r2))

        # 3. 新弹窗/浮层遮挡场景
        inc3 = tmp / 'inc_popup'
        inc3.mkdir()
        (inc3 / 'anomaly.json').write_text(json.dumps({'task': 'BondlingFairyland', 'type': 'device_stuck'}), encoding='utf-8')
        (inc3 / 'context.json').write_text(json.dumps({'ocr_hints': ['发现首领·镇墓兽', '稍后集结', '立即前往']}, ensure_ascii=False), encoding='utf-8')
        r3 = UD.diagnose_incident(inc3, repo_root=tmp)
        check('diag.popup_or_overlay', r3['is_ui_issue'] and r3['category'] == 'popup_or_overlay', str(r3))

        # 4. 页面失配 / OCR 变动场景
        inc4 = tmp / 'inc_ocr'
        inc4.mkdir()
        (inc4 / 'anomaly.json').write_text(json.dumps({'task': 'Duel', 'type': 'device_stuck'}), encoding='utf-8')
        (inc4 / 'diagnosis.json').write_text(json.dumps({'page': '阵容助手', 'page_known': False, 'cause': '点击落在空白处未生效'}, ensure_ascii=False), encoding='utf-8')
        r4 = UD.diagnose_incident(inc4, repo_root=tmp)
        check('diag.ocr_or_page_mismatch', r4['is_ui_issue'] and r4['category'] == 'ocr_or_page_mismatch', str(r4))

        # 5. 非 UI 故障（Python 代码异常）
        inc5 = tmp / 'inc_code'
        inc5.mkdir()
        (inc5 / 'anomaly.json').write_text(json.dumps({
            'task': 'KekkaiUtilize', 'type': 'task_exception',
            'detail': 'AttributeError: NoneType object has no attribute group',
        }), encoding='utf-8')
        r5 = UD.diagnose_incident(inc5, repo_root=tmp)
        check('diag.non_ui_code_error', (not r5['is_ui_issue']) and r5['category'] == 'non_ui_fault', str(r5))

        # 6. 安全阈值微调 + 备份 + 越界拒绝
        fix_ok = UD.apply_threshold_fix('tasks/DemoTask/image.json', 'btn_demo', 0.72, repo_root=tmp)
        check('fix.threshold_ok', fix_ok.get('ok') and fix_ok.get('new_threshold') == 0.72, str(fix_ok))
        check('fix.backup_created', (tmp / fix_ok['backup']).is_file() if fix_ok.get('ok') else False)
        fix_bad_path = UD.apply_threshold_fix('config/oas3.json', 'x', 0.75, repo_root=tmp)
        fix_bad_thr = UD.apply_threshold_fix('tasks/DemoTask/image.json', 'btn_demo', 0.20, repo_root=tmp)
        check('fix.reject_unsafe_path', not fix_bad_path.get('ok'))
        check('fix.reject_unsafe_threshold', not fix_bad_thr.get('ok'))

        # 7. 工作台路由实测（直调真实 log/ai_recovery）
        from module.server.workbench_router import _ui_diagnosis
        resp = _ui_diagnosis(limit=10, config='')
        body = json.loads(resp.body.decode('utf-8'))
        check('route.ui_diagnosis_200', resp.status_code == 200 and body.get('ok') is True, str(body)[:200])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f'\nUI DIAGNOSIS SELFTEST: {"PASSED" if FAIL == 0 else "FAILED"}   TOTAL {PASS + FAIL} PASS {PASS} FAIL {FAIL}')
    return 0 if FAIL == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
