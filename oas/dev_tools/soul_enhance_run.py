# This Python file uses the following encoding: utf-8
"""自动批量强化御魂（SoulEnhance）命令行预览与联调工具。

常用命令：
  # 1. 纯离线查看当前工作台「强化草稿」/ 自动高潜候选清单（不需要开模拟器）
  toolkit\\python.exe dev_tools\\soul_enhance_run.py --draft-preview

  # 2. 在 oas3 上做真机只读「试跑预览」（绝不点强化/弃置/锁定，且不改写 config/oas3.json）
  toolkit\\python.exe dev_tools\\soul_enhance_run.py --config oas3 --dry-run --max-count 5

  # 3. 真机小批量实测（例如最多强化 2 颗到 +6，不修改硬盘上的 config/oas3.json）
  toolkit\\python.exe dev_tools\\soul_enhance_run.py --config oas3 --max-count 2 --target-level 6
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from tasks.SoulEnhance.config import (  # noqa: E402
    EnhanceMode,
    MaturityTier,
    SoulEnhanceConfig,
    StopLossAction,
    StrategyPreset,
)
from tasks.SoulEnhance.evaluator import load_workbench_draft  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description='OAS 自动批量强化御魂（SoulEnhance）预览与运行工具')
    parser.add_argument('--config', default='oas3', help='OAS 配置名（如 oas3 / oas1）')
    parser.add_argument('--draft-preview', action='store_true', help='仅离线预览工作台强化草稿清单，不连模拟器')
    parser.add_argument('--dry-run', action='store_true', help='真机只读试跑：只扫描匹配并打印，不点击强化/弃置/锁定')
    parser.add_argument('--mode', default='workbench_draft',
                        choices=['workbench_draft', 'step_stop_loss', 'hybrid'], help='强化模式')
    parser.add_argument('--strategy', default='workbench',
                        choices=['workbench', 'auto', 'speed', 'dps', 'support'], help='评估与止损策略')
    parser.add_argument('--tier', default='medium',
                        choices=['low', 'medium', 'high'], help='平安志练度档位（low/medium/high）')
    parser.add_argument('--target-level', type=int, default=15, help='目标等级（3~15）')
    parser.add_argument('--max-count', type=int, default=20, help='单次最多强化颗数')
    parser.add_argument('--min-gold', type=int, default=5000000, help='金币安全保留线')
    parser.add_argument('--no-stop-loss', action='store_true', help='关闭阶梯止损（草稿直拉目标等级）')
    parser.add_argument('--sets', default='', help='限定套装，如 "破势,狂骨,招财猫"')
    parser.add_argument('--slots', default='', help='限定号位，如 "2,4,6"')
    parser.add_argument('--limit-print', type=int, default=15, help='--draft-preview 最多展示条数')
    args = parser.parse_args()

    run_cfg = SoulEnhanceConfig(
        mode=EnhanceMode(args.mode),
        strategy=StrategyPreset(args.strategy),
        maturity_tier=MaturityTier(args.tier),
        target_level=max(3, min(15, args.target_level)),
        enable_step_stop_loss=not args.no_stop_loss,
        stop_loss_action=StopLossAction.DISCARD,
        max_enhance_count=max(1, args.max_count),
        min_gold_reserve=max(0, args.min_gold),
        sets_filter=args.sets,
        slots_filter=args.slots,
        dry_run=bool(args.dry_run),
    )

    if args.draft_preview:
        info = load_workbench_draft(run_cfg)
        targets = info.get('targets') or []
        print(f"强化草稿来源: {info.get('source')} | 共 {len(targets)} 颗候选御魂")
        for i, t in enumerate(targets[: args.limit_print], 1):
            print(
                f"  {i:>2}. {t.set_name or '未知套装'} · {t.slot}号位 · 主={t.main_attr or '?'} "
                f"· +{t.level} · 评分={t.score:.1f}"
            )
        if len(targets) > args.limit_print:
            print(f"  ... 其余 {len(targets) - args.limit_print} 颗已省略")
        return 0

    from module.config.config import Config
    from module.device.device import Device
    from tasks.SoulEnhance.script_task import ScriptTask

    cfg = Config(args.config)
    # 调试运行绝不写回硬盘上的 config/*.json
    cfg.save = lambda *a, **kw: None
    dev = Device(cfg)
    task = ScriptTask(config=cfg, device=dev)
    summary = task.run_enhance(cfg_override=run_cfg)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
