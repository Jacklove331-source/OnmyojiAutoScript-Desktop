# This Python file uses the following encoding: utf-8
"""御魂强化动态策略画像引擎：互联网社区御魂趋势 + 本地式神池 + 本地御魂库缺口联合计算。

设计原则：
1. 「每日一次画像（24h 缓存），强化时本地毫秒级执行」：绝不在强化每颗御魂时重复联网或调 LLM；
2. 安全钳位护栏：所有分数线动态修正严格限幅在 [-8, +10] 分区间内，既能保护稀缺刚需胚、
   收紧已溢出套装省金币，又绝不破坏平安志 28 条数学止损底线；
3. 优雅降级：断网或无 DeepSeek Key 时，自动基于本地真实御魂仓库统计生成溢出/急缺修正，绝不阻塞任务。
"""
from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import time
from typing import Any

from module.logger import logger

PROFILE_CACHE_PATH = 'config/soul_enhance_profile.json'
MIN_DELTA = -8.0
MAX_DELTA = 10.0

# 社区高频刚需输出/功能套装（用于本地离线统计兜底识别急缺）
CORE_DEMAND_SETS = (
    '破势', '狂骨', '海月火玉', '隐念', '心眼', '针女', '镇墓兽', '兵主部',
    '招财猫', '火灵', '遗念火', '蚌精', '共潜', '涂佛', '薙魂', '地藏像',
    '木魅', '雪幽魂', '魅妖', '元兴寺', '钓瓶火', '火之车', '叠叩', '纺愿',
    '荒骷髅', '鬼灵歌伎', '土蜘蛛', '蜃气楼', '地震鲶', '胧车', '恶楼',
)


def _clamp_delta(val: Any) -> float:
    try:
        f = float(val)
    except (TypeError, ValueError):
        return 0.0
    return round(max(MIN_DELTA, min(MAX_DELTA, f)), 1)


def summarize_local_account(roster_file: str | None = None, store=None) -> dict[str, Any]:
    """统计本地账号的真实式神池与御魂仓库分布（+15成品数、高速数、+0胚子数、溢出/急缺位置）。"""
    # 1) 读取本地式神池（取前 80 名高练度式神）
    roster_names: list[str] = []
    try:
        from module.lineup import roster as roster_mod
        r_map = roster_mod.load_account_roster(roster_file)
        top_units = sorted(
            r_map.values(),
            key=lambda s: (getattr(s, 'level', 0), getattr(s, 'star', 0), getattr(s, 'skill_total', 0)),
            reverse=True,
        )[:80]
        roster_names = [
            f'{s.name}({getattr(s, "rarity", "")}/{s.level}级)'
            for s in top_units if getattr(s, 'name', '')
        ]
    except Exception as exc:  # noqa: BLE001
        logger.debug(f'[SoulAdvisor] 读取本地式神池失败: {exc}')

    # 2) 读取本地工作台御魂库
    souls_raw: list[dict[str, Any]] = []
    try:
        if store is None:
            from tasks.Workbench.store import Store
            store = Store().for_profile()
        souls_raw = list(store.souls() or [])
    except Exception as exc:  # noqa: BLE001
        logger.debug(f'[SoulAdvisor] 读取本地御魂仓库失败: {exc}')

    set_plus15: dict[str, int] = defaultdict(int)
    set_plus0: dict[str, int] = defaultdict(int)
    slot_plus15: dict[str, int] = defaultdict(int)  # "套装:号位" -> +15 数量
    speed_14_plus = 0
    speed_16_plus = 0
    slot2_double_speed = 0
    total_6star = 0
    total_plus15 = 0

    try:
        from tasks.Workbench.engine import normalize_soul
        for raw in souls_raw:
            ns = normalize_soul(raw)
            if int(ns.get('quality') or 6) < 6:
                continue
            total_6star += 1
            sname = str(ns.get('set_id') or '').strip()
            slot = int(ns.get('slot') or 0)
            lv = int(ns.get('level') or 0)
            subs = ns.get('substats') or {}
            spd = float(subs.get('speed') or 0.0)
            if lv >= 15:
                total_plus15 += 1
                if sname:
                    set_plus15[sname] += 1
                    if 1 <= slot <= 6:
                        slot_plus15[f'{sname}:{slot}'] += 1
                if spd >= 14.0:
                    speed_14_plus += 1
                if spd >= 16.0:
                    speed_16_plus += 1
                if slot == 2 and str(ns.get('main_attribute') or '') == 'speed' and spd >= 14.0:
                    slot2_double_speed += 1
            elif lv == 0 and sname:
                set_plus0[sname] += 1
    except Exception as exc:  # noqa: BLE001
        logger.debug(f'[SoulAdvisor] 解析本地御魂库异常: {exc}')

    # 识别本地溢出套装/号位 与 急缺主流套装
    overflow_slots = [
        {'key': k, 'plus15': cnt}
        for k, cnt in sorted(slot_plus15.items(), key=lambda kv: -kv[1])
        if cnt >= 10
    ][:18]
    abundant_sets = [
        {'set': k, 'plus15': cnt, 'plus0': set_plus0.get(k, 0)}
        for k, cnt in sorted(set_plus15.items(), key=lambda kv: -kv[1])
        if cnt >= 24
    ][:15]
    scarce_core_sets = [
        {'set': s, 'plus15': set_plus15.get(s, 0), 'plus0': set_plus0.get(s, 0)}
        for s in CORE_DEMAND_SETS
        if set_plus15.get(s, 0) <= 6
    ][:18]

    return {
        'roster_count': len(roster_names),
        'top_shikigami': roster_names[:60],
        'total_6star': total_6star,
        'total_plus15': total_plus15,
        'speed_14_plus': speed_14_plus,
        'speed_16_plus': speed_16_plus,
        'slot2_double_speed': slot2_double_speed,
        'abundant_sets': abundant_sets,
        'overflow_slots': overflow_slots,
        'scarce_core_sets': scarce_core_sets,
    }


