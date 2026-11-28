# This Python file uses the following encoding: utf-8
"""百鬼棋局「稳前四」专项升级回归单测（纯离线逻辑，不碰模拟器）。

覆盖本次 7 项稳前四核心优化：
1. 经济与利息节奏：3~5 阶卡 50 金吃满利息 + 1~4 阶纯升经验不瞎 D；中后期决赛圈降线冲 8 锁血；
2. 商店买卡排序：正式未上阵核心 > 听牌追星 > 高费核心 > 过渡位；
3. 随机应变升级：副羁绊防抖惯性、手牌听牌加权、过渡位上阵权重=3 < 高费核心=1、荒骷髅前排；
4. 符咒收益与阶段感知：金色顶级战力符咒不再退化 3~6 分；后期战力/主羁绊反超慢速经济；
5. 御魂分级回退防烂手：专属目标已满不再阻塞队友；同排满自动跨排给高费主C；中期/堵手允许专属空槽保命；
6. 智能止损卖阵容卡：优先卖过渡位/散卡/低费，绝不盲卖 5 费核心或 2 张听牌对子；
7. 手满召回系统卡防崩溃：首次失败先腾手牌，3 次全败返回 None 保住对局而非抛 GameStuckError 炸局。
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tasks.Chess.runtime.economy import ChessEconomyMixin  # noqa: E402
from tasks.Chess.runtime.hand_operations import ChessHandOperationsMixin  # noqa: E402
from tasks.Chess.runtime.round_state import ChessRoundStateMixin  # noqa: E402
from tasks.Chess.strategy import adaptive as A  # noqa: E402
from tasks.Chess.strategy import grigri as G  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = '') -> None:
    RESULTS.append((name, bool(cond), detail))
    print(f'[{"PASS" if cond else "FAIL"}] {name}' + (f' ({detail})' if detail and not cond else ''))


class _FakeEconomy(ChessEconomyMixin):
    EXPERIENCE_COST = 4
    SHOP_REFRESH_COST = 2

    def __init__(self, final_level=8, round_no=6):
        self._final_level = final_level
        self._current_round_no = round_no

    def _lineup_final_level(self) -> int:
        return self._final_level


def test_economy_interest_and_pacing():
    early = _FakeEconomy(final_level=8, round_no=6)
    check('1~4阶纯买经验不盲刷', early._economy_sequence_for_level(3) == ('experience',)
          and early._economy_sequence_for_level(4) == ('experience',))
    check('3~5阶前期卡50金吃满利息', early._economy_reserve_for_level(3) == 50
          and early._economy_reserve_for_level(4) == 50
          and early._economy_reserve_for_level(5) == 50)
    check('5~6阶2:1偏升级冲7阶', early._economy_sequence_for_level(5) == ('experience', 'experience', 'refresh')
          and early._economy_sequence_for_level(6) == ('experience', 'experience', 'refresh'))
    check('6~7阶常规留40金', early._economy_reserve_for_level(6) == 40
          and early._economy_reserve_for_level(7) == 40)

    late = _FakeEconomy(final_level=8, round_no=20)
    check('第20回合决赛圈7阶降留25金锁血冲8', late._economy_reserve_for_level(7) == 25)
    check('8阶满人口0保留全力刷新', late._economy_reserve_for_level(8) == 0
          and late._economy_sequence_for_level(8) == ('refresh',))

    stuck_low = _FakeEconomy(final_level=8, round_no=16)
    check('16回合仍停5阶紧急降线至30拉人口', stuck_low._economy_reserve_for_level(5) == 30)


def test_shop_buy_priority():
    targets = [
        {'slot_index': 1, 'matched_name': 'kaku', 'known_price': 1},               # 过渡位
        {'slot_index': 2, 'matched_name': 'yuki_onna', 'known_price': 2},          # 已上阵散卡
        {'slot_index': 3, 'matched_name': 'zenhyou_setsunajo', 'known_price': 4},  # 已上阵但手牌听牌
        {'slot_index': 4, 'matched_name': 'yuki_gozen', 'known_price': 5},         # 未上阵5费核心
    ]
    ordered = ChessEconomyMixin._sort_shop_targets(
        targets,
        deployed_names={'yuki_onna', 'zenhyou_setsunajo'},
        hand_counts=Counter({'zenhyou_setsunajo': 1}),
        is_transition_fn=lambda n: n == 'kaku',
    )
    names = [t['matched_name'] for t in ordered]
    check(
        '商店买卡顺序：未上阵核心 > 听牌核心 > 已上阵常规 > 过渡位',
        names == ['yuki_gozen', 'zenhyou_setsunajo', 'yuki_onna', 'kaku'],
        str(names),
    )


def test_adaptive_secondary_stability_and_weights():
    # 1. 副羁绊防抖：已投入「易形」且当前副羁绊为易形，不会轻易跳走
    obs = A.Observation(
        owned=frozenset({'yuki_onna', 'zenhyou_setsunajo', 'kaku'}),
        hand=frozenset({'yuki_douji', 'hououka'}),
        hand_counts={'yuki_onna': 2, 'hououka': 1},
        level=3,
        round_no=6,
        current_primary='寒霜',
        current_secondary='易形',
    )
    p = A.plan(obs)
    check('副羁绊有投入与惯性时保持易形不剧烈抖动', p.secondary == '易形', f'{p.primary}/{p.secondary}')

    # 2. 上阵权重：过渡位=3 低于高费核心=1
    strat = A.build_strategy(p)
    trans_weights = [strat['shikigami'][r]['deploy_weight'] for r in strat['transition']]
    core_high_weights = [
        cfg['deploy_weight'] for r, cfg in strat['shikigami'].items()
        if r not in strat['transition'] and A.SHIKIGAMI_BY_ROMAJI[r].cost >= 3
    ]
    check('过渡位上阵权重=3', bool(trans_weights) and all(w == 3 for w in trans_weights), str(trans_weights))
    check('3费以上核心上阵优先级严格高于过渡位',
          bool(core_high_weights) and min(core_high_weights) == 1
          and all(w < min(trans_weights) for w in core_high_weights),
          str(core_high_weights))
    check('荒骷髅已纳入前排单位', '荒骷髅' in A.FRONT_UNITS and '荒骷髅' in A.FRONT_PRIORITY)


def test_grigri_combat_and_stage_scoring():
    strat = A.build_strategy(A.plan(A.Observation(level=7, round_no=18)))
    # 战力符咒不再退化为 6 分
    s_combat_early = G.grigri_score('破军之势·叁', strat, round_no=5)
    s_combat_late = G.grigri_score('破军之势·叁', strat, round_no=18)
    s_econ_early = G.grigri_score('金运·大吉', strat, round_no=5)
    s_econ_late = G.grigri_score('金运·大吉', strat, round_no=18)
    check('金色战力符咒有高基础收益(>=35)', s_combat_early >= 35.0, str(s_combat_early))
    check('第18回合战力符咒反超纯金币经济符咒', s_combat_late > s_econ_late,
          f'combat={s_combat_late} vs econ={s_econ_late}')
    check('第5回合经济符咒仍高于战力符咒', s_econ_early > s_combat_early,
          f'econ={s_econ_early} vs combat={s_combat_early}')
    check('后期主羁绊金纹章/朱印得分提升',
          G.grigri_score('寒霜纹章·贰', strat, round_no=18) > G.grigri_score('寒霜纹章·贰', strat, round_no=5))


class _FakeSoulOps(ChessHandOperationsMixin):
    def __init__(self, strategy, attrs, actual, round_no=12, hand_souls=2):
        self._strategy = strategy
        self._attrs = dict(attrs)
        self._board_actual_positions = dict(actual)
        self._board_lineup_names = set(actual)
        self._current_round_no = round_no
        self._hand_souls = hand_souls

    def get_lineup_strategy(self):
        return self._strategy

    @property
    def shikigami_deploy_positions(self):
        return {k: v['position'] for k, v in self._strategy['shikigami'].items()}

    def _shikigami_attributes(self, name):
        return self._attrs.get(name, (None, None, None))

    def _soul_hand_cards(self):
        return [{'name': 'beifu'}] * self._hand_souls

    def _set_position(self, set_index):
        return (set_index * 100, 300)

    SOUL_ODD_SET_Y_OFFSET = -5


def test_soul_overflow_no_more_rot():
    strat = {
        'shikigami': {
            'yuki_onna': {'position': 1, 'preferred_souls': ('bangjing',)},      # 2费 前排 专属蚌精
            'yuki_gozen': {'position': 3, 'preferred_souls': ()},                # 5费 前排 无专属
            'aoandon': {'position': 2, 'preferred_souls': ()},                   # 4费 后排 无专属
            'hououka': {'position': 4, 'preferred_souls': ()},                   # 2费 后排 无专属
        }
    }
    actual = {'yuki_onna': 1, 'yuki_gozen': 3, 'aoandon': 2, 'hououka': 4}

    # 1. 输出御魂同排高费优先：4费青行灯(2) 排在 2费凤凰火(4) 之前
    op1 = _FakeSoulOps(strat, {}, actual)
    t_atk = op1._soul_targets('poshi', 'attack', set(actual))
    check('输出御魂同排高费主C优先', [x[0] for x in t_atk] == [2, 4], str(t_atk))

    # 2. 后排全满后，输出御魂自动跨排给前排 5费雪御前(3)，绝不烂手
    attrs_back_full = {
        'aoandon': (None, 'poshi', 'wangqie'),
        'hououka': (None, 'yinmoluo', 'kuanggu'),
    }
    op2 = _FakeSoulOps(strat, attrs_back_full, actual)
    t_overflow = op2._soul_targets('poshi', 'attack', set(actual))
    check('后排满后输出御魂溢出给前排5费雪御前', [x[0] for x in t_overflow] == [3], str(t_overflow))

    # 3. 专属目标雪女已带蚌精时，第二张蚌精不再死锁 return []，流转给雪御前(3)
    attrs_pref_has = {'yuki_onna': (None, 'bangjing', None)}
    op3 = _FakeSoulOps(strat, attrs_pref_has, actual)
    t_dup_pref = op3._soul_targets('bangjing', 'functional', set(actual))
    check('专属目标已带同名御魂时流转给队友不烂手', [x[0] for x in t_dup_pref] == [3], str(t_dup_pref))

    # 4. 非专属全满且第12回合手牌积压2张御魂 -> 专属目标雪女(1) 空槽可先装1件保命装
    attrs_others_full = {
        'yuki_gozen': (None, 'beifu', 'qingnvfang'),
        'aoandon': (None, 'poshi', 'wangqie'),
        'hououka': (None, 'yinmoluo', 'kuanggu'),
    }
    op4 = _FakeSoulOps(strat, attrs_others_full, actual, round_no=12, hand_souls=2)
    t_pref_fb = op4._soul_targets('beifu', 'functional', set(actual))
    check('全队非专属满后中期允许专属空槽装保命装', [x[0] for x in t_pref_fb] == [1], str(t_pref_fb))


def test_smart_lineup_sacrifice():
    cands = [
        {'type': 'shikigami', 'name': 'ootakemaru', 'position': (950, 620)},   # 5费最右（旧逻辑会卖它！）
        {'type': 'shikigami', 'name': 'yuki_onna', 'position': (750, 620)},    # 2费听牌1
        {'type': 'shikigami', 'name': 'yuki_onna', 'position': (820, 620)},    # 2费听牌2
        {'type': 'shikigami', 'name': 'hangan', 'position': (650, 620)},       # 2费已上阵散卡
        {'type': 'shikigami', 'name': 'kaku', 'position': (550, 620)},         # 1费过渡位
    ]
    picked = ChessHandOperationsMixin._pick_least_valuable_lineup_card(
        cands,
        deployed_names={'hangan', 'yuki_onna'},
        is_transition_fn=lambda n: n == 'kaku',
    )
    check('优先牺牲过渡位觉而非最右5费大岳丸', picked['name'] == 'kaku', str(picked))

    # 无过渡位时：牺牲已上阵低费散卡判官，保护 2 张听牌雪女和 5 费大岳丸
    picked2 = ChessHandOperationsMixin._pick_least_valuable_lineup_card(
        cands[:-1],
        deployed_names={'hangan', 'yuki_onna'},
        is_transition_fn=lambda n: False,
    )
    check('无过渡位时优先牺牲已上阵散卡，保护听牌对子与5费核心', picked2['name'] == 'hangan', str(picked2))


class _FakeRecallOps(ChessHandOperationsMixin):
    BOARD_RECALL_POSITIONS = (11, 12)
    ACTION_ICON_MAX_ATTEMPTS = 3
    ACTION_ICON_WAIT_TIMEOUT = 1.0
    HAND_AREA = (179, 540, 957, 158)

    def __init__(self, clear_after_free=False):
        self.device = object()
        self.clear_after_free = clear_after_free
        self.freed_called = 0
        self.occupied = {11: True, 12: False}
        self._player_deployed_positions = set()
        self._board_lineup_names = set()
        self._board_actual_positions = {}

    def _is_preparation_mode(self): return True
    def _is_boss_challenge_round(self): return False
    def _ensure_shop_closed(self): return True
    def screenshot(self): pass
    def _board_set_has_shikigami(self, set_index): return self.occupied.get(set_index, False)
    def _set_position(self, set_index): return (877, 398)
    def _wait_chess_action_state(self, cond): return cond()
    def _handle_goldfish_after_board_action_failure(self, set_index, action): return False

    def _free_hand_space_for_recall(self):
        self.freed_called += 1
        if self.clear_after_free:
            self.occupied[11] = False
        return True


def test_recall_full_hand_no_crash():
    # 1. 即使 3 次召回全失败，绝不抛 GameStuckError 炸局，而是温和返回 None
    op_stuck = _FakeRecallOps(clear_after_free=False)
    with patch('tasks.Chess.runtime.hand_operations.Press_and_Drag'):
        res = op_stuck._recall_one_system_board_card()
    check('手满召回3次全败不抛GameStuckError，安全返回None', res is None, str(res))
    check('首次召回失败主动触发一次清手牌腾格', op_stuck.freed_called == 1, str(op_stuck.freed_called))

    # 2. 清手牌后第 2 次重试即召回成功
    op_recover = _FakeRecallOps(clear_after_free=True)
    with patch('tasks.Chess.runtime.hand_operations.Press_and_Drag'):
        res2 = op_recover._recall_one_system_board_card()
    check('首次失败清手牌后重试召回成功', res2 == 11 and op_recover.freed_called == 1, f'{res2}/{op_recover.freed_called}')


def test_mode_ocr_punctuation_and_nonfull_sale_guard():
    class _FakeMode(ChessRoundStateMixin):
        def __init__(self, raw):
            self._raw = raw

        def _special_chess_mode(self):
            return None

        def _read_primary_round_layout(self):
            return self._raw, False

    check('OCR 读到「战！」正确归类为战而非待', _FakeMode('战！')._read_chess_mode() == '战')
    check('OCR 读到「备！」正确归类为备', _FakeMode('备！')._read_chess_mode() == '备')
    check('OCR 读到「鬼：」正确归类为鬼', _FakeMode('鬼：')._read_chess_mode() == '鬼')
    check('OCR 读到「待」仍为待', _FakeMode('待')._read_chess_mode() == '待')

    class _FakeFree(ChessHandOperationsMixin):
        def __init__(self, hand_len):
            self._hand_len = hand_len
            self.sold_lineup = 0

        def _ensure_shop_closed(self, allowed_modes=('备',)): return True
        def screenshot(self): pass
        def _is_hand_cleanup_allowed(self, allowed_modes=('战',)): return True
        def emergency_cleanup_hand(self): return {'type': 'emergency_cleanup', 'equipped': [], 'sold_non_lineup': []}
        def _hand_card_detections(self): return [{'roi': (0, 0, 10, 10)}] * self._hand_len
        def _ensure_shop_open(self): return True
        def sell_one_lineup_hand_card(self):
            self.sold_lineup += 1
            return {'type': 'lineup', 'name': 'kaku', 'position': (600, 620)}

    not_full = _FakeFree(hand_len=4)
    res_nf = not_full._free_one_hand_slot_for_purchase(sell_lineup=False)
    check('手牌仅4张时不触发误卖阵容卡', res_nf is None and not_full.sold_lineup == 0, f'{res_nf}/{not_full.sold_lineup}')

    full = _FakeFree(hand_len=10)
    res_f = full._free_one_hand_slot_for_purchase(sell_lineup=False)
    check('手牌10张真满时允许触发智能卖阵容卡', res_f is not None and full.sold_lineup == 1, f'{res_f}/{full.sold_lineup}')


def main() -> int:
    for fn in (
        test_economy_interest_and_pacing,
        test_shop_buy_priority,
        test_adaptive_secondary_stability_and_weights,
        test_grigri_combat_and_stage_scoring,
        test_soul_overflow_no_more_rot,
        test_smart_lineup_sacrifice,
        test_recall_full_hand_no_crash,
        test_mode_ocr_punctuation_and_nonfull_sale_guard,
    ):
        print(f'--- {fn.__name__}')
        fn()
    failed = [name for name, ok, _ in RESULTS if not ok]
    print(f'\nTOTAL {len(RESULTS)}  PASS {len(RESULTS) - len(failed)}  FAIL {len(failed)}')
    if failed:
        print('CHESS TOP4 STRATEGY: FAILED ->', ', '.join(failed))
        return 1
    print('CHESS TOP4 STRATEGY: PASSED')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
