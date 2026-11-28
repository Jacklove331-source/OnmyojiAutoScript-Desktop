# This file uses the following encoding: utf-8
"""一键检测近期 OAS 报错是否由 UI 适配问题导致。

用法：
  .\\toolkit\\python.exe dev_tools\\ui_fault_check.py --config oas3 --limit 20
  .\\toolkit\\python.exe dev_tools\\ui_fault_check.py --json
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from module.ai_recovery.ui_diagnosis import scan_ui_faults  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description='OAS 报错 UI 适配问题自动诊断工具')
    parser.add_argument('--config', default='', help='按账号筛选（如 oas3 / oas1），留空扫全部')
    parser.add_argument('--limit', type=int, default=20, help='最多扫描条数')
    parser.add_argument('--only-ui', action='store_true', help='仅输出判定为 UI 适配问题的条目')
    parser.add_argument('--json', action='store_true', help='输出原始 JSON')
    args = parser.parse_args()

    rep = scan_ui_faults(limit=args.limit, config_filter=args.config)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0

    print(
        f'扫描时间: {rep["scanned_at"]} | 总故障: {rep["total"]} | '
        f'UI适配问题: {rep["ui_issue_count"]} | 非UI问题: {rep["non_ui_count"]} | '
        f'可一键微调阈值: {rep["fixable_threshold_count"]}'
    )
    print('-' * 90)
    for it in rep['items']:
        if args.only_ui and not it.get('is_ui_issue'):
            continue
        verdict = 'UI适配' if it.get('is_ui_issue') else '非UI'
        print(
            f'[{verdict}|{it.get("category_label")}] {it.get("time")} '
            f'{it.get("config")}/{it.get("task")} (置信度 {int(it.get("confidence", 0)*100)}%)'
        )
        print(f'  结论: {it.get("summary")}')
        print(f'  建议: {it.get("suggestion")}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