def fetch_soul_meta_guides(timeout: float = 6.0, ai_config: dict | None = None) -> dict[str, Any]:
    """联网检索 B站视频 / B站专栏 / NGA / 网易大神最新御魂强化、整理与热门套装攻略。"""
    from module.lineup import web_guide

    topics = (
        ('御魂整理 强化 弃置', ['御魂', '整理', '强化', '弃置', '胚子']),
        ('御魂 热门 套装 推荐', ['御魂', '套装', '破势', '狂骨', '海月', '隐念', '招财']),
    )
    provider, api_key = web_guide._load_search_api_config(ai_config)
    collected: list[dict[str, Any]] = []

    with ThreadPoolExecutor(max_workers=3, thread_name_prefix='soul-meta-guide') as pool:
        futures = []
        for topic_str, toks in topics:
            futures.append(pool.submit(web_guide._search_bilibili, topic_str, toks, timeout, 3, 2))
        if provider and api_key:
            q = '阴阳师 最新 御魂整理 强化 胚子 留存 热门套装 攻略 NGA B站 大神'
            futures.append(pool.submit(web_guide._search_via_official_api, provider, api_key, q, topics[0][1], timeout))
        else:
            futures.append(pool.submit(web_guide._search_bing_rss, '御魂整理 强化 弃置', topics[0][1], timeout, 4))

        for fut in as_completed(futures):
            try:
                collected.extend(fut.result() or [])
            except Exception as exc:  # noqa: BLE001
                logger.debug(f'[SoulAdvisor] 社区御魂趋势子检索跳过: {exc}')

    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for it in collected:
        k = (str(it.get('url') or '').strip() or str(it.get('title') or '').strip()).lower()
        if not k or k in seen:
            continue
        seen.add(k)
        deduped.append(it)
        if len(deduped) >= 8:
            break

    sources = sorted({str(x.get('source') or '网页攻略') for x in deduped})
    return {
        'items': deduped,
        'sources': sources,
        'summary_text': web_guide.format_guides_for_prompt(deduped, max_chars=2400),
        'count': len(deduped),
    }


