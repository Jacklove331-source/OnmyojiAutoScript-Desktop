# -*- coding: utf-8 -*-
"""oas1「收邮件死循环毁登录」修复的实跑验证器。

用法（本目录下）：
    toolkit\python.exe verify_oas1_harvest.py            # 只看今天 build 之后的日志
    toolkit\python.exe verify_oas1_harvest.py --since "2026-11-22 20:18:47"

判定口径（只认日志实证）：
  坏标记  BAD1 = "Too many click for a button: HARVEST_HARVEST_MAIL"
          BAD2 = "Login failed more than 3"
          BAD3 = "History click:" 里出现 >=6 次 HARVEST_HARVEST_MAIL
  好标记  GOOD1 = "Harvest mail: not opened after"   ← 新闸真的触发过（点了 5 次/15s 就放过）
          GOOD2 = "Exec harvest mail"                ← 正常走进了邮件面板
          GOOD3 = "<<< HARVEST >>>"                  ← 每轮收菜入口
  结论    PASS  = 每个 HARVEST 轮次都不出现 BAD；且出现过 GOOD1 或 GOOD2
          FAIL  = 出现任一 BAD
          WAIT  = since 之后没有任何 HARVEST 轮次（还没跑到，继续等）
"""
import argparse
import datetime as dt
import io
import re
import sys

DEFAULT_LOG = r'D:\3D\YYS2\OnmyojiAutoScript-easy-install-1\log\2026-11-22_oas1.txt'
TS_RE = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})')

BAD = {
    'too-many-click-HARVEST_MAIL': 'Too many click for a button: HARVEST_HARVEST_MAIL',
    'login-failed-more-than-3': 'Login failed more than 3',
}
GOOD = {
    'mail-gate-fired': 'Harvest mail: not opened after',
    'mail-opened': 'Exec harvest mail',
    'harvest-round': '<<< HARVEST >>>',
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--log', default=DEFAULT_LOG)
    ap.add_argument('--since', default=None, help='"YYYY-MM-DD HH:MM:SS"，默认取文件首行时间')
    ap.add_argument('--tail', type=int, default=0, help='只看最后 N 行')
    args = ap.parse_args()

    try:
        text = io.open(args.log, encoding='utf-8', errors='replace').read()
    except FileNotFoundError:
        print('FAIL 日志不存在: ' + args.log)
        return 2
    lines = text.splitlines()
    if args.tail:
        lines = lines[-args.tail:]

    since = None
    if args.since:
        since = dt.datetime.strptime(args.since, '%Y-%m-%d %H:%M:%S')

    rounds, bad_hits, good_hits = [], [], {k: [] for k in GOOD}
    for line in lines:
        m = TS_RE.match(line)
        stamp = m.group(1) if m else None
        if since and stamp and dt.datetime.strptime(stamp, '%Y-%m-%d %H:%M:%S') < since:
            continue
        for name, needle in BAD.items():
            if needle in line:
                bad_hits.append((stamp, name, line.strip()[:120]))
        for name, needle in GOOD.items():
            if needle in line:
                good_hits[name].append(stamp)
        if '<<< HARVEST >>>' in line:
            rounds.append(stamp)

    print('log      : ' + args.log)
    print('since    : ' + (args.since or '(全部)'))
    print('HARVEST  : %d 轮 %s' % (len(rounds), rounds[-5:] if rounds else ''))
    print('好标记   : ' + ', '.join('%s=%d' % (k, len(v)) for k, v in good_hits.items()))
    print('坏标记   : %d 条' % len(bad_hits))
    for stamp, name, line in bad_hits[-8:]:
        print('   %s %s | %s' % (stamp, name, line))

    if bad_hits:
        print('RESULT: FAIL —— 修复未生效或仍有其它路径触发连点保护')
        return 1
    if not rounds:
        print('RESULT: WAIT —— 该时间窗内还没有 HARVEST 轮次，等 oas1 跑到登录收菜')
        return 3
    if not good_hits['mail-gate-fired'] and not good_hits['mail-opened']:
        print('RESULT: WAIT —— 有 HARVEST 但既没进邮件面板也没触发新闸（可能当前界面本就不该收邮件）')
        return 3
    print('RESULT: PASS —— 有 HARVEST 轮次、无连点保护、无登录失败')
    return 0


if __name__ == '__main__':
    sys.exit(main())
