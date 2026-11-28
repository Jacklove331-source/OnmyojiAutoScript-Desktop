# This file uses the following encoding: utf-8
"""自动阵容全链路离线回归测试。

用法：
    .\\toolkit\\python.exe module\\lineup\\selftest_auto_lineup.py
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from module.lineup import deepseek, planner, roster, souls  # noqa: E402
from module.lineup.spec import (  # noqa: E402
    DEFAULT_PRESET_GROUP,
    LineupCache,
    LineupSpec,
    MemberSpec,
    dungeon_key_of,
    resolve_task_dungeon,
)
from tasks.Script.config_auto_lineup import AutoLineup  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = '') -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f'PASS  {name}')
    else:
        FAIL += 1
        print(f'FAIL  {name}  {detail}')


def main() -> int:
    # 1. 配置默认值必须一律落第 10 组「适配」
    cfg = AutoLineup()
    check('config.default_group_10', cfg.default_preset_group == 10 and DEFAULT_PRESET_GROUP == 10,
          str(cfg.default_preset_group))
    check('config.default_team_group', cfg.team_group == '适配', cfg.team_group)
    check('config.save_to_preset', cfg.save_to_preset is True and cfg.cache_hours == 24)

    # 2. 真实式神池与御魂库存加载
    acc_roster = roster.load_account_roster()
    check('roster.loaded_real', len(acc_roster) >= 100, str(len(acc_roster)))
    check('roster.has_skills_and_rarity',
          '天照' in acc_roster and acc_roster['天照'].rarity == 'SSR' and len(acc_roster['天照'].skills) == 3,
          str(acc_roster.get('天照')))
    check('roster.distinguish_bujian',
          '不见岳' in acc_roster and acc_roster['不见岳'].rarity == 'SSR',
          str(acc_roster.get('不见岳')))

    inv = souls.load_inventory()
    check('souls.loaded_workbench_fallback', len(inv) >= 500, str(len(inv)))
    check('souls.attr_cn_normalized',
          any(s.main_stat in ('暴击', '暴击伤害', '速度', '攻击加成') for s in inv),
          str([s.main_stat for s in inv[:5]]))

    # 3. 任务 -> 副本三元组解析（含 Orochi 动态层数）
    fake_cfg_10 = SimpleNamespace(orochi=SimpleNamespace(orochi_config=SimpleNamespace(layer='拾层')))
    fake_cfg_12 = SimpleNamespace(orochi=SimpleNamespace(orochi_config=SimpleNamespace(layer='神罚')))
    check('dungeon.orochi_10', resolve_task_dungeon('Orochi', fake_cfg_10) == ('御魂', '八岐大蛇', '拾层'))
    check('dungeon.orochi_12', resolve_task_dungeon('Orochi', fake_cfg_12) == ('御魂', '八岐大蛇', '神罚'))
    check('dungeon.override', resolve_task_dungeon('Orochi', override='八岐大蛇·悲鸣') == ('御魂', '八岐大蛇', '悲鸣'))
    check('dungeon.sougenbi', resolve_task_dungeon('Sougenbi') == ('御魂', '业原火', None))

    # 4. 本地规划：为本机账号生成八岐大蛇·拾层极速阵容
    res = planner.plan_lineup('Orochi', dungeon='八岐大蛇·拾层', roster=acc_roster, inventory=inv, mode='local')
    check('plan.orochi10_ok', res['ok'] is True and res['spec'] is not None, str(res))
    spec: LineupSpec = res['spec']
    names = [m.name for m in spec.members]
    check('plan.orochi10_members',
          names == ['天照', '阿修罗', '因幡辉夜姬', '不见岳', '食灵'],
          str(names))
    check('plan.orochi10_group10', spec.preset_group == 10 and spec.preset_team == 1,
          f'{spec.preset_group}/{spec.preset_team}')
    check('plan.orochi10_bujian_ssr',
          spec.members[3].name == '不见岳' and spec.members[3].rarity == 'SSR',
          str(spec.members[3]))
    check('plan.orochi10_validate', spec.validate(acc_roster) == [], str(spec.validate(acc_roster)))

    # 5. 第 10 组缓存读写与队号分配
    tmp = tempfile.mkdtemp(prefix='alcache_')
    try:
        cache = LineupCache(os.path.join(tmp, 'cache.json'))
        t1 = cache.allocate_team_slot('oas3', 'Orochi', '御魂/八岐大蛇/拾层', preset_group=10)
        spec.preset_team = t1
        cache.put('oas3', 'Orochi', '御魂/八岐大蛇/拾层', spec)
        hit = cache.get('oas3', 'Orochi', '御魂/八岐大蛇/拾层', cache_hours=24)
        check('cache.hit_same_dungeon', hit is not None and hit['preset_group'] == 10 and hit['preset_team'] == 1)
        t1_again = cache.allocate_team_slot('oas3', 'Orochi', '御魂/八岐大蛇/拾层', preset_group=10)
        t2 = cache.allocate_team_slot('oas3', 'Sougenbi', '御魂/业原火', preset_group=10)
        check('cache.allocate_reuse_and_next', t1_again == 1 and t2 == 2, f'{t1_again}, {t2}')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # 6. DeepSeek ask_lineup_spec 校验（mock 返回合法 & 非法未拥有式神）
    mock_ok = {
        'name': '[OAS] AI魂十',
        'onmyoji': '晴明',
        'description': 'AI测试',
        'members': [
            {'name': '天照', 'rarity': 'SSR', 'soul4': '破势', 'min_speed': 171, 'full_crit': True, 'lock_skill': 3},
            {'name': '阿修罗', 'rarity': 'SSR', 'soul4': '心眼', 'min_speed': 168, 'full_crit': True, 'lock_skill': 3},
        ],
    }
    with patch.object(deepseek, 'chat_json', return_value=mock_ok):
        ai_spec = deepseek.ask_lineup_spec('Orochi', '御魂/八岐大蛇/拾层', acc_roster, inv, preset_group=10)
        check('deepseek.spec_ok', ai_spec.preset_group == 10 and len(ai_spec.members) == 2)

    mock_bad = {
        'name': '[OAS] 幻觉阵容',
        'members': [{'name': '根本不存在的式神XYZ', 'soul4': '破势'}],
    }
    rejected = False
    with patch.object(deepseek, 'chat_json', return_value=mock_bad):
        try:
            deepseek.ask_lineup_spec('Orochi', '御魂/八岐大蛇/拾层', acc_roster, inv)
        except ValueError:
            rejected = True
    check('deepseek.reject_unowned', rejected)

    # 7. 任务资格过滤（百鬼棋局/重启/每周购买等必须跳过）与 overwrite_manual 保护
    from script import Script

    fake_script = Script.__new__(Script)
    fake_script.config = SimpleNamespace(
        model=SimpleNamespace(
            chess=SimpleNamespace(chess_config=SimpleNamespace()),
            weekly_purchase=SimpleNamespace(scheduler=SimpleNamespace()),
            orochi=SimpleNamespace(
                general_battle_config=SimpleNamespace(preset_enable=True, preset_group=2, preset_team=1),
                switch_soul=SimpleNamespace(enable=False, enable_switch_by_name=False, auto_switch_soul=False),
            ),
            sougenbi=SimpleNamespace(
                general_battle_config=SimpleNamespace(preset_enable=False, preset_group=1, preset_team=1),
                switch_soul=SimpleNamespace(enable=False, enable_switch_by_name=False, auto_switch_soul=False),
            ),
        )
    )
    auto_keep = SimpleNamespace(overwrite_manual=False)
    auto_force = SimpleNamespace(overwrite_manual=True)
    ok_chess, _ = fake_script._is_lineup_eligible_task('Chess', auto_force, 10)
    ok_restart, _ = fake_script._is_lineup_eligible_task('Restart', auto_force, 10)
    ok_wp, _ = fake_script._is_lineup_eligible_task('WeeklyPurchase', auto_force, 10)
    ok_orochi_keep, _ = fake_script._is_lineup_eligible_task('Orochi', auto_keep, 10)
    ok_orochi_force, _ = fake_script._is_lineup_eligible_task('Orochi', auto_force, 10)
    ok_sougenbi_keep, _ = fake_script._is_lineup_eligible_task('Sougenbi', auto_keep, 10)
    check('gate.skip_chess', not ok_chess)
    check('gate.skip_restart', not ok_restart)
    check('gate.skip_weekly_purchase', not ok_wp)
    check('gate.preserve_manual_preset', not ok_orochi_keep)
    check('gate.allow_overwrite_manual', ok_orochi_force)
    check('gate.allow_unconfigured_battle', ok_sougenbi_keep)

    # 8. 多任务差异化配阵验证（绝不能所有任务共用同一套魂十阵容）
    p_raid = planner.plan_lineup('RealmRaid', roster=acc_roster, inventory=inv, mode='local', preset_group=10)
    p_duel = planner.plan_lineup('Duel', roster=acc_roster, inventory=inv, mode='local', preset_group=10)
    p_boss = planner.plan_lineup('AreaBoss', roster=acc_roster, inventory=inv, mode='local', preset_group=10)
    p_secret = planner.plan_lineup('Secret', roster=acc_roster, inventory=inv, mode='local', preset_group=10)
    p_tako = planner.plan_lineup('Tako', roster=acc_roster, inventory=inv, mode='local', preset_group=10)
    names_by_task = {
        'Orochi': tuple(m.name for m in spec.members),
        'RealmRaid': tuple(m.name for m in p_raid['spec'].members),
        'Duel': tuple(m.name for m in p_duel['spec'].members),
        'AreaBoss': tuple(m.name for m in p_boss['spec'].members),
        'Secret': tuple(m.name for m in p_secret['spec'].members),
        'Tako': tuple(m.name for m in p_tako['spec'].members),
    }
    unique_teams = set(names_by_task.values())
    check('plan.distinct_per_task', len(unique_teams) >= 5, f'only {len(unique_teams)} unique: {names_by_task}')
    check('plan.raid_has_speed_or_pvp', p_raid['spec'].name == 'OAS结界-散件一波' and p_raid['spec'].onmyoji == '神乐')
    check('plan.duel_distinct', p_duel['spec'].name == 'OAS斗技-先手强攻' and names_by_task['Duel'] != names_by_task['Orochi'])
    check('plan.tako_has_gold_or_distinct', p_tako['spec'].name == 'OAS石距-金币速刷' and names_by_task['Tako'] != names_by_task['Orochi'])

    # 9. 非法两件套属性清洗（「速度」必须被过滤）+ 严格同名卡片匹配（杜绝极速稳定误复用魂十）
    bad_member = MemberSpec.from_dict({'name': '千姬', 'soul4': '招财猫', 'soul2': '速度', 'slot2': ['速度']})
    check('spec.strip_invalid_soul2', bad_member.soul2 == '', f'got {bad_member.soul2}')

    from tasks.Component.LineupAssistant.assistant import LineupAssistantMixin
    check('reuse.reject_false_fuzzy', not LineupAssistantMixin._title_matches_card('OAS石距-极速稳定', '成型魂十极速天照修八岐大蛇拾层'))
    check('reuse.reject_other_oas_task', not LineupAssistantMixin._title_matches_card('OAS结界-双拉一波', 'OAS魂十-极速天照修'))
    check('reuse.accept_exact_match', LineupAssistantMixin._title_matches_card('OAS结界-双拉一波', 'OAS结界-双拉一波 八岐大蛇神罚 编辑 应用'))

    # 10. 逢魔之时 7 日按星期识别 + 极逢魔区分 + 调度器绑定/手动保留校验
    from module.lineup.spec import resolve_demon_boss
    de_boss_names = []
    de_team_sigs = set()
    for wd in range(7):
        info = resolve_demon_boss(weekday=wd)
        plan_de = planner.plan_lineup(
            'DemonEncounter',
            dungeon=f'逢魔之时/{info["display_name"]}',
            roster=acc_roster,
            inventory=inv,
            mode='local',
            preset_group=10,
        )
        de_boss_names.append(plan_de['spec'].name)
        de_team_sigs.add((plan_de['spec'].name, tuple(m.name for m in plan_de['spec'].members)))
    check('demon.seven_days_distinct_names', len(set(de_boss_names)) == 7, str(de_boss_names))
    check('demon.seven_days_valid', len(de_team_sigs) == 7)

    # 校验极逢魔开关识别与回写到 best_demon_battle_config
    from datetime import datetime as _dt
    today_wd = _dt.now().weekday()
    today_key = resolve_demon_boss(weekday=today_wd)['boss_key']
    best_sel = SimpleNamespace(**{f'best_demon_{today_key}_select': True})
    best_battle = SimpleNamespace(
        **{f'best_demon_{today_key}_enable': False, f'best_demon_{today_key}': '-1,-1',
           'best_demon_nightly_aramitamau': '-1,-1'}
    )
    best_soul = SimpleNamespace(enable=True, **{f'best_demon_{today_key}': '逢魔,原队伍'})
    de_model = SimpleNamespace(
        demon_encounter=SimpleNamespace(
            best_demon_boss_config=best_sel,
            best_demon_battle_config=best_battle,
            best_demon_soul_config=best_soul,
            demon_battle_config=SimpleNamespace(),
            demon_soul_config=SimpleNamespace(enable=False),
        )
    )
    info_best = resolve_demon_boss(config_model=de_model, weekday=today_wd)
    check('demon.detect_best_boss', info_best['is_best'] and info_best['display_name'].startswith('极'))
    de_script = Script.__new__(Script)
    de_script.config = SimpleNamespace(model=de_model, save=lambda: None)
    ok_de_keep, _ = de_script._is_lineup_eligible_task('DemonEncounter', SimpleNamespace(overwrite_manual=False), 10)
    ok_de_force, _ = de_script._is_lineup_eligible_task('DemonEncounter', SimpleNamespace(overwrite_manual=True), 10)
    check('demon.preserve_manual_soul', not ok_de_keep)
    check('demon.allow_overwrite', ok_de_force)
    de_script._bind_auto_lineup_preset(
        'DemonEncounter', 10, 6, 'OAS逢魔-测试',
        SimpleNamespace(ignore_task_battle_config=True),
    )
    val_field = f'best_demon_{today_key}'
    if not hasattr(best_battle, val_field) and val_field == 'best_demon_nightly_aramitama':
        val_field = 'best_demon_nightly_aramitamau'
    check(
        'demon.bind_writes_group10',
        getattr(best_battle, f'best_demon_{today_key}_enable') is True
        and getattr(best_battle, val_field) == '10,6'
        and best_soul.enable is False,
        f'en={getattr(best_battle, f"best_demon_{today_key}_enable")}, val={getattr(best_battle, val_field)}',
    )

    # 8. 预设保存防假成功与防误点「重新计算」回归验证
    from tasks.Component.LineupAssistant.builder import FastLineupBuilder
    fake_runner = SimpleNamespace(
        device=SimpleNamespace(image=None, click=lambda *a, **kw: None, swipe=lambda *a, **kw: None),
        screenshot=lambda: None,
        ocr_appear=lambda *a, **kw: False,
        ocr_appear_click=lambda *a, **kw: False,
    )
    b = FastLineupBuilder(fake_runner)
    b._open_preset_save_dialog = lambda **kw: False
    save_fail = b.save_current_to_preset_group(team_group='适配', preset_group=10, preset_team=3, lineup_name='OAS逢魔-地震鲶')
    check('builder.reject_fake_preset_save', save_fail.get('saved') is False, str(save_fail))

    # 验证预设弹窗打开后，若拖拽替换失败，改为保存新预设并返回真实落位队号 (existing+1)
    b2 = FastLineupBuilder(fake_runner)
    b2._open_preset_save_dialog = lambda **kw: True
    b2._swipe = lambda *a, **kw: None
    b2._tap = lambda *a, **kw: None
    b2.confirm_modal_if_present = lambda **kw: False
    b2._read_preset_dialog_rows = lambda: [(1, 295, '魂十极速天照修'), (2, 415, '魂十极速天照修')]
    b2._find_exact_text = lambda roi, kw, name='': (420, 660, '保存新预设') if kw == '保存新预设' else None
    save_append = b2.save_current_to_preset_group(team_group='适配', preset_group=10, preset_team=2, lineup_name='OAS逢魔-地震鲶')
    check(
        'builder.append_returns_actual_team',
        save_append.get('saved') is True and save_append.get('actual_team') == 3,
        str(save_append),
    )

    # 验证严格整词匹配绝不会把「预设」误判成「保存新预设」
    class _FakeRule:
        def detect_and_ocr(self, img):
            return [SimpleNamespace(ocr_text='预设', box=[[0, 0], [49, 0], [49, 24], [0, 24]])]
    import tasks.Component.LineupAssistant.builder as _bmod
    _orig_ocr = _bmod._ocr
    try:
        _bmod._ocr = lambda roi, kw='', name='': _FakeRule()
        b3 = FastLineupBuilder(fake_runner)
        check('builder.exact_rejects_partial_preset', b3._find_exact_text((310, 615, 570, 710), '保存新预设') is None)
        check('builder.exact_matches_preset', b3._find_exact_text((245, 560, 440, 665), '预设') is not None)
    finally:
        _bmod._ocr = _orig_ocr

    # 9. 自动阵容启用时强制点开游戏内小锁头验证
    from tasks.Component.GeneralBattle.general_battle import GeneralBattle
    gb_mock = GeneralBattle.__new__(GeneralBattle)
    gb_mock.config = SimpleNamespace(script=SimpleNamespace(auto_lineup=SimpleNamespace(enable=True)))
    clicked_locks = []
    gb_mock.screenshot = lambda: None
    gb_mock.appear = lambda img: img == 'UNLOCK_IMG' and len(clicked_locks) >= 1
    gb_mock.appear_then_click = lambda img, interval=1: (clicked_locks.append(img) or True) if img == 'LOCK_IMG' else False
    gb_mock.check_lock(True, 'LOCK_IMG', 'UNLOCK_IMG')
    check('lock.auto_lineup_forces_unlock', clicked_locks == ['LOCK_IMG'], str(clicked_locks))

    # 10. 逢魔集结界面「🔒 阵容」小锁头差分检测验证（锁定时识别为 True，开锁模板贴入时识别为 False）
    import cv2
    import numpy as np
    from tasks.DemonEncounter.script_task import ScriptTask as DemonTask
    canvas_lock = np.zeros((720, 1280, 3), dtype=np.uint8)
    t_l = cv2.imread('tasks/Orochi/o/o_orochi_lock.png')
    t_u = cv2.imread('tasks/Orochi/o/o_orochi_unlock.png')
    canvas_lock[570:570 + t_l.shape[0], 910:910 + t_l.shape[1]] = t_l
    st_l = DemonTask._detect_gather_lock_state(canvas_lock)
    check('demon.gather_detects_locked', st_l['locked'] is True and st_l['pos'] is not None, str(st_l))

    canvas_unlock = np.zeros((720, 1280, 3), dtype=np.uint8)
    canvas_unlock[570:570 + t_u.shape[0], 910:910 + t_u.shape[1]] = t_u
    st_u = DemonTask._detect_gather_lock_state(canvas_unlock)
    check('demon.gather_detects_unlocked', st_u['locked'] is False, str(st_u))

    # 11. 验证看到「暂停计算」绝不误点取消，直到算完弹出「一键应用」
    b4 = FastLineupBuilder(fake_runner)
    b4_taps = []
    b4._tap = lambda x, y, wait=0.0: b4_taps.append((x, y))
    b4.confirm_modal_if_present = lambda timeout=3.0: True
    tick = {'n': 0}

    def _fake_find(roi, kw, name=''):
        if name == 'builder_row_pause_init':
            return None
        if name == 'builder_row_compute':
            return (1200, 240, '计算')
        if name == 'builder_apply_btn':
            tick['n'] += 1
            return (640, 595, '一键应用') if tick['n'] >= 4 else None
        if name == 'builder_row_pause_chk':
            return (1165, 243, '暂停计算')
        return None

    b4._find_exact_text = _fake_find
    res4 = b4.compute_save_and_apply(row_index=0, save_to_preset=False, compute_timeout=15.0)
    check(
        'builder.never_click_pause_compute',
        res4.get('ok') is True and (1165, 243) not in b4_taps and (640, 595) in b4_taps,
        f'res={res4}, taps={b4_taps}',
    )

    print(f'\nAUTO LINEUP SELFTEST: {"PASSED" if FAIL == 0 else "FAILED"}   TOTAL {PASS + FAIL} PASS {PASS} FAIL {FAIL}')
    return 0 if FAIL == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