def build_local_fallback_profile(account: dict[str, Any]) -> dict[str, Any]:
    """离线兜底：仅根据本地御魂仓库成品分布生成安全的溢出收紧与稀缺保护修正表。"""
    priority_sets: dict[str, dict[str, Any]] = {}
    overflow_sets: dict[str, dict[str, Any]] = {}
    slot_overrides: dict[str, dict[str, Any]] = {}

    for row in account.get('scarce_core_sets') or []:
        sname = row['set']
        p15 = int(row.get('plus15') or 0)
        delta = -5.0 if p15 <= 2 else -3.0
        priority_sets[sname] = {
            'delta': delta,
            'reason': f'本地成品稀缺(+15仅{p15}颗)',
        }
    for row in account.get('abundant_sets') or []:
        sname = row['set']
        p15 = int(row.get('plus15') or 0)
        delta = 5.0 if p15 >= 40 else 3.0
        overflow_sets[sname] = {
            'delta': delta,
            'reason': f'本地成品充裕(+15已有{p15}颗)',
        }
    for row in account.get('overflow_slots') or []:
        key = row['key']
        p15 = int(row.get('plus15') or 0)
        delta = 6.0 if p15 >= 15 else 4.0
        slot_overrides[key] = {
            'delta': delta,
            'reason': f'该号位成品溢出(+15已有{p15}颗)',
        }

    speed_urgent = int(account.get('speed_16_plus') or 0) < 12 or int(account.get('slot2_double_speed') or 0) < 3
    return {
        'source': 'local-inventory',
        'generated_at': time.time(),
        'web_sources': [],
        'web_count': 0,
        'speed_head_urgent': speed_urgent,
        'priority_sets': priority_sets,
        'overflow_sets': overflow_sets,
        'slot_overrides': slot_overrides,
        'summary': (
            f"基于本地 {account.get('total_6star', 0)} 颗六星御魂统计："
            f"稀缺保护 {len(priority_sets)} 套，溢出收紧 {len(overflow_sets)} 套 / {len(slot_overrides)} 个号位，"
            f"满速需求={'紧缺' if speed_urgent else '常规'}。"
        ),
    }


