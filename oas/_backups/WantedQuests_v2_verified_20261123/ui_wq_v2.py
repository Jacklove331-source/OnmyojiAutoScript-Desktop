# This Python file uses the following encoding: utf-8

"""悬赏封印新 UI（2026-10）适配层：全部用 OCR 文本 + 文本块坐标驱动。

旧 UI 是「左侧一列任务 + 前往按钮模板」，新 UI 是：
- 面板：标题「悬赏封印」+ 3 张任务卡（任务文本 / 进度 a/b / 碎片奖励）+ 右下「追踪」+「下次刷新」；
- 点开某张卡 → 详情弹窗：「悬赏目标：击败N个X」+ 进度 + 推荐地点行（类型 / 地点(数量:N) / 前往）。

本模块只负责「看得懂 + 点得准」，具体打哪个本仍复用旧逻辑（secret/explore/challenge）。
坐标全部相对 1280x720；不同分辨率由 OAS 的 RuleOcr/RuleImage 自动缩放。
"""

from copy import copy
import re
import time
from time import sleep

from module.atom.ocr import RuleOcr
from module.logger import logger
from tasks.GameUi.page import page_main

# ---------------------------------------------------------------- 面板
# 2026-11-22 对照 nearaura/OnmyojiAutoScript@dev 后重写判据：
# 原来这两条是**窄 ROI 全等**（标题 (500,14,300,52) / 刷新 (470,632,320,48)），
# 游戏改版后 ROI 全过期 → 读空 → 面板判不到 → run_v2 直接 break，
# 用户看到「悬赏没做完就结束了」。而上游根本不用这两条 OCR 判面板。
# 现在统一改成**全屏包含匹配**（与已验证可用的 O_WQ_INVITE_SCAN 同 ROI），
# 关键字仍在调用处判断（'悬赏封印' in title / '下次刷新' in refresh），所以不需要动调用逻辑。
O_WQ_PANEL_TITLE = RuleOcr(
    roi=(0, 60, 1280, 660), area=(0, 60, 1280, 660),
    mode='Full', method='Default', keyword='', name='wq2_panel_title')
O_WQ_REFRESH = RuleOcr(
    roi=(0, 60, 1280, 660), area=(0, 60, 1280, 660),
    mode='Full', method='Default', keyword='', name='wq2_refresh')
# 任务卡：**新版是四张**（2026-11-01 实机 OCR）：
#   任务文本 y≈456-459，x 起 155 / 429 / 699 / 988
#   进度「a/b」  y≈481-483，x 起 199 / 482 / 763 / 1040
# （2026-10-28 当时是三张、x 起 440/717/992，说明官方在陆续调整，识别要按四张写）
O_WQ_CARD_TEXT = (
    RuleOcr(roi=(140, 448, 260, 32), area=(140, 448, 260, 32),
            mode='Single', method='Default', keyword='', name='wq2_card1_text'),
    RuleOcr(roi=(415, 448, 250, 32), area=(415, 448, 250, 32),
            mode='Single', method='Default', keyword='', name='wq2_card2_text'),
    RuleOcr(roi=(685, 448, 250, 32), area=(685, 448, 250, 32),
            mode='Single', method='Default', keyword='', name='wq2_card3_text'),
    RuleOcr(roi=(975, 448, 260, 32), area=(975, 448, 260, 32),
            mode='Single', method='Default', keyword='', name='wq2_card4_text'),
)
# 进度行整条横带一次 Full OCR，再按 x 就近分配给四张卡（单卡微 ROI 误差大）
# 面板卡片整块扫描（覆盖四张卡 + 协作卡的两行任务）
O_WQ_PANEL_SCAN = RuleOcr(
    roi=(100, 420, 1110, 130), area=(100, 420, 1110, 130),
    mode='Full', method='Default', keyword='', name='wq2_panel_scan')

O_WQ_PROGRESS_SCAN = RuleOcr(
    roi=(140, 472, 1080, 32), area=(140, 472, 1080, 32),
    mode='Full', method='Default', keyword='', name='wq2_progress_scan')
O_WQ_CARD_CENTER = ((272, 470), (548, 470), (818, 470), (1100, 470))

# ---------------------------------------------------------------- 详情弹窗
# 详情页兜底判定：全屏扫「前往 + a/b 进度」
O_WQ_DETAIL_SCAN = RuleOcr(
    roi=(0, 120, 1280, 520), area=(0, 120, 1280, 520),
    mode='Full', method='Default', keyword='', name='wq2_detail_scan')

O_WQ_DETAIL_TITLE = RuleOcr(
    roi=(600, 148, 380, 44), area=(600, 148, 380, 44),
    mode='Single', method='Default', keyword='', name='wq2_detail_title')
O_WQ_DETAIL_PROGRESS = RuleOcr(
    roi=(820, 190, 160, 40), area=(820, 190, 160, 40),
    mode='Single', method='Default', keyword='', name='wq2_detail_prog')
_ROW_Y = (270, 346, 422, 498)   # 四行的左上 y（行高约 76）
O_WQ_ROW_TYPE = tuple(
    RuleOcr(roi=(636, y, 90, 40), area=(636, y, 90, 40),
            mode='Single', method='Default', keyword='',
            name=f'wq2_type_{index + 1}')
    for index, y in enumerate(_ROW_Y)
)
O_WQ_ROW_INFO = tuple(
    RuleOcr(roi=(708, y, 330, 40), area=(708, y, 330, 40),
            mode='Single', method='Default', keyword='',
            name=f'wq2_info_{index + 1}')
    for index, y in enumerate(_ROW_Y)
)
# 「前往」按钮扫描区（三行都在这一列，用文本块定位，避免模板失效）
O_WQ_GOTO_SCAN = RuleOcr(
    roi=(1050, 250, 200, 320), area=(1050, 250, 200, 320),
    mode='Full', method='Default', keyword='', name='wq2_goto_scan')
