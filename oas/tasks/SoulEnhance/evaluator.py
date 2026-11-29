# This Python file uses the following encoding: utf-8
"""自动批量强化御魂（SoulEnhance）核心评估器、OCR 解析器与工作台强化草稿联动模块。

所有核心判定均为纯函数，支持 100% 离线单测与试跑预览。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from tasks.SoulEnhance.config import MaturityTier, SoulEnhanceConfig, StopLossAction, StrategyPreset

MATURITY_STANDARD_IDS = {
    MaturityTier.LOW.value: 'builtin.score.low',
    MaturityTier.MEDIUM.value: 'builtin.owner.default-manual',
    MaturityTier.HIGH.value: 'builtin.score.high',
}
_RULE_ENGINE_CACHE: dict[str, Any] = {}


def resolve_standard_id(tier: MaturityTier | str | None) -> str:
    val = tier.value if hasattr(tier, 'value') else str(tier or MaturityTier.MEDIUM.value)
    return MATURITY_STANDARD_IDS.get(val, MATURITY_STANDARD_IDS[MaturityTier.MEDIUM.value])


def get_rule_engine(tier: MaturityTier | str | None = None):
    """按练度档位加载并缓存本地平安志（铁血战士胖虎 v16）28 条规则引擎。"""
    std_id = resolve_standard_id(tier)
    eng = _RULE_ENGINE_CACHE.get(std_id)
    if eng is None:
        from tasks.Workbench.engine import Catalog, RuleEngine, Standards
        eng = RuleEngine(catalog=Catalog(), standards=Standards(), standard_id=std_id)
        eng.count_fixed = True
        _RULE_ENGINE_CACHE[std_id] = eng
    return eng

# 中文属性规范化映射（区分固定值与百分比加成）
ATTR_PERCENT_MAP = {
    '攻击': '攻击加成',
    '攻击加成': '攻击加成',
    '生命': '生命加成',
    '生命加成': '生命加成',
    '防御': '防御加成',
    '防御加成': '防御加成',
    '暴击': '暴击',
    '暴击伤害': '暴击伤害',
    '暴伤': '暴击伤害',
    '效果命中': '效果命中',
    '命中': '效果命中',
    '效果抵抗': '效果抵抗',
    '抵抗': '效果抵抗',
}
ATTR_FLAT_MAP = {
    '攻击': '攻击',
    '生命': '生命',
    '防御': '防御',
    '速度': '速度',
}
EN_TO_CN_ATTR = {
    'attack_flat': '攻击',
    'attack_rate': '攻击加成',
    'hp_flat': '生命',
    'hp_rate': '生命加成',
    'defense_flat': '防御',
    'defense_rate': '防御加成',
    'speed': '速度',
    'crit_rate': '暴击',
    'crit_damage': '暴击伤害',
    'effect_hit': '效果命中',
    'effect_resist': '效果抵抗',
}

SLOT_CN_MAP = {
    '壹': 1, '一': 1, '1': 1,
    '贰': 2, '二': 2, '2': 2,
    '叁': 3, '三': 3, '3': 3,
    '肆': 4, '四': 4, '4': 4,
    '伍': 5, '五': 5, '5': 5,
    '陆': 6, '六': 6, '6': 6,
}

DPS_VALID_SUBS = {'暴击', '暴击伤害', '速度', '攻击加成'}
SUPPORT_VALID_SUBS = {'速度', '效果命中', '效果抵抗', '生命加成', '防御加成'}
SPEED_VALID_SUBS = {'速度'}

DPS_MAIN_BY_SLOT = {
    1: {'攻击'},
    2: {'攻击加成', '速度'},
    3: {'防御'},
    4: {'攻击加成'},
    5: {'生命'},
    6: {'暴击', '暴击伤害'},
}
SUPPORT_MAIN_BY_SLOT = {
    1: {'攻击'},
    2: {'速度', '生命加成', '防御加成'},
    3: {'防御'},
    4: {'效果命中', '效果抵抗', '生命加成', '防御加成'},
    5: {'生命'},
    6: {'生命加成', '防御加成', '暴击'},
}

# 常见六星御魂套装名（并自动合并本地目录 catalog_soul_set.json 中的全部套装名）
def _load_all_soul_sets() -> tuple[str, ...]:
    base = [
        '破势', '心眼', '狂骨', '隐念', '海月火玉', '针女', '镇墓兽', '网切', '兵主部',
        '招财猫', '火灵', '蚌精', '遗念火', '涂佛', '共潜', '地藏像', '薙魂', '木魅',
        '返魂香', '镜姬', '雪幽魂', '魅妖', '钟灵', '魍魉之匣', '日女巳时', '日女',
        '轮入道', '狰', '骰子鬼', '伤魂鸟', '阴摩罗', '鸣屋', '三味', '树妖', '珍珠',
        '青女房', '飞缘魔', '贝吹坊', '应声虫', '片叶之苇', '元兴寺', '油赤子', '尘冢',
        '鬼灵歌伎', '荒骷髅', '土蜘蛛', '蜃气楼', '地震鲶', '胧车', '恶楼', '夜荒魂',
        '出世螺', '钓瓶火', '火之车', '叠叩', '纺愿', '蝠翼', '涅槃之火', '被服', '反枕',
        '幽谷响', '狂骨', '奉海图', '月之石', '纺缘锤', '稻荷穗箭',
    ]
    try:
        import json as _json
        import os as _os
        cat_path = _os.path.join(
            _os.path.dirname(_os.path.abspath(__file__)), '..', 'Workbench', 'data', 'catalog_soul_set.json'
        )
        if _os.path.isfile(cat_path):
            rows = _json.load(open(cat_path, encoding='utf-8'))
            for r in rows:
                nm = str(r.get('name') or '').strip()
                if nm and nm not in base:
                    base.append(nm)
    except Exception:  # noqa: BLE001
        pass
    # 按长度降序匹配，避免短名截断长名（如「日女」截断「日女巳时」）
    return tuple(sorted(set(base), key=len, reverse=True))


KNOWN_SOUL_SETS = _load_all_soul_sets()


@dataclass
class SoulSnapshot:
    """从游戏御魂详情面板 OCR 解析出的单颗御魂实时状态。"""
    set_name: str = ''
    slot: int = 0
    level: int = 0
    main_attr: str = ''
    main_val: float = 0.0
    substats: dict[str, float] = field(default_factory=dict)
    raw_lines: list[str] = field(default_factory=list)

    @property
    def speed(self) -> float:
        return float(self.substats.get('速度', 0.0))

    @property
    def sub_count(self) -> int:
        return len(self.substats)


@dataclass
class DraftTarget:
    """工作台强化草稿单条目标。"""
    set_name: str
    slot: int
    main_attr: str
    level: int = 0
    score: float = 0.0
    idx: int = -1
    matched: bool = False


def normalize_attr_name(name: str, is_percent: bool = False) -> str:
    raw = str(name or '').strip()
    if raw in EN_TO_CN_ATTR:
        return EN_TO_CN_ATTR[raw]
    raw = raw.replace(' ', '')
    if is_percent:
        return ATTR_PERCENT_MAP.get(raw, raw)
    if raw in ATTR_FLAT_MAP:
        return ATTR_FLAT_MAP[raw]
    return ATTR_PERCENT_MAP.get(raw, raw)


def parse_gold_text(texts: list[str] | str) -> int | None:
    """从 OCR 文本解析游戏内金币数量（支持 `1234万` / `1,234,567` / `8523000`）。"""
    joined = ' '.join(texts) if isinstance(texts, list) else str(texts or '')
    cleaned = joined.replace(',', '').replace(' ', '')
    m_wan = re.search(r'(\d+(?:\.\d+)?)万', cleaned)
    if m_wan:
        return int(float(m_wan.group(1)) * 10000)
    m_num = re.search(r'(\d{4,11})', cleaned)
    if m_num:
        return int(m_num.group(1))
    return None


_FLAT_SUBSTAT_MAX = {
    '速度': 19.0,   # 六星副属性速度满 6 手理论极限 18.0；带角标 [1..5] 粘连时最小 51
    '防御': 35.0,   # 六星副属性小防御满 6 手理论极限 30.0；带角标粘连时最小 81
    '攻击': 175.0,  # 六星副属性小攻击满 6 手理论极限 162.0；带角标粘连时最小 431
    '生命': 720.0,  # 六星副属性小生命满 6 手理论极限 684.0；带角标粘连时最小 1821
}


def _strip_glued_roll_badge(attr: str, raw_v: str, val: float) -> float:
    """去除「御魂强化」右侧面板中紧贴在非百分比副属性数值后的强化次数角标 [1..5]。

    实机 OCR 观测：如 `攻击 +50` 强化 1 次后角标 `1` 紧贴数字会被识成 `+501`，
    `速度 +6` 强化 1 次会被识成 `+61`。由于六星副属性绝对上限与粘连后的值区间完全不重叠，
    可无误伤精确剥离末尾角标位。
    """
    limit = _FLAT_SUBSTAT_MAX.get(attr)
    if limit is None or val <= limit:
        return val
    if raw_v.isdigit() and len(raw_v) >= 2 and raw_v[-1] in '12345':
        stripped = float(raw_v[:-1])
        if stripped <= limit:
            return stripped
    return val


def parse_soul_panel_ocr(lines: list[str]) -> SoulSnapshot:
    """解析游戏内御魂详情/强化弹窗左侧属性面板的 OCR 行列表。"""
    snap = SoulSnapshot(raw_lines=[str(x).strip() for x in (lines or []) if str(x).strip()])
    stat_pairs: list[tuple[str, float, bool, str]] = []

    stat_rx = re.compile(
        r'(攻击加成|生命加成|防御加成|暴击伤害|效果命中|效果抵抗|攻击|生命|防御|速度|暴击|暴伤)\s*\+?(\d+(?:\.\d+)?)(%?)'
    )
    level_rx = re.compile(r'\+\s*(\d{1,2})\b')
    enh_lv_rx = re.compile(r'强化等级\s*(\d{1,2})')

    in_set_effect = False
    for text in snap.raw_lines:
        # 1. 套装名
        if not snap.set_name:
            for sname in KNOWN_SOUL_SETS:
                if sname in text:
                    snap.set_name = sname
                    break
        # 2. 号位（如 "伍号位" / "贰号位" / "2号位" / "破势·贰"）
        if snap.slot == 0:
            m_slot = re.search(r'([壹贰叁肆伍陆一二三四五六1-6])\s*号位', text)
            if not m_slot:
                m_slot = re.search(r'[·•]\s*([壹贰叁肆伍陆1-6])', text)
            if m_slot:
                snap.slot = SLOT_CN_MAP.get(m_slot.group(1), 0)
        # 3. 强化等级（支持 "+0" ~ "+15" 以及强化界面 "强化等级 0"）
        m_elv = enh_lv_rx.search(text)
        if m_elv:
            lv = int(m_elv.group(1))
            if 0 <= lv <= 15:
                snap.level = lv
        else:
            m_lv = level_rx.search(text)
            if m_lv and not stat_rx.search(text):
                lv = int(m_lv.group(1))
                if 0 <= lv <= 15:
                    snap.level = lv
        # 遇到套装说明区（如 "2件套属性:攻击加成15%" / "4件套效果"）停止解析属性行，防串入副属性！
        if any(tag in text for tag in ('2件套', '4件套', '两件套', '四件套', '套装属性', '套装效果')):
            in_set_effect = True
            continue
        if in_set_effect:
            continue
        # 4. 属性键值对（按顺序第一条视为主属性，后续 2~4 条为副属性）
        for m in stat_rx.finditer(text):
            raw_k, raw_v, pct = m.group(1), m.group(2), m.group(3)
            is_pct = bool(pct) or raw_k in ('暴击', '暴击伤害', '暴伤', '效果命中', '效果抵抗', '攻击加成', '生命加成', '防御加成')
            attr = normalize_attr_name(raw_k, is_percent=is_pct)
            val = float(raw_v)
            stat_pairs.append((attr, val, is_pct, raw_v))

    if stat_pairs:
        snap.main_attr, snap.main_val, _, _ = stat_pairs[0]
        for attr, val, is_pct, raw_v in stat_pairs[1:]:
            # 防止主属性行重复识别；副属性最多 4 条（加上首领御魂固有属性最多 5 条）
            if len(snap.substats) >= 5:
                break
            if not is_pct:
                val = _strip_glued_roll_badge(attr, raw_v, val)
            if attr in snap.substats:
                snap.substats[attr] = round(snap.substats[attr] + val, 3)
            else:
                snap.substats[attr] = val
    return snap


def load_workbench_draft(config: SoulEnhanceConfig, store=None) -> dict[str, Any]:
    """从 OAS 工作台读取最新「强化草稿」+ 用户标记的 `plan_strengthen` 清单。

    若工作台暂无草稿且 `auto_draft_if_empty=True`，则实时调用工作台评分引擎筛选未强化高分坯子。
    """
    if store is None:
        from tasks.Workbench.store import Store
        store = Store().for_profile()

    targets: list[DraftTarget] = []
    source = 'workbench_draft'

    # 1) 最新一条 strengthen 草稿
    tasks = store.tasks(limit=0)
    for row in reversed(tasks):
        if isinstance(row, dict) and row.get('kind') == 'strengthen' and row.get('items'):
            for it in row['items']:
                if not isinstance(it, dict):
                    continue
                targets.append(DraftTarget(
                    set_name=str(it.get('set') or '').strip(),
                    slot=int(it.get('slot') or 0),
                    main_attr=normalize_attr_name(str(it.get('main') or ''), is_percent=False),
                    level=int(it.get('level') or 0),
                    score=float(it.get('score') or 0.0),
                    idx=int(it.get('idx') if it.get('idx') is not None else -1),
                ))
            break

    # 2) 合入工作台手工标记为 plan_strengthen 的御魂
    try:
        decisions = store.decisions() or {}
        inventory = store.souls() or []
        if decisions and inventory:
            from tasks.Workbench.engine import normalize_soul
            by_key = {str(s.get('internal_id') or s.get('soul_key') or i): (i, s) for i, s in enumerate(inventory)}
            for k, dec in decisions.items():
                val = dec.get('decision') if isinstance(dec, dict) else dec
                if val != 'plan_strengthen':
                    continue
                hit = by_key.get(str(k))
                if not hit:
                    continue
                idx, raw = hit
                ns = normalize_soul(raw)
                if int(ns.get('level') or 0) >= int(config.target_level):
                    continue
                targets.append(DraftTarget(
                    set_name=str(ns.get('set_id') or '').strip(),
                    slot=int(ns.get('slot') or 0),
                    main_attr=normalize_attr_name(str(ns.get('main_attribute') or '')),
                    level=int(ns.get('level') or 0),
                    score=80.0,
                    idx=idx,
                ))
    except Exception:  # noqa: BLE001
        inventory = []

    # 3) 若草稿仍为空且允许自动生成：优先按工作台「胚子准入」admission_report 挑 +0 准入坯，再按高潜副属性补齐
    if not targets and config.auto_draft_if_empty:
        source = 'workbench_auto_admission'
        try:
            from tasks.Workbench import features as F
            from tasks.Workbench.engine import Catalog, normalize_soul

            if not inventory:
                inventory = store.souls() or []
            if inventory:
                std_id = resolve_standard_id(config.maturity_tier)
                rep = F.admission_report(inventory, standard_id=std_id, catalog=Catalog())
                limit_n = max(50, int(config.max_enhance_count) * 3)
                for row in rep.get('rows') or []:
                    if int(row.get('matched') or 0) <= 0:
                        continue
                    idx = int(row.get('idx', -1))
                    if not (0 <= idx < len(inventory)):
                        continue
                    raw = inventory[idx]
                    if raw.get('locked'):
                        continue
                    ns = normalize_soul(raw)
                    if int(ns.get('level') or 0) >= int(config.target_level):
                        continue
                    if int(ns.get('quality') or 6) < 6:
                        continue
                    targets.append(DraftTarget(
                        set_name=str(ns.get('set_id') or '').strip(),
                        slot=int(ns.get('slot') or 0),
                        main_attr=normalize_attr_name(str(ns.get('main_attribute') or '')),
                        level=int(ns.get('level') or 0),
                        score=float(row.get('matched') or 1) * 30.0,
                        idx=idx,
                    ))
                    if len(targets) >= limit_n:
                        break
                # 兜底：若当前工作台档案内没有命中严格准入规则的 +0 坯，按本地高潜副属性（带速度或双有效输出腿）生成候选
                if not targets:
                    source = 'workbench_auto_potential'
                    for idx, raw in enumerate(inventory):
                        if raw.get('locked'):
                            continue
                        ns = normalize_soul(raw)
                        if int(ns.get('level') or 0) >= int(config.target_level) or int(ns.get('quality') or 6) < 6:
                            continue
                        subs = {normalize_attr_name(k): float(v) for k, v in (ns.get('substats') or {}).items()}
                        main_cn = normalize_attr_name(str(ns.get('main_attribute') or ''))
                        slot = int(ns.get('slot') or 0)
                        has_spd = subs.get('速度', 0.0) >= 2.0
                        dps_cnt = len(set(subs) & DPS_VALID_SUBS)
                        if has_spd or dps_cnt >= int(config.min_valid_substats):
                            targets.append(DraftTarget(
                                set_name=str(ns.get('set_id') or '').strip(),
                                slot=slot,
                                main_attr=main_cn,
                                level=int(ns.get('level') or 0),
                                score=75.0 if has_spd else 65.0,
                                idx=idx,
                            ))
                            if len(targets) >= limit_n:
                                break
        except Exception:  # noqa: BLE001
            pass

    # 过滤用户指定的套装/号位
    allowed_sets = {s.strip() for s in re.split(r'[,，\s]+', config.sets_filter or '') if s.strip()}
    allowed_slots = {int(s) for s in re.findall(r'[1-6]', config.slots_filter or '')}
    if allowed_sets:
        targets = [t for t in targets if t.set_name in allowed_sets]
    if allowed_slots:
        targets = [t for t in targets if t.slot in allowed_slots]

    if source.startswith('workbench_auto'):
        targets.sort(key=lambda t: (-t.score, t.slot, t.set_name))

    return {
        'source': source,
        'count': len(targets),
        'targets': targets,
    }


def match_draft_target(snap: SoulSnapshot, targets: list[DraftTarget]) -> DraftTarget | None:
    """检查当前游戏界面选中的御魂是否命中未消费的工作台强化草稿项。"""
    for t in targets:
        if t.matched:
            continue
        if t.set_name and snap.set_name and t.set_name != snap.set_name:
            continue
        if t.slot and snap.slot and t.slot != snap.slot:
            continue
        if t.main_attr and snap.main_attr and t.main_attr != snap.main_attr:
            continue
        if snap.level > t.level + 2:
            continue
        return t
    return None


def snapshot_to_workbench_soul(snap: SoulSnapshot, rolls_map: dict[str, int] | None = None,
                               initial_legs: int | None = None) -> dict[str, Any]:
    """将游戏内 OCR 读出的 SoulSnapshot 转为平安志 RuleEngine 标准御魂结构。"""
    from tasks.Workbench.engine import normalize_attr, normalize_soul
    raw = {
        'set_id': snap.set_name,
        'slot': int(snap.slot or 0),
        'main_attribute': normalize_attr(snap.main_attr),
        'main_value': float(snap.main_val or 0.0),
        'substats': {normalize_attr(k): float(v) for k, v in (snap.substats or {}).items()},
        'initial_substat_count': int(initial_legs if initial_legs is not None else snap.sub_count),
        'level': int(snap.level or 0),
        'quality': 6,
        'rolls': dict(rolls_map or {}),
    }
    return normalize_soul(raw)


def update_rolls_map(prev: SoulSnapshot, curr: SoulSnapshot,
                     rolls_map: dict[str, int] | None = None) -> tuple[dict[str, int], dict[str, float]]:
    """对比强化前后属性，计算本次增幅并累计每条副属性的强化手数（3腿开第4条记0手）。"""
    from tasks.Workbench.engine import normalize_attr
    updated = dict(rolls_map or {})
    gained: dict[str, float] = {}
    for k, v in curr.substats.items():
        old_v = prev.substats.get(k)
        if old_v is None:
            # 3 腿胚升 +3 新开出的第 4 条属性：记入 gained 供展示，但不算强化加手（基础即 1+0）
            if float(v) > 0.05:
                gained[k] = round(float(v), 3)
            continue
        diff = round(float(v) - float(old_v), 3)
        if diff > 0.05:
            gained[k] = diff
            en_k = normalize_attr(k)
            updated[en_k] = int(updated.get(en_k, 0)) + 1
    return updated, gained


def _tier_score_lines(tier: MaturityTier | str | None, keep_score: float,
                      observe_score: float) -> tuple[float, float]:
    """返回 (止损最低理论上限线, 达标上锁线)，对齐平安志 50/60(玉)/70(金)/75(彩)。"""
    val = tier.value if hasattr(tier, 'value') else str(tier or MaturityTier.MEDIUM.value)
    if val == MaturityTier.LOW.value:
        return observe_score, max(observe_score + 10.0, 60.0)
    if val == MaturityTier.HIGH.value:
        return keep_score, max(keep_score + 5.0, 75.0)
    # medium（主流推荐）：60 分玉线止损，70 分金线上锁
    return max(observe_score + 10.0, 60.0), keep_score


def evaluate_workbench_admission(snap: SoulSnapshot, cfg: SoulEnhanceConfig) -> dict[str, Any]:
    """使用平安志（铁血战士胖虎 v16）28 条规则进行严格胚子准入判定。"""
    engine = get_rule_engine(cfg.maturity_tier)
    soul = snapshot_to_workbench_soul(snap, rolls_map={}, initial_legs=snap.sub_count)
    matched_rules = [r for r in engine.rules if r.matches_admission(soul)]
    if matched_rules:
        names = ' / '.join(str(r.name or r.id) for r in matched_rules[:3])
        return {
            'admit': True,
            'reason': f'命中平安志准入规则[{names}]',
            'mode_used': StrategyPreset.WORKBENCH.value,
            'draft': None,
            'rules': [r.id for r in matched_rules],
        }
    return {
        'admit': False,
        'reason': f'未命中平安志({cfg.maturity_tier.value if hasattr(cfg.maturity_tier, "value") else cfg.maturity_tier}) 28 条准入规则',
        'mode_used': StrategyPreset.WORKBENCH.value,
        'draft': None,
        'rules': [],
    }


def evaluate_workbench_step(curr: SoulSnapshot, rolls_map: dict[str, int],
                            cfg: SoulEnhanceConfig,
                            initial_legs: int | None = None,
                            gained: dict[str, float] | None = None,
                            smart_profile: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """基于平安志 28 条规则计算「当前分 + 剩手数理论最高上限分」，并叠加账号动态画像修正，执行数学止损。

    返回 None 表示当前御魂未命中任何平安志规则，由调用方自动回退到通用策略判定。
    """
    engine = get_rule_engine(cfg.maturity_tier)
    soul = snapshot_to_workbench_soul(curr, rolls_map=rolls_map, initial_legs=initial_legs)
    cands = engine.candidates(soul)
    if not cands:
        return None

    from tasks.Workbench.engine import normalize_attr

    stop_action = 'stop_discard' if cfg.stop_loss_action == StopLossAction.DISCARD else 'stop_skip'
    remaining_to_15 = max(0, (15 - int(curr.level)) // 3)
    sub_keys = set(soul['substats'].keys()) | set(soul.get('fixed_attrs') or [])

    # 区分纯赌速规则（head-embryo / speed-embryo-four：只看 speed 且无 generalAttributes）
    non_pure_speed = []
    has_pure_speed_rule = False
    for c in cands:
        rule = c['rule']
        core = {normalize_attr(x) for x in (rule.scoring.get('coreAttributes') or [])}
        general = {normalize_attr(x) for x in (rule.scoring.get('generalAttributes') or [])}
        cw = float(rule.scoring.get('coreAttributeWeight', 10))
        gw = float(rule.scoring.get('generalAttributeWeight', 5))
        keep_sc = float(rule.scoring.get('keepScore', 70))
        obs_sc = float(rule.scoring.get('observeScore', 50))
        if core == {'speed'} and not general:
            has_pure_speed_rule = True
            continue
        if len(soul['substats']) < 4:
            best_gain = cw
        elif sub_keys & core:
            best_gain = cw
        elif sub_keys & general:
            best_gain = gw
        else:
            best_gain = 0.0
        cur_sc = float(c['score'])
        max_pos = round(cur_sc + remaining_to_15 * best_gain, 2)
        non_pure_speed.append({
            'rule_name': str(c['rule_name'] or c['rule_id']),
            'current_score': round(cur_sc, 2),
            'max_possible': max_pos,
            'keep_score': keep_sc,
            'observe_score': obs_sc,
        })

    # 先检查纯速度胚子规则（二号双速头 / 四腿速度胚）：
    # 1) 只要速度达标，绝不被无关的次级非速度规则（如仅把速度算5分的输出规则）误杀；
    # 2) 若速度没达标，仍允许被理论上限达标的输出/辅助规则（如暴伤/双暴）接住续命。
    speed_passed = False
    speed_fail_reason = ''
    if has_pure_speed_rule and curr.speed >= 2.0:
        thresholds = {
            3: float(cfg.speed_min_plus3),
            6: float(cfg.speed_min_plus6),
            9: float(cfg.speed_min_plus9),
            12: float(cfg.speed_min_plus12),
        }
        speed_passed = True
        for lv_mark in (12, 9, 6, 3):
            if curr.level >= lv_mark:
                need = thresholds[lv_mark]
                if curr.speed < need:
                    speed_passed = False
                    speed_fail_reason = f'平安志赌速止损：+{curr.level} 速度 {curr.speed:.2f} < 阈值 {need}'
                break

        if speed_passed:
            if curr.level >= int(cfg.target_level):
                good = curr.speed >= float(cfg.speed_min_plus12) if curr.level >= 12 else True
                act = 'finish_lock' if (good and cfg.auto_lock_good) else 'finish_keep'
                return {
                    'action': act,
                    'bad_rolls': 0,
                    'rolls_map': rolls_map,
                    'gained': gained or {},
                    'rule_name': '速度胚子规则',
                    'current_score': round(curr.speed, 2),
                    'max_possible': round(curr.speed + remaining_to_15 * 2.8, 2),
                    'reason': f'平安志赌速达标：+{curr.level} 速度 {curr.speed:.2f}',
                }
            return {
                'action': 'continue',
                'bad_rolls': 0,
                'rolls_map': rolls_map,
                'gained': gained or {},
                'rule_name': '速度胚子规则',
                'current_score': round(curr.speed, 2),
                'max_possible': round(curr.speed + remaining_to_15 * 2.8, 2),
                'reason': f'平安志赌速继续：+{curr.level} 速度 {curr.speed:.2f}',
            }

    if not non_pure_speed:
        if has_pure_speed_rule:
            return {
                'action': stop_action,
                'bad_rolls': 0,
                'rolls_map': rolls_map,
                'gained': gained or {},
                'rule_name': '速度胚子规则',
                'current_score': round(curr.speed, 2),
                'max_possible': round(curr.speed + remaining_to_15 * 2.8, 2),
                'reason': speed_fail_reason or f'平安志赌速止损：+{curr.level} 速度 {curr.speed:.2f}',
            }
        return None

    # 在所有命中的非纯速规则中，取「理论最高上限最高」的那条（绝不误杀极防/极攻/反堆等特殊胚）
    non_pure_speed.sort(key=lambda r: (-r['max_possible'], -r['current_score']))
    best = non_pure_speed[0]
    base_stop_line, base_lock_line = _tier_score_lines(cfg.maturity_tier, best['keep_score'], best['observe_score'])

    adj_delta = 0.0
    adj_tag = ''
    if smart_profile:
        from tasks.SoulEnhance.advisor import resolve_soul_adjustment
        adj = resolve_soul_adjustment(curr.set_name, curr.slot, curr.main_attr, smart_profile)
        adj_delta = float(adj.get('delta') or 0.0)
        adj_tag = str(adj.get('tag') or '')

    stop_line = max(45.0, min(85.0, round(base_stop_line + adj_delta, 1)))
    lock_line = max(stop_line + 5.0, min(90.0, round(base_lock_line + adj_delta, 1)))
    tag_suffix = f' {adj_tag}' if adj_tag else ''

    # 数学上限止损：就算剩下手数全中核心属性，最终得分也够不到当前练度（叠加账号动态修正后）留存线
    if best['max_possible'] < stop_line:
        return {
            'action': stop_action,
            'bad_rolls': 0,
            'rolls_map': rolls_map,
            'gained': gained or {},
            'rule_name': best['rule_name'],
            'current_score': best['current_score'],
            'max_possible': best['max_possible'],
            'profile_delta': adj_delta,
            'reason': (
                f"平安志数学止损[{best['rule_name']}]：+{curr.level} 当前 {best['current_score']:.0f} 分，"
                f"剩 {remaining_to_15} 手理论上限 {best['max_possible']:.0f} 分 < 留存线 {stop_line:.0f} 分{tag_suffix}"
            ),
        }

    if curr.level >= int(cfg.target_level):
        if curr.level >= 15:
            if best['current_score'] >= lock_line:
                act = 'finish_lock' if cfg.auto_lock_good else 'finish_keep'
            elif best['current_score'] >= stop_line:
                act = 'finish_keep'
            else:
                act = stop_action
            return {
                'action': act,
                'bad_rolls': 0,
                'rolls_map': rolls_map,
                'gained': gained or {},
                'rule_name': best['rule_name'],
                'current_score': best['current_score'],
                'max_possible': best['max_possible'],
                'profile_delta': adj_delta,
                'reason': (
                    f"平安志终评[{best['rule_name']}]：+15 最终 {best['current_score']:.0f} 分 "
                    f"(留存线 {stop_line:.0f} / 上锁线 {lock_line:.0f}){tag_suffix}"
                ),
            }
        # 若用户设了阶梯试探目标（如 +6 / +9），能活着走到这里说明理论上限达标
        act = 'finish_lock' if (cfg.auto_lock_good and best['max_possible'] >= lock_line) else 'finish_keep'
        return {
            'action': act,
            'bad_rolls': 0,
            'rolls_map': rolls_map,
            'gained': gained or {},
            'rule_name': best['rule_name'],
            'current_score': best['current_score'],
            'max_possible': best['max_possible'],
            'profile_delta': adj_delta,
            'reason': (
                f"平安志试探达标[{best['rule_name']}]：+{curr.level} 当前 {best['current_score']:.0f} 分"
                f"（理论上限 {best['max_possible']:.0f} 分）{tag_suffix}"
            ),
        }

    return {
        'action': 'continue',
        'bad_rolls': 0,
        'rolls_map': rolls_map,
        'gained': gained or {},
        'rule_name': best['rule_name'],
        'current_score': best['current_score'],
        'max_possible': best['max_possible'],
        'profile_delta': adj_delta,
        'reason': (
            f"平安志继续[{best['rule_name']}]：+{curr.level} 当前 {best['current_score']:.0f} 分，"
            f"理论上限 {best['max_possible']:.0f} 分 >= 留存线 {stop_line:.0f} 分{tag_suffix}"
        ),
    }


def _resolve_strategy(snap: SoulSnapshot, cfg: SoulEnhanceConfig) -> str:
    st = cfg.strategy.value if hasattr(cfg.strategy, 'value') else str(cfg.strategy)
    if st != StrategyPreset.AUTO.value:
        return st
    # 自动识别：带速度副属性且在非纯输出主属性（或二号位速度）优先赌速；6号暴击/暴伤或主攻带双暴优先输出
    if snap.speed >= 2.0 and (snap.slot == 2 and snap.main_attr == '速度'):
        return StrategyPreset.SPEED.value
    dps_hits = len(set(snap.substats) & DPS_VALID_SUBS)
    if snap.slot == 6 and snap.main_attr in ('暴击', '暴击伤害') and dps_hits >= 1:
        return StrategyPreset.DPS.value
    if snap.speed >= 2.0 and dps_hits <= 1:
        return StrategyPreset.SPEED.value
    if dps_hits >= 2 and (not snap.slot or snap.main_attr in DPS_MAIN_BY_SLOT.get(snap.slot, {snap.main_attr})):
        return StrategyPreset.DPS.value
    if snap.speed >= 2.0:
        return StrategyPreset.SPEED.value
    return StrategyPreset.SUPPORT.value


def evaluate_admission(snap: SoulSnapshot, cfg: SoulEnhanceConfig,
                       draft_targets: list[DraftTarget] | None = None,
                       smart_profile: dict[str, Any] | None = None) -> dict[str, Any]:
    """判断一颗未满级坯子是否通过准入、值得开始强化（支持叠加账号动态画像）。"""
    if snap.level >= int(cfg.target_level):
        return {'admit': False, 'reason': f'已达目标等级 +{snap.level}', 'mode_used': 'skip', 'draft': None}

    allowed_sets = {s.strip() for s in re.split(r'[,，\s]+', cfg.sets_filter or '') if s.strip()}
    allowed_slots = {int(s) for s in re.findall(r'[1-6]', cfg.slots_filter or '')}
    if allowed_sets and snap.set_name and snap.set_name not in allowed_sets:
        return {'admit': False, 'reason': f'套装 {snap.set_name} 不在筛选范围内', 'mode_used': 'filter', 'draft': None}
    if allowed_slots and snap.slot and snap.slot not in allowed_slots:
        return {'admit': False, 'reason': f'{snap.slot} 号位不在筛选范围内', 'mode_used': 'filter', 'draft': None}

    adj_delta = 0.0
    adj_tag = ''
    if smart_profile and snap.set_name:
        from tasks.SoulEnhance.advisor import resolve_soul_adjustment
        adj = resolve_soul_adjustment(snap.set_name, snap.slot, snap.main_attr, smart_profile)
        adj_delta = float(adj.get('delta') or 0.0)
        adj_tag = str(adj.get('tag') or '')

    mode_val = cfg.mode.value if hasattr(cfg.mode, 'value') else str(cfg.mode)
    if draft_targets is not None and mode_val in ('workbench_draft', 'hybrid'):
        hit = match_draft_target(snap, draft_targets)
        if hit is not None:
            strat = _resolve_strategy(snap, cfg)
            return {
                'admit': True,
                'reason': f'命中工作台强化草稿 ({hit.set_name} {hit.slot}号 {hit.main_attr}, 评分 {hit.score:.1f})'
                          + (f' {adj_tag}' if adj_tag else ''),
                'mode_used': strat,
                'draft': hit,
            }
        if mode_val == 'workbench_draft':
            return {'admit': False, 'reason': '未命中工作台强化草稿清单', 'mode_used': 'draft_miss', 'draft': None}

    # 账号动态画像严重溢出保护：对已严重溢出(delta >= +6)的套装/号位，非满4腿且不带速度的普通胚直接跳过省金币
    if adj_delta >= 6.0 and snap.sub_count < 4 and snap.speed < 2.0:
        return {
            'admit': False,
            'reason': f'动态画像跳过非满腿溢出胚({snap.sub_count}腿无速) {adj_tag}',
            'mode_used': 'profile_overflow',
            'draft': None,
        }

    # 阶梯规则准入判定
    if cfg.require_4_lines and snap.sub_count < 4:
        return {'admit': False, 'reason': f'非满腿({snap.sub_count}条)，要求 4 条副属性', 'mode_used': 'lines', 'draft': None}

    strat = _resolve_strategy(snap, cfg)
    if strat == StrategyPreset.WORKBENCH.value:
        wb = evaluate_workbench_admission(snap, cfg)
        if wb['admit'] and adj_tag:
            wb['reason'] = f"{wb['reason']} {adj_tag}"
        return wb

    if strat == StrategyPreset.SPEED.value:
        if snap.speed >= 2.0:
            return {'admit': True, 'reason': f'赌速准入：初始速度 +{snap.speed}', 'mode_used': 'speed', 'draft': None}
        return {'admit': False, 'reason': '赌速模式要求初始带速度副属性', 'mode_used': 'speed', 'draft': None}

    if strat == StrategyPreset.DPS.value:
        valid_main = not snap.slot or snap.main_attr in DPS_MAIN_BY_SLOT.get(snap.slot, {snap.main_attr})
        valid_cnt = len(set(snap.substats) & DPS_VALID_SUBS)
        if valid_main and valid_cnt >= int(cfg.min_valid_substats):
            return {'admit': True, 'reason': f'输出坯准入：有效腿 {valid_cnt} 条', 'mode_used': 'dps', 'draft': None}
        return {'admit': False, 'reason': f'输出坯不达标（主={snap.main_attr}, 有效腿={valid_cnt}）', 'mode_used': 'dps', 'draft': None}

    # support 通用有效腿准入
    valid_cnt = len(set(snap.substats) & (SUPPORT_VALID_SUBS | DPS_VALID_SUBS))
    if valid_cnt >= int(cfg.min_valid_substats):
        return {'admit': True, 'reason': f'辅助/通用坯准入：有效腿 {valid_cnt} 条', 'mode_used': strat, 'draft': None}
    return {'admit': False, 'reason': f'有效副属性仅 {valid_cnt} 条，未达准入线 {cfg.min_valid_substats}', 'mode_used': strat, 'draft': None}


def decide_after_step(prev: SoulSnapshot, curr: SoulSnapshot, strategy: str,
                      bad_rolls_so_far: int, cfg: SoulEnhanceConfig,
                      rolls_map: dict[str, int] | None = None,
                      initial_legs: int | None = None,
                      smart_profile: dict[str, Any] | None = None) -> dict[str, Any]:
    """在每升 3 级后，对比强化前后副属性，决定继续强化 / 达标上锁 / 歪了止损标弃置。"""
    updated_rolls, gained = update_rolls_map(prev, curr, rolls_map)

    stop_action = 'stop_discard' if cfg.stop_loss_action == StopLossAction.DISCARD else 'stop_skip'

    # 若关闭阶梯止损（草稿直拉模式），一路拉到目标等级即可
    if not cfg.enable_step_stop_loss:
        if curr.level >= int(cfg.target_level):
            act = 'finish_lock' if cfg.auto_lock_good else 'finish_keep'
            return {'action': act, 'bad_rolls': bad_rolls_so_far, 'rolls_map': updated_rolls,
                    'gained': gained, 'reason': f'直拉到达 +{curr.level} 完成'}
        return {'action': 'continue', 'bad_rolls': bad_rolls_so_far, 'rolls_map': updated_rolls,
                'gained': gained, 'reason': f'直拉继续 (+{curr.level} -> +{cfg.target_level})'}

    # 平安志 28 条规则 + 理论上限数学止损 + 账号动态画像修正
    if strategy == StrategyPreset.WORKBENCH.value:
        wb_res = evaluate_workbench_step(
            curr, updated_rolls, cfg,
            initial_legs=initial_legs, gained=gained, smart_profile=smart_profile,
        )
        if wb_res is not None:
            return wb_res
        # 未命中 28 条规则时自动回退到通用策略（赌速/输出/辅助）
        strategy = _resolve_strategy(
            curr,
            cfg.model_copy(update={'strategy': StrategyPreset.AUTO}),
        )

    adj_delta = 0.0
    adj_tag = ''
    if smart_profile and curr.set_name:
        from tasks.SoulEnhance.advisor import resolve_soul_adjustment
        adj = resolve_soul_adjustment(curr.set_name, curr.slot, curr.main_attr, smart_profile)
        adj_delta = float(adj.get('delta') or 0.0)
        adj_tag = str(adj.get('tag') or '')
    tag_suffix = f' {adj_tag}' if adj_tag else ''

    valid_set = (
        SPEED_VALID_SUBS if strategy == 'speed'
        else (DPS_VALID_SUBS if strategy == 'dps' else SUPPORT_VALID_SUBS)
    )
    hit_valid = any(k in valid_set for k in gained)
    # 满 4 条后（或有增幅但全在有效集合外）算一次歪腿；3腿升+3补出第4条若是有效属性不算歪
    new_bad = bad_rolls_so_far + (0 if (hit_valid or not gained) else 1)

    # 赌速止损线检查
    if strategy == 'speed':
        thresholds = {
            3: float(cfg.speed_min_plus3),
            6: float(cfg.speed_min_plus6),
            9: float(cfg.speed_min_plus9),
            12: float(cfg.speed_min_plus12),
        }
        for lv_mark in (12, 9, 6, 3):
            if curr.level >= lv_mark:
                need = thresholds[lv_mark]
                if curr.speed < need:
                    return {
                        'action': stop_action,
                        'bad_rolls': new_bad,
                        'rolls_map': updated_rolls,
                        'gained': gained,
                        'reason': f'赌速止损：+{curr.level} 速度 {curr.speed:.2f} < 阈值 {need}',
                    }
                break
        if curr.level >= int(cfg.target_level):
            good = curr.speed >= float(cfg.speed_min_plus12)
            act = 'finish_lock' if (good and cfg.auto_lock_good) else 'finish_keep'
            return {'action': act, 'bad_rolls': new_bad, 'rolls_map': updated_rolls,
                    'gained': gained, 'reason': f'赌速成型：+{curr.level} 速度 {curr.speed:.2f}'}
        return {'action': 'continue', 'bad_rolls': new_bad, 'rolls_map': updated_rolls,
                'gained': gained, 'reason': f'赌速中腿：+{curr.level} 速度 {curr.speed:.2f}，继续冲'}

    # 输出 / 辅助歪腿次数止损（严重溢出套装自动收紧 1 次歪腿容忍）
    eff_max_bad = max(0, int(cfg.max_bad_rolls) - (1 if adj_delta >= 6.0 else 0))
    if new_bad > eff_max_bad:
        return {
            'action': stop_action,
            'bad_rolls': new_bad,
            'rolls_map': updated_rolls,
            'gained': gained,
            'reason': f'歪腿止损：+{curr.level} 累计歪 {new_bad} 次 > 上限 {eff_max_bad} (本次+{gained}){tag_suffix}',
        }

    if curr.level >= int(cfg.target_level):
        act = 'finish_lock' if (cfg.auto_lock_good and new_bad <= eff_max_bad) else 'finish_keep'
        return {'action': act, 'bad_rolls': new_bad, 'rolls_map': updated_rolls,
                'gained': gained, 'reason': f'强化达标：+{curr.level} (累计歪 {new_bad} 次){tag_suffix}'}

    return {'action': 'continue', 'bad_rolls': new_bad, 'rolls_map': updated_rolls,
            'gained': gained, 'reason': f'+{curr.level} 命中有效属性 {gained}，继续强化{tag_suffix}'}