def _ask_deepseek_profile(account: dict[str, Any], web_meta: dict[str, Any],
                          tier: str, ai_config: dict | None = None) -> dict[str, Any]:
    """调用 DeepSeek 综合「社区御魂热门趋势 + 账号真实式神池 + 御魂仓库分布」生成动态修正表。"""
    from module.lineup import deepseek

    system = (
        '你是阴阳师资深御魂整理与强化策略专家。请结合三方面信息，为该账号制定一份精准的御魂留存/弃置动态修正表：\n'
        '1. community_guides（来自B站/NGA/网易大神的最新御魂整理与版本热门套装趋势）；\n'
        '2. top_shikigami（账号真实拥有的高练度式神，据此判断该账号实际刚需哪些套装和特殊属性）；\n'
        '3. account_soul_stats（账号本地六星御魂成品与溢出/稀缺统计）。\n'
        '规则：\n'
        '- priority_sets：账号刚需且成品稀缺的套装，给负数 delta（范围 -6 到 -2，表示适当放宽平安志留存线，避免误弃稀缺好胚）；\n'
        '- overflow_sets：账号成品严重溢出或版本极冷门的套装，给正数 delta（范围 +2 到 +8，表示提高止损门槛，更快弃置省金币）；\n'
        '- slot_overrides：精确到 "套装名:号位"（如 "破势:1"、"海月火玉:4"）的额外修正（范围 -6 到 +8）；\n'
        '- speed_head_urgent：布尔值，判断该账号是否仍急缺 16+ 满速/二号双速头；\n'
        '- 严禁给常见核心输出/辅助套装乱设过大惩罚；套装名必须使用游戏正式中文名。\n'
        '必须严格输出合法 JSON：\n'
        '{"summary":"2句话中文诊断结论","speed_head_urgent":true,'
        '"priority_sets":{"隐念":{"delta":-5,"reason":"适配天照且成品稀缺"}},'
        '"overflow_sets":{"三味":{"delta":6,"reason":"版本冷门且成品充足"}},'
        '"slot_overrides":{"破势:1":{"delta":5,"reason":"1号位成品已溢出"}}}'
    )
    user_payload = {
        'maturity_tier': tier,
        'account_soul_stats': {
            'total_6star': account.get('total_6star', 0),
            'total_plus15': account.get('total_plus15', 0),
            'speed_14_plus': account.get('speed_14_plus', 0),
            'speed_16_plus': account.get('speed_16_plus', 0),
            'slot2_double_speed': account.get('slot2_double_speed', 0),
            'abundant_sets': account.get('abundant_sets', []),
            'overflow_slots': account.get('overflow_slots', []),
            'scarce_core_sets': account.get('scarce_core_sets', []),
        },
        'top_shikigami': account.get('top_shikigami', [])[:60],
        'community_guides': {
            'sources': web_meta.get('sources', []),
            'guides': web_meta.get('summary_text', ''),
        },
    }
    raw = deepseek.chat_json(
        [
            {'role': 'system', 'content': system},
            {'role': 'user', 'content': json.dumps(user_payload, ensure_ascii=False)},
        ],
        config=ai_config,
    )

    def _norm_map(obj: Any, expect_negative: bool | None = None) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        if not isinstance(obj, dict):
            return out
        for k, v in obj.items():
            key = str(k or '').strip()
            if not key:
                continue
            if isinstance(v, dict):
                d = _clamp_delta(v.get('delta', 0))
                rsn = str(v.get('reason') or '').strip()[:60]
            else:
                d = _clamp_delta(v)
                rsn = ''
            if expect_negative is True and d > 0:
                d = -abs(d)
            elif expect_negative is False and d < 0:
                d = abs(d)
            if abs(d) < 0.5:
                continue
            out[key] = {'delta': d, 'reason': rsn}
        return out

    p_sets = _norm_map(raw.get('priority_sets'), expect_negative=True)
    o_sets = _norm_map(raw.get('overflow_sets'), expect_negative=False)
    s_ov = _norm_map(raw.get('slot_overrides'), expect_negative=None)
    summary = str(raw.get('summary') or '').strip()[:240]
    web_cnt = int(web_meta.get('count') or 0)
    src_tag = 'deepseek+web+local' if web_cnt > 0 else 'deepseek+local'
    return {
        'source': src_tag,
        'generated_at': time.time(),
        'web_sources': list(web_meta.get('sources') or []),
        'web_count': web_cnt,
        'speed_head_urgent': bool(raw.get('speed_head_urgent', True)),
        'priority_sets': p_sets,
        'overflow_sets': o_sets,
        'slot_overrides': s_ov,
        'summary': summary or f'DeepSeek 联合社区趋势与本地库存生成：保护 {len(p_sets)} 套，收紧 {len(o_sets)} 套。',
    }


def _load_profile_cache(cache_path: str) -> dict[str, Any]:
    if not cache_path or not os.path.exists(cache_path):
        return {}
    try:
        with open(cache_path, encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_profile_cache(data: dict[str, Any], cache_path: str) -> None:
    try:
        os.makedirs(os.path.dirname(cache_path) or '.', exist_ok=True)
        tmp = cache_path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, cache_path)
    except OSError as exc:
        logger.debug(f'[SoulAdvisor] 写入缓存失败: {exc}')