C_WQ_CANCEL = (1189, 583)      # 详情弹窗「取消」
C_WQ_TRACK = (1194, 631)       # 详情弹窗「追踪」

# 面板右下角的「前往探索」按钮（实测 1021,679 一带），用 OCR 定位以免坐标漂移
O_WQ_GOTO_EXPLORATION_SCAN = RuleOcr(
    roi=(940, 640, 340, 80), area=(940, 640, 340, 80),
    mode='Full', method='Default', keyword='', name='wq2_goto_exploration')

TYPE_ALIASES = {
    '妖气': '探索',
    '妖气封印': '探索',
    '探索': '探索',
    '秘闻': '秘闻',
    '式神': '式神',
    '挑战': '式神',
}


def wq2_map_type(row_type: str) -> str:
    """把新 UI 的地点类型映射成 OAS 内部类型（探索/秘闻/式神）。"""
    text = str(row_type or '').strip()
    if text in TYPE_ALIASES:
        return TYPE_ALIASES[text]
    for key, value in TYPE_ALIASES.items():
        if key and key in text:
            return value
    return text


# ---------------------------------------------------------------- 协作邀请弹窗
# 面板左侧协作卡上的「邀请好友」(246,416) → 弹窗：好友/跨区 两个页签 +
# 「邀请7级以上好友」+ 左列好友名单 + 右列「推荐阴阳师」+ 底部 取消(265,559)/邀请(536,557)
_WQ2_OCR_CONFUSIONS = (
    ('邀清', '邀请'), ('邀情', '邀请'), ('邀請', '邀请'),
    ('級', '级'), ('級', '级'),
    ('陰陽師', '阴阳师'), ('阴踢师', '阴阳师'),
    ('推荐隆阳师', '推荐阴阳师'),
)


def wq2_normalize(text: str) -> str:
    """把 OCR 常见误读归一到预期写法（比较关键字前先过一遍）。"""
    value = str(text or '')
    for wrong, right in _WQ2_OCR_CONFUSIONS:
        value = value.replace(wrong, right)
    return value


# 面板左侧的「邀请好友」入口：手机上坐标会漂，用 OCR 找文字更稳
O_WQ_INVITE_ENTRY_SCAN = RuleOcr(
    roi=(0, 150, 470, 470), area=(0, 150, 470, 470),
    mode='Full', method='Default', keyword='邀请', name='wq2_invite_entry_scan')

# 兜底判定用：全屏扫一遍（弹窗特征词）
O_WQ_INVITE_SCAN = RuleOcr(
    roi=(0, 60, 1280, 660), area=(0, 60, 1280, 660),
    mode='Full', method='Default', keyword='', name='wq2_invite_scan')

C_WQ_INVITE_ENTRY = (246, 416)
C_WQ_INVITE_ENSURE = (536, 557)
C_WQ_INVITE_CANCEL = (265, 559)
O_WQ_INVITE_TITLE = RuleOcr(
    roi=(440, 88, 400, 44), area=(440, 88, 400, 44),
    mode='Single', method='Default', keyword='', name='wq2_invite_title')
O_WQ_INVITE_FRIENDS = RuleOcr(
    roi=(206, 168, 420, 360), area=(206, 168, 420, 360),
    mode='Full', method='Default', keyword='', name='wq2_invite_friends')
# 名单里会混进来的非好友文本
_INVITE_NOISE = ('好友', '跨区', '邀请', '取消', '推荐阴阳师', '对方同意后自动发送协作邀请',
                 '不期而遇', '在线', '离线', '7级')


def wq2_is_friend_name(text: str) -> bool:
    """左列文本块是不是好友名：排除纯数字（等级如「55」）、纯符号和噪声词。"""
    value = str(text or '').strip()
    if not value:
        return False
    if any(noise in value for noise in _INVITE_NOISE):
        return False
    if value.isdigit():
        return False
    # 至少含一个中文或字母，纯符号/纯标点一律不要
    return any('\u4e00' <= ch <= '\u9fff' or ch.isalpha() for ch in value)


PROGRESS_RE = re.compile(r'(\d+)\s*[/7]\s*(\d+)')
NUMBER_RE = re.compile(r'^(.*?)[（(]?数量[：:]\s*(\d+)[)）]')


