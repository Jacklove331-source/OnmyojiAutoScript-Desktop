# This Python file uses the following encoding: utf-8
"""自动批量强化御魂（SoulEnhance）离线全量回归自测。

覆盖：
  1. 配置注册（Soul Zones 御魂副本菜单下含 SoulEnhance，ConfigModel 与 Config('oas3') 正常加载）
  2. OCR 面板解析与分行聚合（套装/号位/等级/主属性/副属性百分比与固定值区分/金币解析）
  3. 工作台强化草稿加载与匹配（含空草稿自动评分生成与套装/号位筛选）
  4. 赌速阶梯止损（+3/+6/+9/+12 达标继续 / 歪了标弃置 / 极品上锁）
  5. 输出歪腿止损（允许歪 1 次，歪第 2 次立刻标弃置；关闭止损时草稿直拉 +15）
  6. ScriptTask 端到端 Mock 执行器验证：
     - dry_run 试跑模式 0 次强化/弃置/锁定点击
     - 金币低于安全保留线立即熔断
     - 狗粮耗尽安全停机
     - 歪腿自动标弃置 + 成型自动上锁 + 草稿消费计数
"""
from __future__ import annotations

import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from module.config.config import Config  # noqa: E402
from module.config.config_menu import ConfigMenu  # noqa: E402
from module.config.config_model import ConfigModel  # noqa: E402
from tasks.SoulEnhance import evaluator as EV  # noqa: E402
from tasks.SoulEnhance.config import (  # noqa: E402
    EnhanceMode,
    MaturityTier,
    SoulEnhanceConfig,
    StopLossAction,
    StrategyPreset,
)
from tasks.SoulEnhance.script_task import ScriptTask, group_boxed_ocr_lines  # noqa: E402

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


class _MockSoulTask(ScriptTask):
    """离线端到端测试用 Mock 执行器，不连接真实模拟器。"""

    GRID_COLS = (100, 200)
    GRID_ROWS = (200,)

    def __init__(self, gold: int, souls_seq: list[tuple[EV.SoulSnapshot, bool]],
                 enhance_steps: dict[tuple[str, int], list[EV.SoulSnapshot]] | None = None,
                 fodder_empty: bool = False):
        self.gold = gold
        self.souls_seq = list(souls_seq)
        self.soul_cursor = -1
        self.enhance_steps = enhance_steps or {}
        self.fodder_empty = fodder_empty
        self.in_enhance = False
        self.current_key: tuple[str, int] | None = None
        self.current_step_idx = 0
        self.clicks: list[str] = []
        self.locked_count = 0
        self.discarded_count = 0

    def screenshot(self):
        return None

    def _wait_enhance_anim(self) -> None:
        return None

    def _dismiss_enhance_result(self) -> None:
        return None

    def _click_xy(self, x: int, y: int, name: str = 'se_tap', wait_after: float = 0.0) -> None:
        self.clicks.append(name)
        if name == 'se_grid_slot':
            self.soul_cursor += 1
            self.in_enhance = False
            self.current_step_idx = 0

    def _swipe_grid_page(self) -> None:
        self.clicks.append('swipe')

    def _read_gold(self) -> int | None:
        return self.gold

    def _feed_to_level(self, next_lv: int) -> bool:
        return not self.fodder_empty

    def _close_enhance_dialog(self) -> None:
        self.in_enhance = False

    def _dismiss_confirm_if_any(self) -> None:
        return None

    def _mark_lock(self) -> bool:
        self.locked_count += 1
        self.clicks.append('se_lock')
        self.in_enhance = False
        return True

    def _mark_discard(self) -> bool:
        self.discarded_count += 1
        self.clicks.append('se_discard')
        self.in_enhance = False
        return True

    def _read_selected_soul(self, in_enhance_dialog: bool = False) -> tuple[EV.SoulSnapshot, bool]:
        if in_enhance_dialog and self.current_key in self.enhance_steps:
            seq = self.enhance_steps[self.current_key]
            idx = min(self.current_step_idx, len(seq) - 1)
            return seq[idx], False
        if 0 <= self.soul_cursor < len(self.souls_seq):
            snap, locked = self.souls_seq[self.soul_cursor]
            self.current_key = (snap.set_name, snap.slot)
            return snap, locked
        return EV.SoulSnapshot(), False

    def _find_and_click_text(self, box_xyxy, keywords, name='se_click', wait_after=0.0) -> bool:
        self.clicks.append(name)
        if name == 'se_enter_enh':
            self.in_enhance = True
            self.current_step_idx = 0
            return True
        if name == 'se_auto_feed':
            return True
        if name == 'se_do_enhance':
            self.current_step_idx += 1
            return True
        return False