def get_smart_profile(
    tier: str = 'medium',
    *,
    ttl_hours: float = 24.0,
    cache_path: str = PROFILE_CACHE_PATH,
    roster_file: str | None = None,
    store=None,
    ai_config: dict | None = None,
    enable_web: bool = True,
    enable_ai: bool = True,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """获取或刷新账号专属《御魂动态留存/弃置画像》（默认 24 小时缓存，任务期间零延迟复用）。"""
    tier_val = tier.value if hasattr(tier, 'value') else str(tier or 'medium')
    cache = _load_profile_cache(cache_path)
    entry = cache.get(tier_val)
    if (
        not force_refresh
        and isinstance(entry, dict)
        and entry.get('generated_at')
        and ttl_hours > 0
        and (time.time() - float(entry['generated_at'])) / 3600.0 <= ttl_hours
    ):
        res = dict(entry)
        res['from_cache'] = True
        return res

    account = summarize_local_account(roster_file=roster_file, store=store)
    web_meta = {'items': [], 'sources': [], 'summary_text': '', 'count': 0}
    if enable_web:
        try:
            from module.lineup import deepseek as _ds
            eff_ai = ai_config or _ds.load_config()
            web_meta = fetch_soul_meta_guides(ai_config=eff_ai)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f'[SoulAdvisor] 联网获取御魂社区趋势失败，降级本地库存统计: {exc}')

    profile = None
    if enable_ai:
        try:
            profile = _ask_deepseek_profile(account, web_meta, tier_val, ai_config=ai_config)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f'[SoulAdvisor] DeepSeek 画像生成失败，回退本地库存统计: {exc}')

    if profile is None:
        profile = build_local_fallback_profile(account)
        profile['web_sources'] = list(web_meta.get('sources') or [])
        profile['web_count'] = int(web_meta.get('count') or 0)

    profile['tier'] = tier_val
    profile['from_cache'] = False
    profile['account_snapshot'] = {
        'roster_count': account.get('roster_count', 0),
        'total_6star': account.get('total_6star', 0),
        'total_plus15': account.get('total_plus15', 0),
        'speed_16_plus': account.get('speed_16_plus', 0),
    }

    cache[tier_val] = profile
    _save_profile_cache(cache, cache_path)
    return profile


def resolve_soul_adjustment(set_name: str, slot: int, main_attr: str = '',
                            profile: dict[str, Any] | None = None) -> dict[str, Any]:
    """根据账号动态画像，毫秒级计算单颗御魂的留存线修正值 delta 与原因标签。

    delta < 0：急缺/版本刚需，适当放宽留存与止损线（避免误弃稀缺胚）；
    delta > 0：本地成品溢出或冷门，提高留存与止损线（更快弃置省金币）。
    """
    if not profile or not set_name:
        return {'delta': 0.0, 'tag': '', 'reason': '', 'is_priority': False, 'is_overflow': False}

    sname = str(set_name).strip()
    slot_i = int(slot or 0)
    delta = 0.0
    reasons: list[str] = []
    is_priority = False
    is_overflow = False

    p_map = profile.get('priority_sets') or {}
    o_map = profile.get('overflow_sets') or {}
    s_map = profile.get('slot_overrides') or {}

    if sname in p_map:
        item = p_map[sname]
        d = _clamp_delta(item.get('delta', 0))
        delta += d
        is_priority = d < 0
        if item.get('reason'):
            reasons.append(str(item['reason']))
    elif sname in o_map:
        item = o_map[sname]
        d = _clamp_delta(item.get('delta', 0))
        delta += d
        is_overflow = d > 0
        if item.get('reason'):
            reasons.append(str(item['reason']))

    # 细粒度 "套装:号位" 或 "套装:号位:主属性" 叠加
    for key in (f'{sname}:{slot_i}:{main_attr}', f'{sname}:{slot_i}'):
        if key in s_map:
            item = s_map[key]
            d = _clamp_delta(item.get('delta', 0))
            delta += d
            if d < 0:
                is_priority = True
            elif d > 0:
                is_overflow = True
            if item.get('reason'):
                reasons.append(str(item['reason']))
            break

    delta = _clamp_delta(delta)
    if abs(delta) < 0.5:
        return {'delta': 0.0, 'tag': '', 'reason': '', 'is_priority': False, 'is_overflow': False}

    direction = f'稀缺放宽{delta:+.0f}分' if delta < 0 else f'溢出收紧{delta:+.0f}分'
    reason_str = '；'.join(dict.fromkeys(reasons))[:80]
    tag = f'[{direction}: {reason_str}]' if reason_str else f'[{direction}]'
    return {
        'delta': delta,
        'tag': tag,
        'reason': reason_str,
        'is_priority': delta < 0,
        'is_overflow': delta > 0,
    }