class WantedQuestsUiV2:
    """新 UI 的识别与点击原语；由 ScriptTask 混入使用。"""

    # 面板探针降级参数。实测证据（2026-11-19 快照 1795089574020 / 1795089795748）：
    # [WQ2_PANEL_TITLE] / [WQ2_REFRESH] 两条 ROI OCR 反复 `No text detected in ROI`，
    # 面板判定实际只剩模板兜底，兜底不中就在「开面板→判不见→再开」之间空转到看门狗
    # 300s 报 GameStuckError。而 log 里 WQ2_PANEL_TITLE 历史读数从来没有「悬赏封印」
    # 关键字（读到的是顶栏数字，如 [12069...556] / [8213..21383]）→ 该 ROI 已过期。
    # 所以：连续读空 → 停用 OCR 探针一段时间，改用进度横带/模板探针，不反复空转。
    _WQ2_OCR_EMPTY_LIMIT = 3      # 连续读空次数上限
    _WQ2_OCR_BACKOFF = 60.0       # 停用 OCR 探针的秒数

    def wq2_map_type(self, row_type: str) -> str:
        """实例方法版类型映射（run_v2 通过 self 调用）。"""
        return wq2_map_type(row_type)

    # ------------------------------------------------------------ 面板
    def _wq2_ocr_probe_state(self) -> dict:
        state = getattr(self, '_wq2_ocr_state', None)
        if state is None:
            state = {'empty': 0, 'resume_at': 0.0}
            self._wq2_ocr_state = state
        return state

    def _wq2_ocr_probe_active(self) -> bool:
        """标题/刷新两条 OCR 探针当前是否还值得跑（读空太多次就暂时停用）。"""
        return time.monotonic() >= self._wq2_ocr_probe_state()['resume_at']

    def _wq2_ocr_probe_record(self, hit: bool) -> None:
        state = self._wq2_ocr_probe_state()
        if hit:
            state['empty'] = 0
            state['resume_at'] = 0.0
            return
        state['empty'] += 1
        if state['empty'] >= self._WQ2_OCR_EMPTY_LIMIT and state['resume_at'] <= 0:
            state['resume_at'] = time.monotonic() + self._WQ2_OCR_BACKOFF
            logger.warning(
                f'[WQ] 面板标题/刷新 OCR 连续 {state["empty"]} 次读空'
                f'（ROI 可能已过期），{self._WQ2_OCR_BACKOFF:.0f}s 内换用进度横带/模板探针')

    def wq2_panel_visible(self) -> bool:
        """是否停在悬赏封印**面板**（探针 0 模板 → 详情排除 → 标题/刷新 OCR → 进度横带 → 全屏兜底）。"""
        # 探针 0（先跑最便宜的）：右下「追踪 / 取消追踪」模板。2026-11-22 离线帧验证：
        # 真面板帧 I_TRACE_ENABLE=True（约 50ms），探索页/聊天页帧两个模板都 False。
        # 面板占着的时候不必再烧 6–8s OCR，`wq2_ensure_panel` 的 60s 预算能多试好几轮。
        # 但详情弹窗同位置也有「追踪」，所以命中后先用**窄 ROI 标题**把详情排除掉再返回。
        if self._wq2_panel_by_templates():
            try:
                detail_title = wq2_normalize(O_WQ_DETAIL_TITLE.ocr(self.device.image))
            except Exception:  # noqa: BLE001
                detail_title = ''
            if '悬赏目标' not in detail_title and '击败' not in detail_title:
                self._wq2_ocr_probe_record(True)
                return True
        if self.wq2_detail_visible():
            return False
        if self._wq2_ocr_probe_active():
            title = str(O_WQ_PANEL_TITLE.ocr(self.device.image) or '')
            refresh = str(O_WQ_REFRESH.ocr(self.device.image) or '')
            if '悬赏封印' in title or '下次刷新' in refresh:
                self._wq2_ocr_probe_record(True)
                return True
            # 单帧 OCR 偶发读出乱码（实测 [43498]）：重拍一次再判
            self.screenshot()
            title = str(O_WQ_PANEL_TITLE.ocr(self.device.image) or '')
            refresh = str(O_WQ_REFRESH.ocr(self.device.image) or '')
            if '悬赏封印' in title or '下次刷新' in refresh:
                self._wq2_ocr_probe_record(True)
                return True
            self._wq2_ocr_probe_record(False)
        # 探针 2：进度横带读得到 ≥2 个 a/b —— 面板四张卡独有，详情页的进度不在这个 ROI
        try:
            if len(self.wq2_progress_tokens()) >= 2:
                return True
        except Exception as error:  # noqa: BLE001 - 探针失败继续往下试
            logger.debug(f'[WQ] progress probe failed: {error!r}')
        # 探针 3（兜底，借鉴上游 PR #1987 的 wanted_board_open）：模板匹配对亮度不敏感
        if self._wq2_panel_by_templates():
            return True
        # 探针 4：**全屏 OCR 兜底**（2026-11-22 实测）
        # 窄 ROI 的标题(500,14,300,52)/刷新(470,632,320,48) 全读空、模板探针也没命中，
        # 于是 run_v2 直接 break → 用户看到「悬赏没做完就结束了」；
        # 但同一帧上 O_WQ_INVITE_SCAN（全屏 (0,60,1280,660), mode=Full）能读到
        # ['悬赏封印', '自己击败孟婆', …] —— 说明面板明明开着，只是固定 ROI 过期了。
        try:
            texts = ''.join(
                ''.join(str(getattr(item, 'ocr_text', '') or '').split())
                for item in (O_WQ_INVITE_SCAN.detect_and_ocr(self.device.image) or []))
            # 2026-11-22 复测（log\2026-11-22_oas3.txt 20:09:36 / 20:09:56 / 20:10:20）：
            # 宽扫描在**探索页**上就命中了 —— 世界频道横幅「…快协助他一起击败」的「击败」、
            # 探索页「本周剩余2/2次」的「剩余」，于是误判面板已开；接着 wq2_cards() 在探索页
            # 读到 0 张卡 → remaining=[] → finished=True → `v2 finished, handled=1`，
            # 用户又看到「悬赏没做完就结束了」。只保留面板独有的两个词。
            if any(key in texts for key in ('悬赏封印', '下次刷新')):
                self._wq2_ocr_probe_record(True)
                logger.info(f'[WQ] panel confirmed by wide OCR: {texts[:60]}')
                return True
        except Exception as error:  # noqa: BLE001
            logger.debug(f'[WQ] wide scan probe failed: {error!r}')
        return False

    def _wq2_panel_by_templates(self) -> bool:
        """与上游 `pre_work()` 对齐：能点到「一键追踪 / 取消追踪」就说明面板开着。

        2026-11-22 对照 nearaura/OnmyojiAutoScript@dev 的 `tasks/WantedQuests/script_task.py`：
        上游只用 `self.appear(self.I_TRACE_ENABLE)` / `self.appear(self.I_TRACE_DISABLE)` 判面板，
        **没有**任何否定条件；而我们这里额外要求「单个任务展开标志」和「邀请确定按钮」都不出现，
        条件过严 —— 面板明明开着也被否掉，`run_v2` 于是 break，用户看到「悬赏没做完就结束了」。
        这两个模板的坐标与上游完全一致（1159,606,52,58 / 1154,609,68,58），所以直接按上游收回条件即可。
        """
        try:
            return self.appear(self.I_TRACE_ENABLE) or self.appear(self.I_TRACE_DISABLE)
        except Exception:  # noqa: BLE001
            return False

    def _wq2_ensure_main_for_seal(self) -> None:
        """「封」/町中入口只存在于庭院主界面；探索页、战斗页上点它等于空点。

        2026-11-22 复测：战后停在探索页时 `I_CHECK_EXPLORATION` 模板没命中（日志里
        20:09:14 → 20:09:36 之间没有任何「回主界面」动作），于是 8 次尝试都在探索页上
        空点「封」，最后靠探针 4 误命中收场。这里改用 page_main 直判（今天刚用皮肤模板
        修过，实测 1.000），不在主界面就先 `goto_page(page_main)` 再点。
        """
        try:
            if not self.match_page_once(page_main):
                logger.info('[WQ] not on page_main, back to main before opening panel')
                self.goto_page(page_main)
                sleep(0.6)
        except Exception as error:  # noqa: BLE001
            logger.debug(f'[WQ] back-to-main before seal failed: {error!r}')

    # 2026-11-23 夜间实测：庭院「封」入口在同一帧上只打 0.803（资产阈值 0.8），
    # 于是 07:05:02 / 07:06:08 两次 `开面板失败（8 次 / 6 次尝试未判到面板）`。
    # 同一帧搜索区里的次高峰是 0.760/0.727，且都落在同一位置（相邻像素），
    # 全屏中位数 0.009 —— 所以只在这一处把阈值放宽到 0.72 是安全的。
    _WQ_SEAL_LOOSE_THRESHOLD = 0.72
    # 放宽后仍不命中时（换了庭院皮肤/图标重绘）的兜底：实测 1280x720 庭院「封」圆心 (250, 334)。
    # 只在 page_main 已确认时才点这个固定坐标，避免在别的界面上乱点。
    C_WQ_SEAL_FALLBACK = (250, 334)

    def _wq2_click_panel_entry(self) -> bool:
        # 有些庭院将「封」图标放在屏幕左缘，旁边是独立的「新手」入口。
        left_seal = copy(self.I_WQ_SEAL)
        left_seal.roi_front = list(left_seal.roi_front)
        left_seal.roi_back = (0, 230, 67, 220)
        loose_seal = copy(self.I_WQ_SEAL)
        loose_seal.threshold = self._WQ_SEAL_LOOSE_THRESHOLD
        # 2026-11-23：有卡可领/已完成时，庭院入口图标会从「封」变成「勾号」，
        # 实测封模板掉到 0.49（阈值 0.8）而勾号 0.897 命中，点勾号同样能开面板。
        if (self.appear_then_click(left_seal, interval=1)
                or self.appear_then_click(self.I_WQ_SEAL, interval=1)
                or self.appear_then_click(self.I_WQ_DONE, interval=1)):
            return True
        if self.appear_then_click(loose_seal, interval=1):
            logger.info(f'[WQ] seal matched with loose threshold {self._WQ_SEAL_LOOSE_THRESHOLD}')
            return True
        try:
            if self.match_page_once(page_main):
                logger.info('[WQ] seal template missed on page_main, click fallback coordinate %s'
                            % (self.C_WQ_SEAL_FALLBACK,))
                self.device.click(*self.C_WQ_SEAL_FALLBACK, control_check=False)
                return True
        except Exception as error:  # noqa: BLE001
            logger.debug(f'[WQ] seal fallback failed: {error!r}')
        return False

    def _wq2_dismiss_reward_popup(self) -> None:
        """关掉「获得奖励」展示框。实测：点屏幕任何位置都无效，input keyevent 4(BACK) 才关。"""
        try:
            self.device.adb_shell(['input', 'keyevent', '4'])
        except Exception as error:  # noqa: BLE001
            logger.debug(f'[WQ] back key failed: {error!r}')
        sleep(0.8)

    def wq2_claim_rewards(self, max_click: int = 4) -> int:
        """把进度已满（a/a）的卡的「领取」点掉。返回点击次数。

        2026-11-23：改用**进度横带**定位——进度 `a/a` 的卡，红色圆形「领取」就在进度行正上方
        (x, 405)。之前按 OCR 文本「领取」的框去点，因 ROI 局部坐标/框抖动会点到卡面弹详情。
        """
        clicked = 0
        for _ in range(max_click):
            self.screenshot()
            targets = [x for (x, cur, total, _raw) in self.wq2_progress_tokens()
                       if x and cur and total and cur >= total]
            if not targets:
                break
            x = int(targets[0])
            logger.info(f'[WQ] claim reward at ({x}, 405)')
            self.device.click(x, 405, control_name='WQ2_CLAIM')
            clicked += 1
            sleep(1.5)
            # 领取成功会弹「获得奖励」展示框：**点屏幕关不掉，只有 BACK 键有效**（2026-11-23 实测）
            self._wq2_dismiss_reward_popup()
            self.screenshot()   # 必须重拍：不拍会读到点击前旧帧，判不出领取后弹出的详情页
            try:
                if self.wq2_detail_visible():
                    self.wq2_close_detail()
                    sleep(0.8)
            except Exception:  # noqa: BLE001
                pass
        if clicked:
            logger.info(f'[WQ] claimed rewards x{clicked}')
        return clicked

    def wq2_ensure_panel(self, tries: int = 8, budget: float = 60.0) -> bool:
        """从任意界面（含战后探索页）稳定回到悬赏封印面板。

        有界：tries 次或 budget 秒先到先停；期间登记 `LONG_WAIT` 占位符，
        避免看门狗 60s 短定时器把「切页 → 开面板」这段正常等待判成卡死
        （快照 1795089574020：面板 OCR 全空 → 循环空转 85s → GameStuckError）。
        """
        deadline = time.monotonic() + max(5.0, float(budget))
        self.device.stuck_record_add('LONG_WAIT')
        try:
            for attempt in range(tries):
                self.screenshot()
                if self.wq2_panel_visible():
                    return True
                # 详情/弹窗先关
                if self.wq2_detail_visible():
                    self.wq2_close_detail()
                    sleep(0.8)
                else:
                    # 探索页：先回主界面（町中入口只在庭院/町中上）
                    try:
                        if self.appear(self.I_CHECK_EXPLORATION):
                            logger.info('[WQ] on exploration page, back to main')
                            self.goto_page(page_main)
                            sleep(1.0)
                        else:
                            # 常规：先确保在庭院主界面（模板漏判时也兜得住），再点町中入口
                            self._wq2_ensure_main_for_seal()
                            self._wq2_click_panel_entry()
                            sleep(1.2)
                    except Exception as error:  # noqa: BLE001
                        logger.debug(f'[WQ] panel nav step failed: {error!r}')
                if time.monotonic() >= deadline:
                    logger.warning(
                        f'[WQ] 开面板超过 {budget:.0f}s（第 {attempt + 1} 次尝试仍判不到面板），'
                        f'放弃本面板，不再空转')
                    break
            self.screenshot()
            visible = self.wq2_panel_visible()
            if not visible:
                logger.warning(f'[WQ] 开面板失败（{tries} 次尝试未判到面板），放弃本面板')
            return visible
        finally:
            self.device.stuck_record_remove('LONG_WAIT')

    def wq2_open_panel(self, tries: int = 6, budget: float = 45.0) -> bool:
        """点开悬赏封印面板；已开详情弹窗时先关掉。有界 + LONG_WAIT。"""
        self.screenshot()
        if self.wq2_detail_visible():
            self.wq2_close_detail()
        deadline = time.monotonic() + max(5.0, float(budget))
        self.device.stuck_record_add('LONG_WAIT')
        try:
            for _ in range(tries):
                self.screenshot()
                if self.wq2_panel_visible():
                    return True
                self._wq2_ensure_main_for_seal()
                self._wq2_click_panel_entry()
                sleep(1.2)
                if time.monotonic() >= deadline:
                    logger.warning(f'[WQ] 开面板超过 {budget:.0f}s，放弃本面板')
                    break
            self.screenshot()
            visible = self.wq2_panel_visible()
            if not visible:
                logger.warning(f'[WQ] 开面板失败（{tries} 次尝试未判到面板），放弃本面板')
            return visible
        finally:
            self.device.stuck_record_remove('LONG_WAIT')

    def wq2_progress_tokens(self) -> list[tuple]:
        """读进度横带：返回 [(x_center_abs, current, total, raw), ...]（x 可能为 None）。"""
        try:
            items = O_WQ_PROGRESS_SCAN.detect_and_ocr(self.device.image) or []
        except Exception as error:  # noqa: BLE001
            logger.debug(f'wq2 progress scan failed: {error!r}')
            return []
        roi_x = O_WQ_PROGRESS_SCAN.roi[0]
        tokens = []
        for item in items:
            raw = str(getattr(item, 'ocr_text', '') or '').strip()
            cleaned = (raw.replace('V', '0').replace('O', '0').replace('l', '1')
                       .replace('I', '1').replace('／', '/').replace('：', '/')
                       .replace(' ', ''))
            match = PROGRESS_RE.search(cleaned)
            box = getattr(item, 'box', None)
            x_center = (roi_x + (int(box[0][0]) + int(box[2][0])) // 2) if box is not None else None
            if match:
                tokens.append((x_center, int(match.group(1)), int(match.group(2)), raw))
                continue
            digits = re.sub(r'\D', '', cleaned)
            # 与 _norm_progress 同上：只有"几乎纯数字"的短串才允许无分隔符兜底，
            # 否则「击败12个河童」这类标题会凭空多出一个进度 token（探针 2 也会被喂假数据）。
            if len(digits) == 2 and len(cleaned) <= 4 and not re.search(r'[\u4e00-\u9fff]', cleaned):
                tokens.append((x_center, int(digits[0]), int(digits[1]), raw))
        return tokens

    # 四张卡的 x 中心（实测 1280x720）
    _CARD_COLUMNS = (240, 510, 780, 1050)

    @staticmethod
    def _norm_progress(text: str):
        """把 OCR 出来的进度归一化成 (当前, 总数)；失败返回 (None, None)。"""
        import re as _re
        value = wq2_normalize(text).replace(' ', '')
        # 与 wq2_progress_tokens 对齐：V→0、全角斜杠/冒号→半角，否则 'V/12' 会掉进
        # 「两位数字兜底」被判成 1/2，'0／12' 直接读不出。
        value = (value.replace('Oy', '0').replace('O/', '0/').replace('o/', '0/')
                      .replace('O', '0').replace('V', '0').replace('l', '1').replace('I', '1')
                      .replace('／', '/').replace('：', '/'))
        match = _re.search(r'(\d+)/(\d+)', value)
        if match:
            return int(match.group(1)), int(match.group(2))
        # 无分隔符兜底只对「几乎是纯数字」的短串生效。
        # 2026-11-23 实跑日志（log\2026-11-23_run.txt 09:39:27）：
        #   卡片标题「击败12个河童」里的 12 被当成进度 → card scan 出现两个 #1：
        #   一个 `#1 '' 击败12个河童`（假进度 1/2）、一个 `#1 '' 2/12`（真进度），
        #   而且标题行被判成"进度行"后不再当文本候选，卡片名全成空串 →
        #   run_v2 打出 `[WQ] card 1:  1/2`，按"只差 1 次"去打，永远打不完。
        if (len(value) <= 4 and not _re.search(r'[\u4e00-\u9fff]', value)
                and not _re.search(r'[A-Za-z]', value)):
            digits = _re.sub(r'\D', '', value)
            if len(digits) == 2:
                return int(digits[0]), int(digits[1])
        return None, None

    def wq2_cards(self) -> list[dict]:
        """读取任务卡：整块 OCR → 按列聚类 → 文本与进度按 y 就近配对。"""
        try:
            items = O_WQ_PANEL_SCAN.detect_and_ocr(self.device.image) or []
        except Exception as error:  # noqa: BLE001
            logger.debug(f'wq2 panel scan failed: {error!r}')
            return []
        roi_x, roi_y = O_WQ_PANEL_SCAN.roi[0], O_WQ_PANEL_SCAN.roi[1]

        columns = {index: [] for index in range(len(self._CARD_COLUMNS))}
        for item in items:
            text = str(getattr(item, 'ocr_text', '') or '').strip()
            box = getattr(item, 'box', None)
            if not text or box is None:
                continue
            try:
                x1, y1 = roi_x + int(box[0][0]), roi_y + int(box[0][1])
                x2, y2 = roi_x + int(box[2][0]), roi_y + int(box[2][1])
            except (IndexError, TypeError):
                continue
            cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
            index = min(range(len(self._CARD_COLUMNS)),
                        key=lambda i: abs(self._CARD_COLUMNS[i] - cx))
            columns[index].append({'text': text, 'center': (cx, cy), 'y': cy})

        cards = []
        for index in range(len(self._CARD_COLUMNS)):
            rows = sorted(columns[index], key=lambda r: r['y'])
            # 进度候选
            progresses = []
            for row in rows:
                current, total = self._norm_progress(row['text'])
                if current is not None:
                    progresses.append((row, current, total))
            if not progresses:
                continue
            # 每个进度配它上方最近的一行非进度文本
            pairs = []
            for row, current, total in progresses:
                text_row = None
                for candidate in rows:
                    if candidate['y'] >= row['y']:
                        continue
                    if self._norm_progress(candidate['text'])[0] is not None:
                        continue
                    if text_row is None or candidate['y'] > text_row['y']:
                        text_row = candidate
                text = text_row['text'] if text_row else ''
                center = text_row['center'] if text_row else row['center']
                pairs.append({'index': index + 1, 'text': text,
                              'progress_text': row['text'],
                              'current': current, 'total': total,
                              'center': center})
            cards.extend(pairs)
        return cards

    def wq2_unfinished_cards(self) -> list[dict]:
        """返回未完成任务卡；空结果重扫一次（面板刚打开可能没渲染完）。"""
        cards = self.wq2_cards()
        logger.info('[WQ] card scan: ' + ' | '.join(
            f"#{c['index']} {c['text'][:12]!r} {c['progress_text']}" for c in cards))
        unfinished = [card for card in cards
                      if card['current'] is not None and card['total']
                      and card['current'] < card['total']]
        if unfinished:
            return unfinished
        sleep(1.0)
        self.screenshot()
        cards = self.wq2_cards()
        logger.info('[WQ] card scan(2nd): ' + ' | '.join(
            f"#{c['index']} {c['text'][:12]!r} {c['progress_text']}" for c in cards))
        unfinished = [card for card in cards
                      if card['current'] is not None and card['total']
                      and card['current'] < card['total']]
        # 「自己击败」优先，协作/好友卡（需要好友参与）排最后
        def rank(card):
            text = wq2_normalize(card.get('text', ''))
            if '自己' in text:
                return 0
            if '好友' in text or '协作' in text:
                return 2
            return 1
        return sorted(unfinished, key=rank)

    # ------------------------------------------------------------ 详情
    def wq2_detail_visible(self) -> bool:
        """详情弹窗判定。

        桌面版标题是「悬赏目标」，手机当前版本是「自己击败XX」，所以两种都认；
        再加一个结构化兜底：详情页一定同时有「前往」按钮和 a/b 进度。
        """
        text = wq2_normalize(O_WQ_DETAIL_TITLE.ocr(self.device.image))
        if '悬赏目标' in text or '击败' in text:
            return True
        try:
            items = O_WQ_DETAIL_SCAN.detect_and_ocr(self.device.image) or []
        except Exception:  # noqa: BLE001
            return False
        joined = wq2_normalize(' '.join(str(getattr(item, 'ocr_text', '') or '')
                                        for item in items))
        has_forward = '前往' in joined
        has_progress = bool(re.search(r'\d+\s*/\s*\d+', joined))
        return has_forward and has_progress

    def wq2_goto_exploration(self, tries: int = 3) -> bool:
        """点新 UI 的「前往探索」直达探索页（不绕庭院），并校验探索页标志。"""
        for _ in range(tries):
            self.screenshot()
            if self.appear(self.I_CHECK_EXPLORATION):
                return True
            if not self.wq2_panel_visible():
                self.wq2_open_panel()
                continue
            point = self._find_exploration_button()
            if point is None:
                logger.warning('[WQ] 面板上没找到「前往探索」按钮')
                return False
            logger.info(f'[WQ] 点击前往探索 ({point[0]},{point[1]})')
            self.device.click(point[0], point[1], control_check=False)
            sleep(2.0)
            self.screenshot()
            if self.appear(self.I_CHECK_EXPLORATION):
                return True
        self.screenshot()
        return self.appear(self.I_CHECK_EXPLORATION)

    def _find_exploration_button(self):
        """在面板右下角找「前往探索」文本块，返回其中心（已加回 ROI 原点）。"""
        try:
            items = O_WQ_GOTO_EXPLORATION_SCAN.detect_and_ocr(self.device.image) or []
        except Exception:  # noqa: BLE001
            return None
        roi_x, roi_y = O_WQ_GOTO_EXPLORATION_SCAN.roi[0], O_WQ_GOTO_EXPLORATION_SCAN.roi[1]
        for item in items:
            if '前往探索' not in str(getattr(item, 'ocr_text', '') or ''):
                continue
            box = getattr(item, 'box', None)
            if box is None:
                continue
            return (roi_x + (int(box[0][0]) + int(box[2][0])) // 2,
                    roi_y + (int(box[0][1]) + int(box[2][1])) // 2)
        return None

    def wq2_open_card(self, card: dict, tries: int = 4) -> bool:
        for _ in range(tries):
            self.screenshot()
            if self.wq2_detail_visible():
                return True
            self.device.click(*card['center'], control_check=False)
            sleep(1.2)
        self.screenshot()
        return self.wq2_detail_visible()

    def wq2_detail_progress(self) -> tuple:
        text = str(O_WQ_DETAIL_PROGRESS.ocr(self.device.image) or '')
        match = PROGRESS_RE.search(text)
        if not match:
            return None, None
        return int(match.group(1)), int(match.group(2))

    def wq2_rows(self) -> list[dict]:
        """读取详情弹窗的推荐地点行：类型 / 地点(数量:N) / 前往按钮中心。"""
        gotos = self.wq2_goto_boxes()
        rows = []
        for index in range(4):
            row_type = str(O_WQ_ROW_TYPE[index].ocr(self.device.image) or '').strip()
            info = str(O_WQ_ROW_INFO[index].ocr(self.device.image) or '').strip()
            info_norm = (info.replace('：', ':').replace('（', '(')
                         .replace('）', ')'))
            match = NUMBER_RE.match(info_norm)
            if not row_type and not match:
                continue
            destination = match.group(1).strip() if match else ''
            number = int(match.group(2)) if match else 0
            y_center = _ROW_Y[index] + 20
            goto = None
            if gotos:
                # 选纵向最接近该行的「前往」
                goto = min(gotos, key=lambda box: abs(box[1] - y_center))
                if abs(goto[1] - y_center) > 60:
                    goto = None
            rows.append({
                'row': index + 1,
                'type': row_type,
                'info': info,
                'destination': destination,
                'number': number,
                'goto': goto,
            })
        self._wq2_fill_row_counts(rows)
        return rows

    def _wq2_fill_row_counts(self, rows: list[dict]) -> None:
        """窄区 OCR 漏读数量时，用整页识别补同一行的地点和数量。"""
        missing = [row for row in rows if row['goto'] and not row['number']]
        if not missing:
            return
        try:
            items = O_WQ_DETAIL_SCAN.detect_and_ocr(self.device.image) or []
        except Exception as error:  # noqa: BLE001
            logger.debug(f'wq2 detail scan failed: {error!r}')
            return
        roi_x, roi_y = O_WQ_DETAIL_SCAN.roi[:2]
        for item in items:
            text = str(item.ocr_text or '').strip()
            match = NUMBER_RE.match(text)
            if not match or item.box is None:
                continue
            x = roi_x + int(item.box[0][0])
            y = roi_y + (int(item.box[0][1]) + int(item.box[2][1])) // 2
            if not 690 <= x < O_WQ_GOTO_SCAN.roi[0]:
                continue
            row = min(missing, key=lambda candidate: abs(candidate['goto'][1] - y))
            if abs(row['goto'][1] - y) <= 30 and not row['number']:
                row.update(info=text, destination=match[1].strip(), number=int(match[2]))

    def wq2_goto_boxes(self) -> list[tuple]:
        """返回所有「前往」文本块的中心点列表。"""
        try:
            items = O_WQ_GOTO_SCAN.detect_and_ocr(self.device.image)
        except Exception as error:  # noqa: BLE001
            logger.debug(f'wq2 goto scan failed: {error!r}')
            return []
        boxes = []
        for item in items or []:
            text = str(getattr(item, 'ocr_text', '') or '')
            if '前往' not in text:
                continue
            box = getattr(item, 'box', None)
            if box is None:
                continue
            try:
                x1, y1 = int(box[0][0]), int(box[0][1])
                x2, y2 = int(box[2][0]), int(box[2][1])
            except (IndexError, TypeError):
                continue
            roi_x, roi_y = O_WQ_GOTO_SCAN.roi[0], O_WQ_GOTO_SCAN.roi[1]
            boxes.append(((roi_x + x1 + roi_x + x2) // 2,
                          (roi_y + y1 + roi_y + y2) // 2))
        return boxes

    # ------------------------------------------------------------ 协作邀请
    def wq2_invite_dialog_visible(self) -> bool:
        """邀请弹窗是否已打开：只认弹窗特有的「邀请7级以上好友 / 推荐阴阳师」。

        实测：面板和详情页都没有这两处文本，用宽松条件（好友+取消）会误判。
        """
        # OCR 会把「邀请」读成「邀清/邀情」、「级」读成「級」→ 先归一化再比关键字
        title = wq2_normalize(O_WQ_INVITE_TITLE.ocr(self.device.image))
        if '邀请7级' in title or '邀请20级' in title or '推荐' in title:
            logger.debug(f'[WQ] invite dialog by title: {title!r}')
            return True
        try:
            items = O_WQ_INVITE_FRIENDS.detect_and_ocr(self.device.image)
        except Exception:  # noqa: BLE001
            return False
        joined = wq2_normalize(' '.join(str(getattr(item, 'ocr_text', '') or '')
                                        for item in items or []))
        if '邀请7级以上好友' in joined or '邀请20级以上好友' in joined or '推荐' in joined:
            return True
        # 兜底：弹窗特有组合（取消 + 邀请 + 推荐），面板本身没有这组文案
        try:
            full = wq2_normalize(' '.join(
                str(getattr(item, 'ocr_text', '') or '')
                for item in (O_WQ_INVITE_SCAN.detect_and_ocr(self.device.image) or [])))
        except Exception:  # noqa: BLE001
            return False
        return '取消' in full and '邀请' in full and '推荐' in full

    def wq2_click_invite_entry(self) -> bool:
        """用 OCR 在面板左侧找「邀请」入口并点击（坐标会随 UI/分辨率漂移）。

        返回是否用 OCR 命中；未命中时退回固定坐标，保证老环境仍可跑。
        """
        try:
            items = O_WQ_INVITE_ENTRY_SCAN.detect_and_ocr(self.device.image) or []
        except Exception as error:  # noqa: BLE001
            logger.debug(f'wq2 invite entry scan failed: {error!r}')
            items = []
        roi_x, roi_y = O_WQ_INVITE_ENTRY_SCAN.roi[0], O_WQ_INVITE_ENTRY_SCAN.roi[1]
        for item in items:
            text = str(getattr(item, 'ocr_text', '') or '')
            if '邀请' not in text:
                continue
            box = getattr(item, 'box', None)
            if box is None:
                continue
            try:
                x = roi_x + (int(box[0][0]) + int(box[2][0])) // 2
                y = roi_y + (int(box[0][1]) + int(box[2][1])) // 2
            except (IndexError, TypeError):
                continue
            logger.info(f"[WQ] invite entry by OCR: '{text}' at ({x},{y})")
            self.device.click(x, y, control_check=False)
            return True
        logger.warning('[WQ] invite entry not found by OCR, fallback to fixed coordinate')
        self.device.click(*C_WQ_INVITE_ENTRY, control_check=False)
        return False

    def wq2_open_invite_dialog(self, tries: int = 2) -> bool:
        """打开协作邀请弹窗：先 OCR 定位入口，失败退回固定坐标。"""
        for _ in range(tries):
            self.screenshot()
            if self.wq2_invite_dialog_visible():
                return True
            self.wq2_click_invite_entry()
            sleep(1.5)
        self.screenshot()
        return self.wq2_invite_dialog_visible()

    def wq2_friend_names(self) -> list[tuple]:
        """左列好友名单：[(名字, (x, y)), ...]（过滤页签/按钮等噪声）。"""
        try:
            items = O_WQ_INVITE_FRIENDS.detect_and_ocr(self.device.image)
        except Exception as error:  # noqa: BLE001
            logger.debug(f'wq2 friend scan failed: {error!r}')
            return []
        roi_x, roi_y = O_WQ_INVITE_FRIENDS.roi[0], O_WQ_INVITE_FRIENDS.roi[1]
        friends = []
        for item in items or []:
            text_value = str(getattr(item, 'ocr_text', '') or '').strip()
            if not wq2_is_friend_name(text_value):
                continue
            box = getattr(item, 'box', None)
            if box is None:
                continue
            try:
                x1, y1 = int(box[0][0]), int(box[0][1])
                x2, y2 = int(box[2][0]), int(box[2][1])
            except (IndexError, TypeError):
                continue
            # detect_and_ocr 返回 ROI 相对坐标，加回原点
            friends.append((text_value, (roi_x + (x1 + x2) // 2,
                                         roi_y + (y1 + y2) // 2)))
        return friends

    def wq2_invite_one(self, preferred: str = '', exclude=()) -> str:
        """邀请一个好友：开弹窗 → 选中 → 点「邀请」→ 弹窗关闭才算发送成功。"""
        if not self.wq2_open_invite_dialog():
            logger.warning('[WQ] invite: dialog did not open')
            return ''
        friends = [item for item in self.wq2_friend_names()
                   if item[0] not in exclude]
        if not friends:
            logger.warning('[WQ] invite: no friend found in list')
            self.device.click(*C_WQ_INVITE_CANCEL, control_check=False)
            sleep(0.6)
            return ''
        target = next((item for item in friends
                       if preferred and preferred in item[0]), None)
        target = target or friends[0]
        name, (x, y) = target
        logger.info(f'[WQ] invite friend: {name} at ({x},{y})')
        self.device.click(x, y, control_check=False)
        sleep(0.8)
        self.screenshot()
        self.device.click(*C_WQ_INVITE_ENSURE, control_check=False)
        sleep(2.0)
        self.screenshot()
        if self.wq2_invite_dialog_visible():
            # 弹窗没关 = 这次没发出去，取消掉避免卡住
            logger.warning(f'[WQ] invite {name} failed (dialog still open)')
            self.device.click(*C_WQ_INVITE_CANCEL, control_check=False)
            sleep(0.8)
            return ''
        logger.info(f'[WQ] invite sent -> {name}')
        return name

    def wq2_invite_friends(self, count: int = 1, preferred: str = '') -> int:
        """邀请 count 个好友：每位单独开一次弹窗（实测点「邀请」后弹窗会关闭）。"""
        sent = []
        for index in range(count):
            name = self.wq2_invite_one(
                preferred if preferred and preferred not in sent else '',
                exclude=tuple(sent))
            if not name:
                break
            sent.append(name)
            logger.info(f'[WQ] invite {len(sent)}/{count} -> {name}')
            self.wq2_ensure_panel()
        return len(sent)

    def wq2_click_goto(self, goto) -> bool:
        if not goto:
            return False
        self.device.click(goto[0], goto[1], control_check=False)
        sleep(1.5)
        return True

    def wq2_close_detail(self) -> None:
        self.screenshot()
        if self.appear(self.I_UI_BACK_RED):
            self.ui_click_until_disappear(self.I_UI_BACK_RED)
            return
        self.device.click(*C_WQ_CANCEL, control_check=False)
        sleep(0.8)
        if self.wq2_detail_visible():
            self.device.adb_shell(['input', 'keyevent', '4'])
            sleep(0.8)