def main() -> int:
    # 1. 菜单与配置模型注册验证（必须位于 Soul Zones 御魂副本下）
    menu = ConfigMenu().menu
    check('menu.in_soul_zones', 'SoulEnhance' in menu.get('Soul Zones', []), str(menu.get('Soul Zones')))
    model = ConfigModel()
    check('model.has_soul_enhance', hasattr(model, 'soul_enhance'))
    cfg = model.soul_enhance.soul_enhance_config
    check('config.default_draft_mode', cfg.mode == EnhanceMode.WORKBENCH_DRAFT)
    check('config.default_discard_action', cfg.stop_loss_action == StopLossAction.DISCARD)

    # 验证真实 oas3 配置可无痛加载 soul_enhance 字段（只读不保存）
    oas3_cfg = Config('oas3')
    check('config.oas3_loads_soul_enhance', hasattr(oas3_cfg.model, 'soul_enhance'))

    # 2. 金币、分行聚合与御魂属性 OCR 解析
    check('ocr.gold_wan', EV.parse_gold_text(['1285.6万']) == 12856000)
    check('ocr.gold_plain', EV.parse_gold_text(['9,850,120']) == 9850120)
    fake_boxes = [
        SimpleNamespace(ocr_text='暴击伤害', box=[[10, 100], [90, 100], [90, 120], [10, 120]]),
        SimpleNamespace(ocr_text='+4%', box=[[220, 102], [260, 102], [260, 122], [220, 122]]),
        SimpleNamespace(ocr_text='速度', box=[[10, 140], [60, 140], [60, 160], [10, 160]]),
        SimpleNamespace(ocr_text='+2.7', box=[[220, 141], [260, 141], [260, 161], [220, 161]]),
    ]
    merged_lines = group_boxed_ocr_lines(fake_boxes)
    check('ocr.group_same_row', merged_lines == ['暴击伤害 +4%', '速度 +2.7'], str(merged_lines))

    snap0 = EV.parse_soul_panel_ocr([
        '破势·陆',
        '+0',
        '暴击 +10%',
        '暴击伤害 +4%',
        '速度 +2.6',
        '攻击加成 +3%',
        '生命 +114',
    ])
    check('ocr.set_and_slot', snap0.set_name == '破势' and snap0.slot == 6 and snap0.level == 0, str(snap0))
    check('ocr.main_stat', snap0.main_attr == '暴击' and snap0.main_val == 10.0, str(snap0))
    check(
        'ocr.substats_parsed',
        snap0.substats.get('暴击伤害') == 4.0 and snap0.substats.get('速度') == 2.6
        and snap0.substats.get('攻击加成') == 3.0 and snap0.substats.get('生命') == 114.0,
        str(snap0.substats),
    )

    # 2b. 「御魂强化」右侧面板非百分比副属性角标 [1..5] 粘连剥离（主属性不受影响）
    enh_badge = EV.parse_soul_panel_ocr([
        '强化等级 15',
        '0/0',
        '生命 +2052',
        '攻击 +501 速度 +113',
        '防御 +102 生命 +2281',
    ])
    check(
        'ocr.strip_glued_roll_badge',
        enh_badge.level == 15 and enh_badge.main_attr == '生命' and enh_badge.main_val == 2052.0
        and enh_badge.substats.get('攻击') == 50.0 and enh_badge.substats.get('速度') == 11.0
        and enh_badge.substats.get('防御') == 10.0 and enh_badge.substats.get('生命') == 228.0,
        f'main={enh_badge.main_attr}:{enh_badge.main_val} subs={enh_badge.substats}',
    )

    # 3. 工作台强化草稿加载与匹配（实测本机真实 Store 数据）
    draft_info = EV.load_workbench_draft(cfg)
    check('draft.loaded_real_workbench', draft_info['count'] > 0, str(draft_info['source']))
    sample_target = EV.DraftTarget(set_name='破势', slot=6, main_attr='暴击', level=0, score=88.5)
    admit_hit = EV.evaluate_admission(snap0, cfg, draft_targets=[sample_target])
    check('draft.admit_match', admit_hit['admit'] and admit_hit['draft'] is sample_target, str(admit_hit))
    other_target = EV.DraftTarget(set_name='招财猫', slot=2, main_attr='速度', level=0, score=90.0)
    admit_miss = EV.evaluate_admission(snap0, cfg, draft_targets=[other_target])
    check('draft.reject_unlisted', not admit_miss['admit'], str(admit_miss))

    # 4. 赌速阶梯止损测试
    speed_cfg = SoulEnhanceConfig(
        mode=EnhanceMode.STEP_STOP_LOSS,
        strategy=StrategyPreset.SPEED,
        enable_step_stop_loss=True,
        stop_loss_action=StopLossAction.DISCARD,
        target_level=15,
    )
    spd0 = EV.SoulSnapshot(set_name='招财猫', slot=2, level=0, main_attr='速度', substats={'速度': 2.7, '生命': 110})
    spd3_ok = EV.SoulSnapshot(set_name='招财猫', slot=2, level=3, main_attr='速度', substats={'速度': 5.5, '生命': 110})
    spd3_bad = EV.SoulSnapshot(set_name='招财猫', slot=2, level=3, main_attr='速度', substats={'速度': 2.7, '生命': 225})
    spd15_god = EV.SoulSnapshot(set_name='招财猫', slot=2, level=15, main_attr='速度', substats={'速度': 16.4, '生命': 110})
    d_ok = EV.decide_after_step(spd0, spd3_ok, 'speed', 0, speed_cfg)
    d_bad = EV.decide_after_step(spd0, spd3_bad, 'speed', 0, speed_cfg)
    d_god = EV.decide_after_step(spd3_ok, spd15_god, 'speed', 0, speed_cfg)
    check('speed.plus3_continue', d_ok['action'] == 'continue', str(d_ok))
    check('speed.plus3_discard', d_bad['action'] == 'stop_discard', str(d_bad))
    check('speed.plus15_lock', d_god['action'] == 'finish_lock', str(d_god))

    # 5. 输出歪腿止损 vs 草稿关闭止损直拉测试
    dps_cfg = SoulEnhanceConfig(
        mode=EnhanceMode.STEP_STOP_LOSS,
        strategy=StrategyPreset.DPS,
        enable_step_stop_loss=True,
        max_bad_rolls=1,
        stop_loss_action=StopLossAction.DISCARD,
    )
    dps3_w1 = EV.SoulSnapshot(set_name='破势', slot=6, level=3, main_attr='暴击',
                              substats={'暴击伤害': 4.0, '速度': 2.6, '攻击加成': 3.0, '生命': 230.0})
    dps6_w2 = EV.SoulSnapshot(set_name='破势', slot=6, level=6, main_attr='暴击',
                              substats={'暴击伤害': 4.0, '速度': 2.6, '攻击加成': 3.0, '生命': 350.0})
    step1 = EV.decide_after_step(snap0, dps3_w1, 'dps', 0, dps_cfg)
    step2 = EV.decide_after_step(dps3_w1, dps6_w2, 'dps', step1['bad_rolls'], dps_cfg)
    check('dps.tolerate_1_bad', step1['action'] == 'continue' and step1['bad_rolls'] == 1, str(step1))
    check('dps.stop_on_2nd_bad', step2['action'] == 'stop_discard' and step2['bad_rolls'] == 2, str(step2))

    direct_cfg = SoulEnhanceConfig(
        mode=EnhanceMode.WORKBENCH_DRAFT,
        enable_step_stop_loss=False,
        target_level=15,
        auto_lock_good=True,
    )
    step_direct = EV.decide_after_step(dps3_w1, dps6_w2, 'dps', 1, direct_cfg)
    check('draft.direct_no_stop_loss', step_direct['action'] == 'continue', str(step_direct))

    # 6. ScriptTask 端到端 Mock 执行器验证
    # 6a. dry_run 模式：命中预览但不点任何强化/锁定/弃置
    dry_cfg = SoulEnhanceConfig(mode=EnhanceMode.WORKBENCH_DRAFT, dry_run=True, min_gold_reserve=5000000)
    t_dry = _MockSoulTask(gold=12000000, souls_seq=[(snap0, False)])
    r_dry = t_dry.run_enhance(cfg_override=dry_cfg, draft_override=[sample_target], max_pages=1, navigate=False)
    check(
        'e2e.dry_run_no_clicks',
        r_dry['previewed'] == 1 and r_dry['processed'] == 0
        and 'se_do_enhance' not in t_dry.clicks and 'se_discard' not in t_dry.clicks,
        f'{r_dry} clicks={t_dry.clicks}',
    )

    # 6b. 金币熔断保护
    gold_cfg = SoulEnhanceConfig(mode=EnhanceMode.WORKBENCH_DRAFT, min_gold_reserve=5000000)
    t_gold = _MockSoulTask(gold=3200000, souls_seq=[(snap0, False)])
    r_gold = t_gold.run_enhance(
        cfg_override=gold_cfg,
        draft_override=[EV.DraftTarget(set_name='破势', slot=6, main_attr='暴击')],
        max_pages=1,
        navigate=False,
    )
    check('e2e.gold_cutoff', r_gold['processed'] == 0 and '金币低于安全保留线' in r_gold['stop_reason'], str(r_gold))

    # 6c. 狗粮耗尽安全停机
    t_fodder = _MockSoulTask(gold=12000000, souls_seq=[(snap0, False)], fodder_empty=True)
    r_fodder = t_fodder.run_enhance(
        cfg_override=gold_cfg,
        draft_override=[EV.DraftTarget(set_name='破势', slot=6, main_attr='暴击')],
        max_pages=1,
        navigate=False,
    )
    check('e2e.fodder_empty_stop', r_fodder['processed'] == 0 and '狗粮' in r_fodder['stop_reason'], str(r_fodder))

    # 6d. 真实模拟 2 颗草稿：第 1 颗赌速 +3 歪腿标弃置，第 2 颗输出拉满上锁
    s_bad_spd = EV.SoulSnapshot(set_name='招财猫', slot=2, level=0, main_attr='速度', substats={'速度': 2.6, '生命': 110})
    s_good_dps = EV.SoulSnapshot(set_name='破势', slot=6, level=0, main_attr='暴击',
                                 substats={'暴击伤害': 4.0, '速度': 2.6, '攻击加成': 3.0, '生命': 114.0})
    enh_cfg = SoulEnhanceConfig(
        mode=EnhanceMode.WORKBENCH_DRAFT,
        enable_step_stop_loss=True,
        stop_loss_action=StopLossAction.DISCARD,
        auto_lock_good=True,
        target_level=6,
    )
    t_live = _MockSoulTask(
        gold=20000000,
        souls_seq=[(s_bad_spd, False), (s_good_dps, False)],
        enhance_steps={
            ('招财猫', 2): [
                s_bad_spd,
                EV.SoulSnapshot(set_name='招财猫', slot=2, level=3, main_attr='速度', substats={'速度': 2.6, '生命': 230}),
            ],
            ('破势', 6): [
                s_good_dps,
                EV.SoulSnapshot(set_name='破势', slot=6, level=3, main_attr='暴击',
                                substats={'暴击伤害': 8.0, '速度': 2.6, '攻击加成': 3.0, '生命': 114.0}),
                EV.SoulSnapshot(set_name='破势', slot=6, level=6, main_attr='暴击',
                                substats={'暴击伤害': 12.0, '速度': 2.6, '攻击加成': 3.0, '生命': 114.0}),
            ],
        },
    )
    drafts2 = [
        EV.DraftTarget(set_name='招财猫', slot=2, main_attr='速度'),
        EV.DraftTarget(set_name='破势', slot=6, main_attr='暴击'),
    ]
    r_live = t_live.run_enhance(cfg_override=enh_cfg, draft_override=drafts2, max_pages=1, navigate=False)
    check(
        'e2e.discard_and_lock',
        r_live['processed'] == 2 and r_live['discarded'] == 1 and r_live['locked'] == 1
        and t_live.discarded_count == 1 and t_live.locked_count == 1,
        str(r_live),
    )

    # 7. 平安志（铁血战士胖虎 v16）28 条规则 + 低/中/高练度 + 数学上限止损验证
    check(
        'wb.tier_standard_ids',
        EV.resolve_standard_id(MaturityTier.LOW) == 'builtin.score.low'
        and EV.resolve_standard_id(MaturityTier.MEDIUM) == 'builtin.owner.default-manual'
        and EV.resolve_standard_id(MaturityTier.HIGH) == 'builtin.score.high',
    )

    # 7a. 3 腿准入分档：高练度拒绝 3 腿六号暴击双暴，低/中练度放行
    s3_legs = EV.SoulSnapshot(
        set_name='破势', slot=6, level=0, main_attr='暴击',
        substats={'暴击伤害': 4.0, '攻击加成': 3.0, '速度': 2.6},
    )
    wb_high_cfg = SoulEnhanceConfig(
        mode=EnhanceMode.STEP_STOP_LOSS,
        strategy=StrategyPreset.WORKBENCH,
        maturity_tier=MaturityTier.HIGH,
    )
    wb_low_cfg = SoulEnhanceConfig(
        mode=EnhanceMode.STEP_STOP_LOSS,
        strategy=StrategyPreset.WORKBENCH,
        maturity_tier=MaturityTier.LOW,
    )
    wb_med_cfg = SoulEnhanceConfig(
        mode=EnhanceMode.STEP_STOP_LOSS,
        strategy=StrategyPreset.WORKBENCH,
        maturity_tier=MaturityTier.MEDIUM,
    )
    check('wb.high_rejects_3_legs', not EV.evaluate_admission(s3_legs, wb_high_cfg)['admit'])
    check('wb.low_admits_3_legs', EV.evaluate_admission(s3_legs, wb_low_cfg)['admit'])

    # 7b. 3 腿升 +3 新开第 4 条属性不重复计强化手数
    s3_to_4 = EV.SoulSnapshot(
        set_name='破势', slot=6, level=3, main_attr='暴击',
        substats={'暴击伤害': 4.0, '攻击加成': 3.0, '速度': 2.6, '生命': 114.0},
    )
    rmap_3to4, gained_3to4 = EV.update_rolls_map(s3_legs, s3_to_4, {})
    check('wb.3leg_unlock_no_fake_roll', rmap_3to4 == {} and '生命' in gained_3to4, f'{rmap_3to4} {gained_3to4}')

    # 7c. 不见岳极限防御四腿（135246极限防御四腿）：中防继续，歪小攻击高练度立刻数学止损
    def0 = EV.SoulSnapshot(
        set_name='招财猫', slot=2, level=0, main_attr='防御加成',
        substats={'防御加成': 3.0, '效果抵抗': 3.0, '速度': 2.5, '攻击': 27.0},
    )
    def3_hit = EV.SoulSnapshot(
        set_name='招财猫', slot=2, level=3, main_attr='防御加成',
        substats={'防御加成': 6.0, '效果抵抗': 3.0, '速度': 2.5, '攻击': 27.0},
    )
    def3_miss = EV.SoulSnapshot(
        set_name='招财猫', slot=2, level=3, main_attr='防御加成',
        substats={'防御加成': 3.0, '效果抵抗': 3.0, '速度': 2.5, '攻击': 54.0},
    )
    check('wb.fuyue_def_admitted', EV.evaluate_admission(def0, wb_high_cfg)['admit'])
    wb_hit = EV.decide_after_step(def0, def3_hit, 'workbench', 0, wb_high_cfg, rolls_map={}, initial_legs=4)
    wb_miss = EV.decide_after_step(def0, def3_miss, 'workbench', 0, wb_high_cfg, rolls_map={}, initial_legs=4)
    check(
        'wb.fuyue_def_hit_continue',
        wb_hit['action'] == 'continue' and wb_hit.get('max_possible') == 70.0,
        str(wb_hit),
    )
    check(
        'wb.fuyue_def_miss_math_stop',
        wb_miss['action'] == 'stop_discard' and wb_miss.get('max_possible') == 60.0,
        str(wb_miss),
    )

    # 7d. 破势 6 号暴击双暴：中练度（60分玉线）宽容歪 1 手（上限 60），歪第 2 手上限 50 < 60 立刻数学止损
    w_s1 = EV.decide_after_step(snap0, dps3_w1, 'workbench', 0, wb_med_cfg, rolls_map={}, initial_legs=4)
    w_s2 = EV.decide_after_step(dps3_w1, dps6_w2, 'workbench', 0, wb_med_cfg, rolls_map=w_s1['rolls_map'], initial_legs=4)
    check('wb.med_tolerate_1st_miss', w_s1['action'] == 'continue' and w_s1.get('max_possible') == 60.0, str(w_s1))
    check('wb.med_stop_on_2nd_miss', w_s2['action'] == 'stop_discard' and w_s2.get('max_possible') == 50.0, str(w_s2))

    # 7e. 高练度（70分金线）对同一颗破势 6 号歪第 1 手上限 60 < 70 直接止损
    w_high_s1 = EV.decide_after_step(snap0, dps3_w1, 'workbench', 0, wb_high_cfg, rolls_map={}, initial_legs=4)
    check('wb.high_stop_on_1st_miss', w_high_s1['action'] == 'stop_discard' and w_high_s1.get('max_possible') == 60.0, str(w_high_s1))

    # 7f. 双速头中速绝不被无关输出规则误杀；双速+双暴歪速中暴伤可自动转输出续命
    head0 = EV.SoulSnapshot(set_name='招财猫', slot=2, level=0, main_attr='速度', substats={'速度': 2.7, '生命': 114.0, '防御': 15.0, '攻击': 27.0})
    head3_hit = EV.SoulSnapshot(set_name='招财猫', slot=2, level=3, main_attr='速度', substats={'速度': 5.5, '生命': 114.0, '防御': 15.0, '攻击': 27.0})
    w_head = EV.decide_after_step(head0, head3_hit, 'workbench', 0, wb_high_cfg, rolls_map={}, initial_legs=4)
    check('wb.speed_head_not_killed_by_dps_rule', w_head['action'] == 'continue', str(w_head))

    hybrid0 = EV.SoulSnapshot(set_name='破势', slot=2, level=0, main_attr='速度', substats={'速度': 2.6, '暴击': 3.0, '暴击伤害': 4.0, '生命': 114.0})
    hybrid3_crit = EV.SoulSnapshot(set_name='破势', slot=2, level=3, main_attr='速度', substats={'速度': 2.6, '暴击': 3.0, '暴击伤害': 8.0, '生命': 114.0})
    w_hyb = EV.decide_after_step(hybrid0, hybrid3_crit, 'workbench', 0, wb_high_cfg, rolls_map={}, initial_legs=4)
    check('wb.speed_miss_saved_by_crit_rule', w_hyb['action'] == 'continue' and w_hyb.get('max_possible') >= 70.0, str(w_hyb))

    print(f'\nSOUL ENHANCE SELFTEST: {"PASSED" if FAIL == 0 else "FAILED"}   TOTAL {PASS + FAIL} PASS {PASS} FAIL {FAIL}')
    return 0 if FAIL == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
