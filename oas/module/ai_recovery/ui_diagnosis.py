# This Python file uses the following encoding: utf-8
"""OAS 报错 UI 适配问题自动检测引擎（纯本地毫秒级分析，零模型费用）。

当 OAS 发生卡死、连点熔断、页面失配或任务报错时，综合分析：
  1. 故障现场截屏 (before.png) 与该任务目录下 image*.json 模板的真实 OpenCV 匹配分数 / 坐标位移；
  2. context.json / diagnosis.json / result.json 中的 OCR 文本与页面状态；
  3. 当日运行日志中的 Page detect miss / OCR not matched / GameTooManyClickError 信号；
自动给出明确判定：是不是 UI 适配问题导致、属于哪类 UI 问题、定位到哪个文件/模板/弹窗、以及可执行修复建议。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
INCIDENTS_DIR = ROOT / 'log' / 'ai_recovery' / 'incidents'
INCIDENTS_JSONL = ROOT / 'log' / 'ai_recovery' / 'incidents.jsonl'
AI_RECOVERY_DIR = ROOT / 'log' / 'ai_recovery'
UI_BACKUP_DIR = AI_RECOVERY_DIR / 'ui_backups'

# 归类中文标签
CATEGORY_LABELS: dict[str, str] = {
    'threshold_or_skin': '图标阈值/皮肤差异',
    'coord_or_roi_shift': '按钮坐标/ROI偏移',
    'popup_or_overlay': '新弹窗/浮层遮挡',
    'ocr_or_page_mismatch': '页面失配/OCR变化',
    'non_ui_fault': '非UI问题(代码/网络/ADB)',
}

# 典型阻塞弹窗/浮层文案特征
POPUP_KEYWORDS = (
    '发现首领', '稍后集结', '即将为全队式神更换预设御魂', '当前阵容配置未保存',
    '退出后将无法保存', '退出游戏', '是否再次打开', '悬赏封印', '点击屏幕隐藏',
    '勾玉购买', '不再提示', '确定', '取消', '确认', '关闭', '前往', '稍后',
)

# 典型非 UI 故障特征（代码异常 / 网络 / ADB / 模型接口）
NON_UI_PATTERNS = (
    'ModuleNotFoundError', 'ImportError', 'SyntaxError', 'IndentationError',
    'AttributeError', 'TypeError', 'KeyError', 'ZeroDivisionError', 'NameError',
    'ConnectionError', 'TimeoutError', 'AdbError', 'MinitouchNotInstalledError',
    'DeviceNotFound', 'offline', 'api_key', 'HTTP Error 5', 'HTTP Error 4',
)

# 典型 UI 适配日志特征
UI_LOG_PATTERNS = (
    'Page detect miss', 'GameTooManyClickError', 'GameStuckError',
    'strict keyword', 'detected in None', 'not matched', 'template_miss',
    'unknown_page', '落在空白处', '未生效', '点击无效', '未找到', '无法识别',
)


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8', errors='replace'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _imread_unicode(path: Path) -> np.ndarray | None:
    """兼容 Windows 中文路径的 OpenCV 读图。"""
    if not path.is_file():
        return None
    try:
        buf = np.fromfile(str(path), dtype=np.uint8)
        if buf.size == 0:
            return None
        return cv2.imdecode(buf, cv2.IMREAD_COLOR)
    except Exception:  # noqa: BLE001
        return None


def _find_task_image_jsons(task_name: str, repo_root: Path = ROOT) -> list[Path]:
    """根据任务名查找对应 tasks/<Task>/ 下全部 image*.json 模板清单。"""
    if not task_name:
        return []
    tasks_dir = repo_root / 'tasks'
    if not tasks_dir.is_dir():
        return []
    target_dir = None
    low = task_name.lower().replace('_', '')
    for child in tasks_dir.iterdir():
        if child.is_dir() and child.name.lower().replace('_', '') == low:
            target_dir = child
            break
    if target_dir is None:
        return []
    return sorted(target_dir.rglob('image*.json'))


def _probe_templates_on_screenshot(screenshot_path: Path, task_name: str,
                                   repo_root: Path = ROOT, max_templates: int = 80) -> dict[str, Any]:
    """在故障截屏上对任务模板做真实 OpenCV 匹配，精准检测「阈值略高」或「ROI 偏移」。"""
    near_miss: list[dict[str, Any]] = []
    roi_shifted: list[dict[str, Any]] = []
    checked = 0

    img = _imread_unicode(screenshot_path)
    if img is None:
        return {'checked': 0, 'near_miss': [], 'roi_shifted': []}

    ih, iw = img.shape[:2]
    for json_path in _find_task_image_jsons(task_name, repo_root=repo_root):
        try:
            items = json.loads(json_path.read_text(encoding='utf-8', errors='replace'))
        except (OSError, ValueError):
            continue
        if not isinstance(items, list):
            continue
        for entry in items:
            if checked >= max_templates:
                break
            if not isinstance(entry, dict):
                continue
            tpl_rel = str(entry.get('file') or '').strip()
            if not tpl_rel:
                continue
            tpl_path = json_path.parent / tpl_rel
            if not tpl_path.is_file():
                tpl_path = repo_root / tpl_rel
            tpl = _imread_unicode(tpl_path)
            if tpl is None:
                continue
            th, tw = tpl.shape[:2]
            if th < 8 or tw < 8 or th > ih or tw > iw:
                continue
            checked += 1

            threshold = float(entry.get('threshold') or 0.8)
            roi_back = entry.get('roiBack') or entry.get('roi_back') or [0, 0, iw, ih]
            if isinstance(roi_back, str):
                nums = [int(float(x)) for x in re.findall(r'-?\d+(?:\.\d+)?', roi_back)]
                roi_back = nums if len(nums) == 4 else [0, 0, iw, ih]
            bx, by, bw, bh = [int(v) for v in roi_back[:4]]
            bx1 = max(0, min(iw - 1, bx))
            by1 = max(0, min(ih - 1, by))
            bx2 = max(bx1 + 1, min(iw, bx + max(1, bw)))
            by2 = max(by1 + 1, min(ih, by + max(1, bh)))

            # 1) 先在原 roi_back 内匹配，看是否差一点没过阈值（皮肤/主题/渲染色差）
            roi_score = 0.0
            roi_loc = (0, 0)
            if (bx2 - bx1) >= tw and (by2 - by1) >= th:
                crop = img[by1:by2, bx1:bx2]
                res = cv2.matchTemplate(crop, tpl, cv2.TM_CCOEFF_NORMED)
                _, max_val, _, max_loc = cv2.minMaxLoc(res)
                roi_score = float(max_val)
                roi_loc = (bx1 + int(max_loc[0]), by1 + int(max_loc[1]))
                if max(0.55, threshold - 0.20) <= roi_score < threshold:
                    suggested = round(max(0.65, min(threshold - 0.03, roi_score - 0.04)), 2)
                    near_miss.append({
                        'name': str(entry.get('itemName') or tpl_path.stem),
                        'image_json': str(json_path.relative_to(repo_root)).replace('\\', '/'),
                        'template_file': str(tpl_path.relative_to(repo_root)).replace('\\', '/'),
                        'threshold': round(threshold, 3),
                        'actual_score': round(roi_score, 4),
                        'suggested_threshold': suggested,
                        'hit_box': [roi_loc[0], roi_loc[1], tw, th],
                        'roi_back': [bx, by, bw, bh],
                    })

            # 2) 若 roi_back 内未命中（< threshold），在整屏搜索看图标是不是移位了
            if roi_score < threshold and (bw < iw * 0.9 or bh < ih * 0.9):
                full_res = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)
                _, f_val, _, f_loc = cv2.minMaxLoc(full_res)
                f_score = float(f_val)
                fx, fy = int(f_loc[0]), int(f_loc[1])
                inside_old = (bx1 <= fx <= bx2 - tw) and (by1 <= fy <= by2 - th)
                if f_score >= max(0.78, threshold - 0.02) and not inside_old:
                    pad = 24
                    new_roi = [
                        max(0, fx - pad),
                        max(0, fy - pad),
                        min(iw - max(0, fx - pad), tw + pad * 2),
                        min(ih - max(0, fy - pad), th + pad * 2),
                    ]
                    roi_shifted.append({
                        'name': str(entry.get('itemName') or tpl_path.stem),
                        'image_json': str(json_path.relative_to(repo_root)).replace('\\', '/'),
                        'template_file': str(tpl_path.relative_to(repo_root)).replace('\\', '/'),
                        'threshold': round(threshold, 3),
                        'roi_score': round(roi_score, 4),
                        'full_screen_score': round(f_score, 4),
                        'old_roi_back': [bx, by, bw, bh],
                        'actual_hit': [fx, fy, tw, th],
                        'suggested_roi_back': new_roi,
                    })

    near_miss.sort(key=lambda r: r['actual_score'], reverse=True)
    roi_shifted.sort(key=lambda r: r['full_screen_score'], reverse=True)
    return {
        'checked': checked,
        'near_miss': near_miss[:5],
        'roi_shifted': roi_shifted[:5],
    }


def _collect_ocr_texts(context: dict[str, Any], diagnosis: dict[str, Any], result: dict[str, Any]) -> list[str]:
    texts: list[str] = []
    for key in ('ocr_hints', 'ocr_texts', 'screen_texts'):
        val = context.get(key)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, dict):
                    t = str(item.get('text') or item.get('ocr_text') or '').strip()
                else:
                    t = str(item or '').strip()
                if t:
                    texts.append(t)
    for src in (diagnosis.get('cause'), diagnosis.get('page'), result.get('message')):
        if src:
            texts.append(str(src))
    return texts


def diagnose_incident(incident_dir: str | Path, task_hint: str = '',
                      anomaly_hint: str = '', detail_hint: str = '',
                      repo_root: Path = ROOT) -> dict[str, Any]:
    """对单个 OAS 故障证据目录执行 UI 适配诊断，返回明确结论与可操作修复建议。"""
    inc_path = Path(incident_dir) if incident_dir else None
    anomaly = _read_json(inc_path / 'anomaly.json') if inc_path else {}
    context = _read_json(inc_path / 'context.json') if inc_path else {}
    diagnosis = _read_json(inc_path / 'diagnosis.json') if inc_path else {}
    result = _read_json(inc_path / 'result.json') if inc_path else {}

    task_name = str(
        anomaly.get('task') or context.get('task') or task_hint or ''
    ).strip()
    anomaly_type = str(
        anomaly.get('type') or anomaly_hint or ''
    ).strip()
    detail_text = ' | '.join(
        str(x) for x in (
            anomaly.get('detail'),
            detail_hint,
            diagnosis.get('cause'),
            result.get('message'),
        ) if x
    )
    ocr_texts = _collect_ocr_texts(context, diagnosis, result)
    joined_ocr = ' '.join(ocr_texts)

    # 截图信息
    before_png = (inc_path / 'before.png') if inc_path and (inc_path / 'before.png').is_file() else None
    after_png = (inc_path / 'after.png') if inc_path and (inc_path / 'after.png').is_file() else None
    folder_name = inc_path.name if inc_path and inc_path.is_dir() else ''

    # 1) 先排查明显非 UI 异常（Python 语法/导入/网络/ADB）
    non_ui_hits = [p for p in NON_UI_PATTERNS if p.lower() in detail_text.lower()]
    if non_ui_hits and anomaly_type in ('script_error', 'task_exception', ''):
        return {
            'is_ui_issue': False,
            'category': 'non_ui_fault',
            'category_label': CATEGORY_LABELS['non_ui_fault'],
            'confidence': 0.92,
            'task': task_name,
            'anomaly_type': anomaly_type,
            'summary': f'非 UI 适配问题，命中代码/连接异常特征: {", ".join(non_ui_hits[:3])}',
            'suggestion': '交给 code_repair 自动代码维修或检查模拟器 ADB / 网络连接，无需修改 UI 模板。',
            'evidence': {'non_ui_hits': non_ui_hits[:5], 'detail': detail_text[:300]},
            'fixable_threshold': None,
            'before_image': f'/workbench/ui-diagnosis/image/{folder_name}/before.png' if before_png else '',
            'after_image': f'/workbench/ui-diagnosis/image/{folder_name}/after.png' if after_png else '',
        }

    # 2) 对截屏跑真实 OpenCV 模板扫描（检测皮肤/阈值偏移与坐标位移）
    tpl_probe = (
        _probe_templates_on_screenshot(before_png, task_name, repo_root=repo_root)
        if before_png and task_name
        else {'checked': 0, 'near_miss': [], 'roi_shifted': []}
    )

    if tpl_probe['roi_shifted']:
        top = tpl_probe['roi_shifted'][0]
        return {
            'is_ui_issue': True,
            'category': 'coord_or_roi_shift',
            'category_label': CATEGORY_LABELS['coord_or_roi_shift'],
            'confidence': 0.90,
            'task': task_name,
            'anomaly_type': anomaly_type,
            'summary': (
                f'确认为 UI 坐标/ROI 偏移：模板 `{top["name"]}` 在原区域仅 {top["roi_score"]:.2f}，'
                f'但整屏在 {top["actual_hit"][:2]} 处高分命中 ({top["full_screen_score"]:.2f})'
            ),
            'suggestion': (
                f'更新 {top["image_json"]} 中 `{top["name"]}` 的 roiBack 为 {top["suggested_roi_back"]}。'
            ),
            'evidence': {
                'templates_checked': tpl_probe['checked'],
                'roi_shifted': tpl_probe['roi_shifted'],
                'near_miss': tpl_probe['near_miss'],
            },
            'fixable_threshold': None,
            'before_image': f'/workbench/ui-diagnosis/image/{folder_name}/before.png' if before_png else '',
            'after_image': f'/workbench/ui-diagnosis/image/{folder_name}/after.png' if after_png else '',
        }

    if tpl_probe['near_miss']:
        top = tpl_probe['near_miss'][0]
        return {
            'is_ui_issue': True,
            'category': 'threshold_or_skin',
            'category_label': CATEGORY_LABELS['threshold_or_skin'],
            'confidence': 0.88,
            'task': task_name,
            'anomaly_type': anomaly_type,
            'summary': (
                f'确认为 UI 图标阈值/皮肤差异：模板 `{top["name"]}` 实测匹配分 {top["actual_score"]:.3f} '
                f'略低于当前阈值 {top["threshold"]:.2f}'
            ),
            'suggestion': (
                f'可将 {top["image_json"]} 中 `{top["name"]}` 的 threshold 适度下调至 {top["suggested_threshold"]} '
                f'（或补充当前庭院/主题皮肤截图模板）。'
            ),
            'evidence': {
                'templates_checked': tpl_probe['checked'],
                'near_miss': tpl_probe['near_miss'],
            },
            'fixable_threshold': {
                'image_json': top['image_json'],
                'item_name': top['name'],
                'current_threshold': top['threshold'],
                'suggested_threshold': top['suggested_threshold'],
                'actual_score': top['actual_score'],
            },
            'before_image': f'/workbench/ui-diagnosis/image/{folder_name}/before.png' if before_png else '',
            'after_image': f'/workbench/ui-diagnosis/image/{folder_name}/after.png' if after_png else '',
        }

    # 3) 检测新弹窗 / 未适配浮层遮挡
    popup_hits = [kw for kw in POPUP_KEYWORDS if kw in joined_ocr]
    strong_hits = [kw for kw in ('发现首领', '稍后集结', '未保存', '更换预设御魂', '悬赏封印', '弹窗') if kw in joined_ocr]
    all_popup_hits = list(dict.fromkeys(strong_hits + popup_hits))
    page_known = diagnosis.get('page_known')
    if len(popup_hits) >= 2 or strong_hits:
        return {
            'is_ui_issue': True,
            'category': 'popup_or_overlay',
            'category_label': CATEGORY_LABELS['popup_or_overlay'],
            'confidence': 0.84,
            'task': task_name,
            'anomaly_type': anomaly_type,
            'summary': f'确认为新弹窗/浮层遮挡导致 UI 失配，现场出现关键字: {", ".join(all_popup_hits[:5])}',
            'suggestion': (
                f'在任务 `{task_name or "通用导航"}` 中补充该弹窗的关闭/确认模板或 OCR 识别规则，'
                f'防止点击被浮层吞掉。'
            ),
            'evidence': {
                'popup_hits': all_popup_hits[:8],
                'page': diagnosis.get('page') or context.get('current_page') or '',
                'cause': str(diagnosis.get('cause') or result.get('message') or '')[:260],
                'templates_checked': tpl_probe['checked'],
            },
            'fixable_threshold': None,
            'before_image': f'/workbench/ui-diagnosis/image/{folder_name}/before.png' if before_png else '',
            'after_image': f'/workbench/ui-diagnosis/image/{folder_name}/after.png' if after_png else '',
        }

    # 4) 检测页面导航失配 / OCR 文案变化 / 点击落空
    ui_hits = [p for p in UI_LOG_PATTERNS if p.lower() in detail_text.lower()]
    if (
        anomaly_type in ('template_miss', 'recognition_conflict', 'screen_changed', 'ocr_fail', 'device_stuck')
        or page_known is False
        or ui_hits
    ):
        page_desc = str(diagnosis.get('page') or context.get('current_page') or '未知界面')
        cause_desc = str(diagnosis.get('cause') or result.get('message') or detail_text)[:220]
        return {
            'is_ui_issue': True,
            'category': 'ocr_or_page_mismatch',
            'category_label': CATEGORY_LABELS['ocr_or_page_mismatch'],
            'confidence': 0.78 if (page_known is False or ui_hits) else 0.68,
            'task': task_name,
            'anomaly_type': anomaly_type,
            'summary': f'判定为 UI 界面导航/识别失配（停留页: {page_desc}）',
            'suggestion': (
                f'检查 `{task_name or "当前任务"}` 对应页面 `{page_desc}` 的导航退出逻辑、OCR 区域坐标或新增按钮模板。'
            ),
            'evidence': {
                'page': page_desc,
                'page_known': page_known,
                'ui_hits': ui_hits[:5],
                'cause': cause_desc,
                'templates_checked': tpl_probe['checked'],
            },
            'fixable_threshold': None,
            'before_image': f'/workbench/ui-diagnosis/image/{folder_name}/before.png' if before_png else '',
            'after_image': f'/workbench/ui-diagnosis/image/{folder_name}/after.png' if after_png else '',
        }

    # 5) 其余归为非 UI 问题
    return {
        'is_ui_issue': False,
        'category': 'non_ui_fault',
        'category_label': CATEGORY_LABELS['non_ui_fault'],
        'confidence': 0.65,
        'task': task_name,
        'anomaly_type': anomaly_type,
        'summary': f'未检测到明显 UI 适配特征（anomaly={anomaly_type or "unknown"}）',
        'suggestion': '建议查看详细堆栈日志，由常规逻辑/code_repair 排查。',
        'evidence': {'detail': detail_text[:240], 'templates_checked': tpl_probe['checked']},
        'fixable_threshold': None,
        'before_image': f'/workbench/ui-diagnosis/image/{folder_name}/before.png' if before_png else '',
        'after_image': f'/workbench/ui-diagnosis/image/{folder_name}/after.png' if after_png else '',
    }


def _scan_recent_log_ui_warnings(repo_root: Path = ROOT, config_filter: str = '', limit: int = 8) -> list[dict[str, Any]]:
    """补充扫描最新运行日志中的高频 UI 适配告警（未触发 ai_recovery 也会被捕获）。"""
    log_dir = repo_root / 'log'
    if not log_dir.is_dir():
        return []
    candidates = sorted(
        [p for p in log_dir.glob('*_oas*.txt') if p.is_file()],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )[:2]
    findings: list[dict[str, Any]] = []
    patterns = [
        (re.compile(r'GameTooManyClickError|连点熔断|点了 \d+ 次仍不生效'), 'ocr_or_page_mismatch', '按钮连点无效/模板识别失配'),
        (re.compile(r'filter did not switch|保存阵容后未检测到返回列表|filter confirm not found'), 'ocr_or_page_mismatch', '阵容助手界面交互/筛选失配'),
        (re.compile(r'GameStuckError|Stuck detected'), 'popup_or_overlay', '界面长时间卡死/可能被弹窗阻挡'),
    ]
    for lp in candidates:
        cfg_name = lp.stem.split('_')[-1] if '_' in lp.stem else lp.stem
        if config_filter and cfg_name != config_filter:
            continue
        try:
            lines = lp.read_text(encoding='utf-8', errors='replace').splitlines()[-1200:]
        except OSError:
            continue
        cur_task = ''
        seen_keys: set[str] = set()
        for line in reversed(lines):
            m_task = re.search(r'Current task:\s*([A-Za-z0-9_]+)', line)
            if m_task and not cur_task:
                cur_task = m_task.group(1)
            for rx, cat, desc in patterns:
                if rx.search(line):
                    ts = line[:19] if len(line) >= 19 and line[:4].isdigit() else ''
                    dedup = f'{cfg_name}|{cat}|{desc}'
                    if dedup in seen_keys:
                        continue
                    seen_keys.add(dedup)
                    findings.append({
                        'id': f'log_{len(findings)+1}',
                        'time': ts,
                        'config': cfg_name,
                        'task': cur_task or '运行日志',
                        'outcome': 'log_warning',
                        'source': lp.name,
                        'is_ui_issue': True,
                        'category': cat,
                        'category_label': CATEGORY_LABELS[cat],
                        'confidence': 0.76,
                        'summary': f'{desc}（来自 {lp.name}）',
                        'suggestion': '检查对应任务该时间点的游戏界面变化、坐标或模板阈值。',
                        'evidence': {'log_line': line.strip()[:260]},
                        'fixable_threshold': None,
                        'before_image': '',
                        'after_image': '',
                    })
                    if len(findings) >= limit:
                        return findings
    return findings


def scan_ui_faults(limit: int = 25, config_filter: str = '', repo_root: Path = ROOT) -> dict[str, Any]:
    """扫描近期 OAS 故障与日志，汇总 UI 适配诊断报告（供工作台 Web UI 与 CLI 调用）。"""
    inc_jsonl = repo_root / 'log' / 'ai_recovery' / 'incidents.jsonl'
    raw_rows: list[dict[str, Any]] = []
    if inc_jsonl.is_file():
        for line in inc_jsonl.read_text(encoding='utf-8', errors='replace').splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    raw_rows.append(obj)
            except ValueError:
                continue

    # 也合入 repair_requests_*.jsonl 里未在 incidents.jsonl 出现或需关注的条目
    seen_ids: set[str] = set()
    items: list[dict[str, Any]] = []

    for row in reversed(raw_rows):
        if len(items) >= limit:
            break
        cfg_name = str(row.get('config') or '')
        if config_filter and cfg_name != config_filter:
            continue
        inc_id = str(row.get('incident_id') or '')
        if inc_id and inc_id in seen_ids:
            continue
        if inc_id:
            seen_ids.add(inc_id)
        ev_dir = str(row.get('evidence_dir') or '')
        diag = diagnose_incident(
            ev_dir,
            task_hint=str(row.get('task') or ''),
            anomaly_hint=str(row.get('anomaly') or ''),
            detail_hint=str(row.get('message') or ''),
            repo_root=repo_root,
        )
        items.append({
            'id': inc_id or f'inc_{len(items)+1}',
            'time': str(row.get('time') or ''),
            'config': cfg_name,
            'outcome': str(row.get('outcome') or ''),
            'verified': bool(row.get('verified')),
            'source': 'ai_recovery',
            **diag,
        })

    # 补充近期日志中的 UI 适配告警
    if len(items) < limit:
        log_items = _scan_recent_log_ui_warnings(
            repo_root=repo_root, config_filter=config_filter, limit=max(1, min(6, limit - len(items)))
        )
        items.extend(log_items)

    ui_count = sum(1 for it in items if it.get('is_ui_issue'))
    non_ui_count = len(items) - ui_count
    fixable_count = sum(1 for it in items if it.get('fixable_threshold'))
    by_cat: dict[str, int] = {}
    for it in items:
        c = str(it.get('category') or 'non_ui_fault')
        by_cat[c] = by_cat.get(c, 0) + 1

    return {
        'ok': True,
        'total': len(items),
        'ui_issue_count': ui_count,
        'non_ui_count': non_ui_count,
        'fixable_threshold_count': fixable_count,
        'by_category': by_cat,
        'category_labels': CATEGORY_LABELS,
        'items': items,
        'scanned_at': time.strftime('%Y-%m-%d %H:%M:%S'),
    }


def apply_threshold_fix(image_json_rel: str, item_name: str, new_threshold: float,
                        repo_root: Path = ROOT) -> dict[str, Any]:
    """安全微调 tasks/**/image*.json 中单个模板的 threshold，并在修改前自动备份原文件。"""
    rel = str(image_json_rel or '').replace('\\', '/').lstrip('/')
    if not rel.startswith('tasks/') or not rel.endswith('.json') or '..' in rel:
        return {'ok': False, 'error': '仅允许修改 tasks/ 下的 image*.json 模板文件'}
    thr = round(float(new_threshold), 3)
    if not (0.60 <= thr <= 0.95):
        return {'ok': False, 'error': '安全阈值必须在 0.60 ~ 0.95 之间'}

    target = (repo_root / rel).resolve()
    tasks_root = (repo_root / 'tasks').resolve()
    if tasks_root not in target.parents or not target.is_file():
        return {'ok': False, 'error': f'找不到合法模板文件: {rel}'}

    data = json.loads(target.read_text(encoding='utf-8'))
    if not isinstance(data, list):
        return {'ok': False, 'error': 'image.json 格式非列表'}

    old_thr = None
    for entry in data:
        if isinstance(entry, dict) and str(entry.get('itemName') or '') == str(item_name):
            old_thr = float(entry.get('threshold') or 0.8)
            entry['threshold'] = thr
            break
    if old_thr is None:
        return {'ok': False, 'error': f'在 {rel} 中未找到模板项 `{item_name}`'}

    # 修改前备份原文件
    backup_dir = repo_root / 'log' / 'ai_recovery' / 'ui_backups'
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = time.strftime('%Y%m%d_%H%M%S')
    safe_name = rel.replace('/', '__')
    backup_path = backup_dir / f'{ts}__{safe_name}'
    shutil.copy2(str(target), str(backup_path))

    tmp = target.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(str(tmp), str(target))

    return {
        'ok': True,
        'image_json': rel,
        'item_name': item_name,
        'old_threshold': old_thr,
        'new_threshold': thr,
        'backup': str(backup_path.relative_to(repo_root)).replace('\\', '/'),
    }
