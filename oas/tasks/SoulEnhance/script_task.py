# This Python file uses the following encoding: utf-8
"""自动批量强化御魂（SoulEnhance）游戏内执行任务（已完成 1280×720 实机校准）。

实机校准链路（2026-11-28 oas3 验证）：
1. 式神录 -> OCR 点击右侧「御魂」(兼容缘台樱垂等全部皮肤主题) -> 点击「更换」进入御魂主界面。
2. 点击右侧灯笼「整理」 -> 选中「待整理」 -> 一键筛选「重置」+「6星」+「0-2」只看未强化六星胚。
3. 依次点击左侧 4×3 网格，读取中间弹窗 (585,150,910,645) 的号位/套装/主副属性，按平安志28条规则或工作台草稿评估。
4. 命中后点「强化」(748,592) 进入「御魂强化」页：
   - 点击「贪吃鬼」(165,220) -> 按目标等级点「3 / 6 / 9 / 12 / 15」精准投喂经验（若贪吃鬼经验耗尽自动降级吃 4★青吉鬼，绝不吃六星胚）；
   - 点击右下角「强化」(1020,642) -> OCR 复读右侧面板「强化等级」与 2 列副属性 -> 触发平安志数学止损或继续冲级；
   - 达标点弹窗右上角锁头图标 (866,190) 上锁；歪腿点扫把图标 (812,190) 标「弃置」（绝不直接奉纳）。
"""
from __future__ import annotations

from time import sleep
from typing import Any

from module.atom.ocr import RuleOcr
from module.base.timer import Timer
from module.exception import TaskEnd
from module.logger import logger
from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.page import page_main, page_shikigami_records
from tasks.SoulEnhance.config import EnhanceMode, SoulEnhanceConfig
from tasks.SoulEnhance.evaluator import (
    DraftTarget,
    SoulSnapshot,
    decide_after_step,
    evaluate_admission,
    load_workbench_draft,
    parse_gold_text,
    parse_soul_panel_ocr,
)
from tasks.SoulsTidy.assets import SoulsTidyAssets


def group_boxed_ocr_lines(boxed_results: list[Any], y_tol: float = 18.0) -> list[str]:
    """将 detect_and_ocr 返回的零散文本框按纵坐标聚合成行、按横坐标从左到右拼接。"""
    items: list[tuple[float, float, str]] = []
    for br in boxed_results or []:
        text = str(getattr(br, 'ocr_text', '') or '').strip()
        if not text:
            continue
        box = getattr(br, 'box', None)
        if box is None:
            items.append((0.0, 0.0, text))
            continue
        try:
            xs = [float(p[0]) for p in box]
            ys = [float(p[1]) for p in box]
            yc = (min(ys) + max(ys)) / 2.0
            x0 = min(xs)
        except Exception:  # noqa: BLE001
            yc, x0 = 0.0, 0.0
        items.append((yc, x0, text))

    items.sort(key=lambda t: (t[0], t[1]))
    rows: list[list[tuple[float, float, str]]] = []
    for item in items:
        if not rows or abs(item[0] - rows[-1][0][0]) > y_tol:
            rows.append([item])
        else:
            rows[-1].append(item)

    merged: list[str] = []
    for row in rows:
        row.sort(key=lambda t: t[1])
        merged.append(' '.join(t[2] for t in row))
    return merged


class ScriptTask(GameUi, SoulsTidyAssets):
    """自动批量强化御魂任务（1280×720 实机校准版）。"""

    # ---- 1280×720 实机校准区域（xyxy，由 _ocr_xyxy 转为 xywh）----
    ROI_TOP_GOLD = (980, 0, 1265, 68)          # 右上角金币（避开左侧 3609/7500 御魂数）
    ROI_DETAIL_PANEL = (585, 150, 910, 645)    # 整理页点选御魂后的居中详情弹窗
    ROI_ENHANCE_PANEL = (660, 330, 1140, 585)  # 「御魂强化」页右侧等级+主副属性面板
    ROI_ENHANCE_COST = (675, 610, 895, 680)    # 「御魂强化」页左下角消耗金币
    ROI_ENHANCE_BTN = (915, 600, 1125, 685)    # 「御魂强化」页右下角「强化」按钮
    ROI_ENHANCE_TITLE = (80, 5, 310, 72)       # 左上角「御魂强化」标题

    # 御魂整理左侧 4×3 网格实机中心坐标
    GRID_COLS = (142, 260, 378, 496)
    GRID_ROWS = (212, 336, 460)
    GRID_SWIPE_START = (318, 540)
    GRID_SWIPE_END = (318, 175)

    # 整理页关键坐标（1280×720 实机校准）
    POS_TIDY_LANTERN = (1192, 415)      # 右侧「整理」灯笼
    POS_TAB_PENDING = (212, 110)        # 「待整理」页签
    POS_FILTER_RESET = (1102, 650)      # 右下「重置」筛选
    POS_FILTER_6STAR = (1068, 385)      # 星级「6星」
    POS_FILTER_LV0_2 = (750, 455)       # 等级「0-2」
    POS_DETAIL_DISCARD = (812, 190)     # 详情弹窗顶部「弃置」扫把图标（仅作用于当前单颗）
    POS_DETAIL_LOCK = (866, 190)        # 详情弹窗顶部「锁定」锁头图标（仅作用于当前单颗）
    POS_DETAIL_ENHANCE = (748, 592)     # 详情弹窗底部「强化」按钮

    # 御魂强化页关键坐标（1280×720 实机校准）
    POS_ENH_BACK = (47, 42)             # 左上角黄色返回（回整理页）
    POS_GREED_ICON = (165, 220)         # 左上角「贪吃鬼」喂养入口
    POS_QINGJIGUI_4 = (282, 220)        # 4星青吉鬼素材（贪吃鬼经验不足时兜底）
    POS_ENH_DO = (1020, 642)            # 右下角「强化」执行按钮
    # 贪吃鬼弹窗底部「所需强化等级: 3 / 6 / 9 / 12 / 15」精准按钮坐标
    GREED_LEVEL_POS = {
        3: (287, 480),
        6: (344, 480),
        9: (401, 480),
        12: (458, 480),
        15: (515, 480),
    }

    # ---------- OCR & 基础点击原语 ----------

    @staticmethod
    def _ocr_xyxy(box_xyxy: tuple[int, int, int, int], keyword: str = '',
                  mode: str = 'Full', name: str = 'se_ocr') -> RuleOcr:
        x1, y1, x2, y2 = box_xyxy
        roi = (int(x1), int(y1), max(1, int(x2 - x1)), max(1, int(y2 - y1)))
        return RuleOcr(roi=roi, area=roi, mode=mode, method='Default', keyword=keyword, name=name)

    def _detect_boxes(self, box_xyxy: tuple[int, int, int, int], name: str = 'se_detect') -> list[Any]:
        rule = self._ocr_xyxy(box_xyxy, keyword='', mode='Full', name=name)
        try:
            return rule.detect_and_ocr(self.device.image) or []
        except Exception as exc:  # noqa: BLE001
            logger.warning(f'[SoulEnhance] OCR 识别异常 ({name}): {exc}')
            return []

    def _read_roi_lines(self, box_xyxy: tuple[int, int, int, int], name: str = 'se_lines') -> list[str]:
        boxes = self._detect_boxes(box_xyxy, name=name)
        return group_boxed_ocr_lines(boxes)

    def _find_text_center(self, box_xyxy: tuple[int, int, int, int],
                          keywords: tuple[str, ...] | list[str],
                          name: str = 'se_find') -> tuple[int, int, str] | None:
        boxes = self._detect_boxes(box_xyxy, name=name)
        x_off, y_off = int(box_xyxy[0]), int(box_xyxy[1])
        for br in boxes:
            text = str(getattr(br, 'ocr_text', '') or '').strip()
            if not text:
                continue
            for kw in keywords:
                if kw and kw in text:
                    box = getattr(br, 'box', None)
                    if box is not None:
                        xs = [float(p[0]) for p in box]
                        ys = [float(p[1]) for p in box]
                        cx = int(x_off + (min(xs) + max(xs)) / 2.0)
                        cy = int(y_off + (min(ys) + max(ys)) / 2.0)
                        return cx, cy, text
        return None

    def _find_and_click_text(self, box_xyxy: tuple[int, int, int, int],
                             keywords: tuple[str, ...] | list[str],
                             name: str = 'se_click',
                             wait_after: float = 0.6) -> bool:
        hit = self._find_text_center(box_xyxy, keywords, name=name)
        if not hit:
            return False
        cx, cy, text = hit
        logger.info(f'[SoulEnhance] OCR 点击 [{text}] @ ({cx}, {cy})')
        self.device.click(cx, cy, control_name=name)
        if wait_after > 0:
            sleep(wait_after)
        return True

    def _click_xy(self, x: int, y: int, name: str = 'se_tap', wait_after: float = 0.45) -> None:
        self.device.click(int(x), int(y), control_check=False)
        if wait_after > 0:
            sleep(wait_after)

    def _swipe_grid_page(self) -> None:
        x1, y1 = self.GRID_SWIPE_START
        x2, y2 = self.GRID_SWIPE_END
        self.device.swipe(p1=(x1, y1), p2=(x2, y2), duration=0.45)
        sleep(0.75)

    def _wait_enhance_anim(self) -> None:
        sleep(1.45)

    def _dismiss_enhance_result(self) -> None:
        """关闭强化后的「强化成功 / 属性变化」结算浮层，直到右侧面板恢复显示「强化等级」。"""
        for _ in range(4):
            self.screenshot()
            lines = self._read_roi_lines(self.ROI_ENHANCE_PANEL, name='se_chk_enh_panel')
            if any('强化等级' in ln for ln in lines):
                return
            # 点右侧暗区空白处关闭结算浮层，不误触任何按钮或狗粮
            self._click_xy(1180, 220, name='se_dismiss_result', wait_after=0.65)

    # ---------- 导航：进入 / 退出御魂界面（兼容所有式神录主题）----------

    def _in_souls_page(self) -> bool:
        """判断是否已进入御魂主界面（左上角「御魂」标题 + 右侧「装配/奉纳/整理」灯笼）。"""
        if self.appear(self.I_ST_GREED) and self.appear(self.I_ST_TIDY):
            return True
        if self._find_text_center((70, 5, 220, 75), ('御魂',), name='se_title_souls'):
            if self._find_text_center((1120, 80, 1275, 520), ('整理', '奉纳', '装配'), name='se_lantern_chk'):
                return True
        return False

    def goto_souls(self) -> bool:
        """从式神录进入御魂主界面（优先 OCR 点击「御魂」和「更换」，彻底兼容缘台樱垂等全部皮肤）。"""
        timer = Timer(35).start()
        while not timer.reached():
            self.screenshot()
            if self._in_souls_page():
                self.ocr_appear_click(self.O_ST_OVERFLOW)
                logger.info('[SoulEnhance] 已进入御魂主界面')
                return True

            # 1) 已切到御魂轮盘页，点中央「更换」进入御魂仓库
            if self._find_and_click_text((820, 180, 1000, 325), ('更换',), name='se_replace', wait_after=1.0):
                continue
            if self.appear_then_click(self.I_ST_REPLACE, interval=1.2):
                continue

            # 2) 若仍在「式神录列表总览页」（左上可见「我的式神」），先点进入详情/御魂页
            if self._find_text_center((20, 60, 260, 135), ('我的式神',), name='se_in_rec_list'):
                self._click_xy(1225, 360, name='se_open_detail', wait_after=1.0)
                continue

            # 3) 已在式神详情页：点击右侧竖排「御魂」（兼容缘台樱垂 y≈270 与默认主题）
            if self._find_and_click_text((1140, 160, 1275, 360), ('御魂',), name='se_tab_souls', wait_after=0.9):
                continue
            if self.appear_then_click(self.I_ST_SOULS, interval=1.2):
                continue
            if self.appear_then_click(self.I_ST_SOULS_CLOSE, interval=1.2):
                continue

            # 兜底点右侧第二朵花（御魂页签实测在 1215, 270）
            self._click_xy(1215, 270, name='se_tab_souls_xy', wait_after=1.0)

        logger.warning('[SoulEnhance] 进入御魂主界面超时')
        return False

    def back_records(self) -> None:
        """退回式神录（安全带超时）。"""
        timer = Timer(20).start()
        while not timer.reached():
            self.screenshot()
            if self.appear(self.I_CHECK_RECORDS) or self._find_text_center((70, 5, 240, 72), ('式神录',), name='se_chk_rec'):
                return
            if self.appear_then_click(self.I_UI_BACK_YELLOW, interval=1.2):
                continue
            self._click_xy(*self.POS_ENH_BACK, name='se_back_xy', wait_after=0.9)

    def _open_tidy_list(self) -> None:
        """从御魂主界面点右侧「整理」灯笼，进入「整理 -> 待整理」列表页。"""
        timer = Timer(12).start()
        while not timer.reached():
            self.screenshot()
            if self._find_text_center((120, 75, 420, 150), ('待整理',), name='se_in_tidy'):
                # 确保选中「待整理」页签
                self._click_xy(*self.POS_TAB_PENDING, name='se_tab_pending', wait_after=0.5)
                return
            if self._find_and_click_text((1130, 340, 1265, 490), ('整理',), name='se_open_tidy', wait_after=0.9):
                continue
            self._click_xy(*self.POS_TIDY_LANTERN, name='se_open_tidy_xy', wait_after=0.9)

    def _prepare_sort_filter(self) -> None:
        """一键重置筛选并勾选「6星」+「0-2」只展示未强化六星坯，大幅提速。"""
        self.screenshot()
        # 1. 点「重置」清空历史筛选残留
        if not self._find_and_click_text((1040, 610, 1170, 695), ('重置',), name='se_filter_reset', wait_after=0.5):
            self._click_xy(*self.POS_FILTER_RESET, name='se_filter_reset_xy', wait_after=0.5)
        self.screenshot()
        # 2. 勾选「6星」
        if not self._find_and_click_text((980, 345, 1125, 425), ('6星',), name='se_filter_6star', wait_after=0.45):
            self._click_xy(*self.POS_FILTER_6STAR, name='se_filter_6star_xy', wait_after=0.45)
        self.screenshot()
        # 3. 勾选「0-2」只看未强化胚子
        if not self._find_and_click_text((700, 415, 815, 495), ('0-2',), name='se_filter_lv0', wait_after=0.6):
            self._click_xy(*self.POS_FILTER_LV0_2, name='se_filter_lv0_xy', wait_after=0.6)
        logger.info('[SoulEnhance] 已应用筛选：待整理 · 6星 · 等级0-2')

    # ---------- 游戏状态读取 ----------

    def _read_gold(self) -> int | None:
        lines = self._read_roi_lines(self.ROI_TOP_GOLD, name='se_gold')
        return parse_gold_text(lines)

    def _read_selected_soul(self, in_enhance_dialog: bool = False) -> tuple[SoulSnapshot, bool]:
        roi = self.ROI_ENHANCE_PANEL if in_enhance_dialog else self.ROI_DETAIL_PANEL
        lines = self._read_roi_lines(roi, name='se_panel_enh' if in_enhance_dialog else 'se_panel_detail')
        snap = parse_soul_panel_ocr(lines)
        joined = ' '.join(lines)
        is_locked = any(k in joined for k in ('已锁定', '解除锁定', '已装备', '装备中', '方案中'))
        return snap, is_locked

    def _in_enhance_page(self) -> bool:
        return bool(self._find_text_center(self.ROI_ENHANCE_TITLE, ('御魂强化',), name='se_chk_enh_title'))

    def _close_enhance_dialog(self) -> None:
        """从「御魂强化」页点左上角返回退回「整理」列表页。"""
        for _ in range(3):
            self.screenshot()
            if not self._in_enhance_page():
                return
            self._click_xy(*self.POS_ENH_BACK, name='se_enh_back', wait_after=0.8)

    def _dismiss_confirm_if_any(self) -> None:
        self.screenshot()
        if self.appear_then_click(self.I_UI_CONFIRM, interval=0.5):
            sleep(0.5)
            return
        self._find_and_click_text((420, 320, 920, 560), ('确定', '继续强化', '确认'), name='se_confirm_modal', wait_after=0.5)

    def _maybe_save_debug_shot(self, tag: str) -> None:
        import os as _os
        out_dir = _os.environ.get('SE_DEBUG_SHOT_DIR', '').strip()
        if not out_dir or getattr(self, 'device', None) is None or self.device.image is None:
            return
        try:
            import cv2 as _cv2
            _os.makedirs(out_dir, exist_ok=True)
            _cv2.imwrite(_os.path.join(out_dir, f'{tag}.png'), self.device.image)
        except Exception:  # noqa: BLE001
            pass

    def _mark_lock(self) -> bool:
        self._close_enhance_dialog()
        self.screenshot()
        self._maybe_save_debug_shot('after_close_for_lock')
        # 整理页详情弹窗顶部右上角锁头图标 (866, 190)，仅作用于当前单颗御魂
        if self._find_text_center(self.ROI_DETAIL_PANEL, ('强化',), name='se_lock_detail_chk'):
            self._click_xy(*self.POS_DETAIL_LOCK, name='se_lock_icon', wait_after=0.5)
            logger.info('[SoulEnhance] 已点击详情弹窗锁头图标上锁')
            return True
        ok = self._find_and_click_text((600, 150, 950, 650), ('锁定', '上锁'), name='se_lock', wait_after=0.5)
        logger.info(f'[SoulEnhance] 兜底文本上锁结果: {ok}')
        return ok

    def _mark_discard(self) -> bool:
        self._close_enhance_dialog()
        self.screenshot()
        self._maybe_save_debug_shot('after_close_for_discard')
        # 整理页详情弹窗顶部扫把图标 (812, 190)，只弃置当前单颗（避免底栏批量弃置误伤多选）
        if self._find_text_center(self.ROI_DETAIL_PANEL, ('强化',), name='se_discard_detail_chk'):
            self._click_xy(*self.POS_DETAIL_DISCARD, name='se_discard_icon', wait_after=0.6)
            self._dismiss_confirm_if_any()
            logger.info('[SoulEnhance] 已点击详情弹窗扫把图标标记弃置')
            return True
        clicked = self._find_and_click_text((600, 150, 950, 650), ('弃置', '标记弃置'), name='se_discard', wait_after=0.6)
        if clicked:
            self._dismiss_confirm_if_any()
        logger.info(f'[SoulEnhance] 兜底文本标弃置结果: {clicked}')
        return clicked

    def _read_enhance_cost(self) -> int:
        lines = self._read_roi_lines(self.ROI_ENHANCE_COST, name='se_enh_cost')
        val = parse_gold_text(lines)
        if val is not None:
            return val
        import re as _re
        m = _re.search(r'(\d+)', ' '.join(lines).replace(',', ''))
        return int(m.group(1)) if m else 0

    def _feed_to_level(self, next_lv: int) -> bool:
        """通过「贪吃鬼」一键精准填料到 next_lv（3/6/9/12/15），贪吃鬼经验不足时兜底点 4★青吉鬼。"""
        # 规范到游戏支持的档位 3/6/9/12/15
        lv_btn = min((3, 6, 9, 12, 15), key=lambda m: abs(m - next_lv))
        # 1) 点「贪吃鬼」打开「使用经验 / 所需强化等级」弹窗
        self._click_xy(*self.POS_GREED_ICON, name='se_open_greed', wait_after=0.6)
        self.screenshot()
        if self._find_text_center((210, 180, 560, 530), ('使用经验', '所需强化等级'), name='se_greed_popup'):
            bx, by = self.GREED_LEVEL_POS[lv_btn]
            self._click_xy(bx, by, name=f'se_greed_lv{lv_btn}', wait_after=0.45)
            # 点空白区收起贪吃鬼弹窗
            self._click_xy(615, 220, name='se_close_greed_popup', wait_after=0.35)
            self.screenshot()
            if self._read_enhance_cost() > 0:
                return True

        # 2) 兜底：若贪吃鬼经验为 0，点 4★ 青吉鬼素材 (282, 220) 喂养（绝不勾选普通六星御魂）
        for _ in range(4):
            self._click_xy(*self.POS_QINGJIGUI_4, name='se_feed_qjg4', wait_after=0.35)
            self.screenshot()
            if self._read_enhance_cost() > 0:
                return True
        return False

    # ---------- 单颗御魂强化状态机 ----------

    def _enhance_one_soul(self, initial: SoulSnapshot, strategy: str, cfg: SoulEnhanceConfig,
                          smart_profile: dict[str, Any] | None = None) -> dict[str, Any]:
        """执行单颗御魂的分段强化 / 直拉与止损判定。"""
        # 1. 从整理页详情弹窗点击「强化」进入「御魂强化」页
        self.screenshot()
        entered = self._find_and_click_text((650, 540, 860, 645), ('强化', '去强化'), name='se_enter_enh', wait_after=0.9)
        if not entered:
            return {'outcome': 'skipped', 'reason': '未找到强化入口按钮', 'final': initial}

        prev = initial
        bad_rolls = 0
        initial_legs = initial.sub_count
        rolls_map: dict[str, int] = {}
        stagnant_count = 0
        max_steps = 8

        for step_idx in range(max_steps):
            self.screenshot()
            gold = self._read_gold()
            if gold is not None and gold < int(cfg.min_gold_reserve):
                self._close_enhance_dialog()
                return {
                    'outcome': 'gold_low',
                    'reason': f'金币低于安全保留线 ({gold:,} < {cfg.min_gold_reserve:,})',
                    'final': prev,
                }

            # 计算本步目标等级：开启阶梯止损每次升 +3；关闭止损直拉到 target_level
            if cfg.enable_step_stop_loss:
                next_lv = min(int(cfg.target_level), ((int(prev.level) // 3) + 1) * 3)
            else:
                next_lv = int(cfg.target_level)

            # 2. 喂料（贪吃鬼精准升档 / 4★青吉鬼兜底）
            if not self._feed_to_level(next_lv):
                self._close_enhance_dialog()
                return {'outcome': 'fodder_empty', 'reason': '检测到贪吃鬼经验与青吉鬼狗粮不足，安全停止', 'final': prev}

            # 3. 点击右下角「强化」按钮
            clicked_enh = self._find_and_click_text(self.ROI_ENHANCE_BTN, ('强化',), name='se_do_enhance', wait_after=0.5)
            if not clicked_enh:
                self._click_xy(*self.POS_ENH_DO, name='se_do_enhance_xy', wait_after=0.5)

            self._dismiss_confirm_if_any()
            self._wait_enhance_anim()
            self._dismiss_enhance_result()

            # 4. 读取强化后属性面板
            self.screenshot()
            curr, _ = self._read_selected_soul(in_enhance_dialog=True)
            if curr.level <= prev.level:
                self._dismiss_enhance_result()
                self.screenshot()
                curr, _ = self._read_selected_soul(in_enhance_dialog=True)

            if curr.level <= prev.level:
                stagnant_count += 1
                logger.warning(f'[SoulEnhance] 第 {step_idx + 1} 步等级未变化 (+{prev.level} -> +{curr.level})')
                if stagnant_count >= 2:
                    self._close_enhance_dialog()
                    return {
                        'outcome': 'fodder_empty',
                        'reason': '连续两次强化后等级未提升（狗粮或金币耗尽），安全停止',
                        'final': prev,
                    }
                continue

            stagnant_count = 0
            if not curr.set_name:
                curr.set_name = prev.set_name
            if not curr.slot:
                curr.slot = prev.slot
            if not curr.main_attr:
                curr.main_attr = prev.main_attr

            # 5. 核心止损/继续/上锁判定
            dec = decide_after_step(
                prev, curr, strategy, bad_rolls, cfg,
                rolls_map=rolls_map, initial_legs=initial_legs,
                smart_profile=smart_profile,
            )
            action = dec['action']
            bad_rolls = int(dec['bad_rolls'])
            if isinstance(dec.get('rolls_map'), dict):
                rolls_map = dict(dec['rolls_map'])
            logger.info(
                f"[SoulEnhance] {curr.set_name}{curr.slot}号 +{prev.level}->+{curr.level} "
                f"| 判定={action} | {dec['reason']}"
            )

            if action == 'continue':
                prev = curr
                continue
            if action == 'finish_lock':
                self._mark_lock()
                return {'outcome': 'locked', 'reason': dec['reason'], 'final': curr}
            if action == 'finish_keep':
                self._close_enhance_dialog()
                return {'outcome': 'kept', 'reason': dec['reason'], 'final': curr}
            if action == 'stop_discard':
                self._mark_discard()
                return {'outcome': 'discarded', 'reason': dec['reason'], 'final': curr}
            self._close_enhance_dialog()
            return {'outcome': 'stopped', 'reason': dec['reason'], 'final': curr}

        self._close_enhance_dialog()
        return {'outcome': 'kept', 'reason': f'达到最大步数上限 (+{prev.level})', 'final': prev}

    # ---------- 主批处理流程 ----------

    @staticmethod
    def _soul_fingerprint(snap: SoulSnapshot) -> tuple:
        subs = tuple(sorted((k, round(float(v), 2)) for k, v in snap.substats.items()))
        return (snap.set_name, snap.slot, snap.level, snap.main_attr, round(float(snap.main_val), 2), subs)

    def run_enhance(self, cfg_override: SoulEnhanceConfig | None = None,
                    draft_override: list[DraftTarget] | None = None,
                    max_pages: int = 12,
                    navigate: bool = True,
                    profile_override: dict[str, Any] | None = None) -> dict[str, Any]:
        """执行一次完整的御魂批量强化流程并返回结构化战报。"""
        cfg = cfg_override or self.config.soul_enhance.soul_enhance_config
        mode_val = cfg.mode.value if hasattr(cfg.mode, 'value') else str(cfg.mode)

        stats: dict[str, Any] = {
            'mode': mode_val,
            'dry_run': bool(cfg.dry_run),
            'draft_source': '',
            'draft_total': 0,
            'profile_source': '',
            'scanned': 0,
            'processed': 0,
            'previewed': 0,
            'locked': 0,
            'kept': 0,
            'discarded': 0,
            'stopped': 0,
            'skipped': 0,
            'stop_reason': '扫描完成',
            'items': [],
        }

        # 0. 加载账号专属动态留存画像（社区御魂趋势 + 本地式神池 + 本地御魂仓库缺口，24h 缓存）
        smart_profile: dict[str, Any] | None = profile_override
        if smart_profile is None and bool(getattr(cfg, 'enable_smart_profile', True)):
            try:
                from tasks.SoulEnhance.advisor import get_smart_profile
                smart_profile = get_smart_profile(
                    tier=cfg.maturity_tier,
                    ttl_hours=float(getattr(cfg, 'profile_cache_hours', 24) or 24),
                )
                stats['profile_source'] = str(smart_profile.get('source') or '')
                cache_tag = '缓存命中' if smart_profile.get('from_cache') else '实时计算'
                logger.info(
                    f"[SoulEnhance] 账号动态策略画像({cache_tag}, 来源={stats['profile_source']}): "
                    f"{smart_profile.get('summary', '')}"
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(f'[SoulEnhance] 动态策略画像加载失败，按标准平安志规则运行: {exc}')
                smart_profile = None

        # 1. 加载工作台强化草稿清单
        draft_targets: list[DraftTarget] | None = None
        if draft_override is not None:
            draft_targets = list(draft_override)
            stats['draft_source'] = 'override'
            stats['draft_total'] = len(draft_targets)
        elif mode_val in (EnhanceMode.WORKBENCH_DRAFT.value, EnhanceMode.HYBRID.value):
            draft_info = load_workbench_draft(cfg)
            draft_targets = list(draft_info.get('targets') or [])
            stats['draft_source'] = str(draft_info.get('source') or '')
            stats['draft_total'] = len(draft_targets)
            logger.info(
                f"[SoulEnhance] 已加载强化草稿：来源={stats['draft_source']}，共 {stats['draft_total']} 颗候选"
            )
            if mode_val == EnhanceMode.WORKBENCH_DRAFT.value and not draft_targets:
                stats['stop_reason'] = '工作台暂无强化草稿清单（请先在工作台生成强化草稿，或开启自动补全）'
                logger.warning(f"[SoulEnhance] {stats['stop_reason']}")
                return stats

        # 2. 导航至御魂整理列表并筛选 6★ 0-2 级
        if navigate:
            self.goto_page(page_shikigami_records)
            if not self.goto_souls():
                stats['stop_reason'] = '进入御魂主界面失败'
                return stats
            self._open_tidy_list()
            self._prepare_sort_filter()

        seen_fingerprints: set[tuple] = set()

        try:
            for page_idx in range(max_pages):
                page_new_count = 0
                halted = False

                for gy in self.GRID_ROWS:
                    for gx in self.GRID_COLS:
                        done_cnt = stats['previewed'] if cfg.dry_run else stats['processed']
                        if done_cnt >= int(cfg.max_enhance_count):
                            stats['stop_reason'] = f'已达到单次最大强化数量上限 ({cfg.max_enhance_count})'
                            halted = True
                            break

                        if (mode_val == EnhanceMode.WORKBENCH_DRAFT.value and draft_targets
                                and all(t.matched for t in draft_targets)):
                            stats['stop_reason'] = '工作台强化草稿清单已全部处理完毕'
                            halted = True
                            break

                        self.screenshot()
                        gold = self._read_gold()
                        if gold is not None and gold < int(cfg.min_gold_reserve):
                            stats['stop_reason'] = f'金币低于安全保留线 ({gold:,} < {cfg.min_gold_reserve:,})'
                            logger.warning(f"[SoulEnhance] {stats['stop_reason']}")
                            halted = True
                            break

                        # 点选当前格子打开居中详情弹窗，读取属性
                        self._click_xy(gx, gy, name='se_grid_slot', wait_after=0.5)
                        self.screenshot()
                        snap, is_locked = self._read_selected_soul(in_enhance_dialog=False)
                        if not snap.main_attr and not snap.substats:
                            continue

                        fp = self._soul_fingerprint(snap)
                        if fp in seen_fingerprints:
                            # 取消多选勾选
                            self._click_xy(gx, gy, name='se_uncheck_slot', wait_after=0.25)
                            continue
                        seen_fingerprints.add(fp)
                        page_new_count += 1
                        stats['scanned'] += 1

                        if is_locked:
                            stats['skipped'] += 1
                            logger.info(f'[SoulEnhance] 跳过已锁定/已装备御魂: {snap.set_name}{snap.slot}号 +{snap.level}')
                            self._click_xy(gx, gy, name='se_uncheck_slot', wait_after=0.25)
                            continue

                        admit = evaluate_admission(
                            snap, cfg, draft_targets=draft_targets, smart_profile=smart_profile,
                        )
                        if not admit['admit']:
                            stats['skipped'] += 1
                            logger.info(
                                f"[SoulEnhance] 跳过 {snap.set_name}{snap.slot}号 +{snap.level} "
                                f"主={snap.main_attr} 副={snap.substats} | 原因: {admit['reason']}"
                            )
                            self._click_xy(gx, gy, name='se_uncheck_slot', wait_after=0.25)
                            continue

                        matched_draft: DraftTarget | None = admit.get('draft')
                        if cfg.dry_run:
                            if matched_draft is not None:
                                matched_draft.matched = True
                            stats['previewed'] += 1
                            rec = {
                                'set': snap.set_name,
                                'slot': snap.slot,
                                'level': snap.level,
                                'main': snap.main_attr,
                                'substats': dict(snap.substats),
                                'outcome': 'dry_run_preview',
                                'reason': admit['reason'],
                            }
                            stats['items'].append(rec)
                            logger.info(
                                f"[SoulEnhance][试跑预览] {snap.set_name}{snap.slot}号 +{snap.level} "
                                f"主={snap.main_attr} 副={snap.substats} | 命中原因: {admit['reason']}"
                            )
                            self._click_xy(gx, gy, name='se_uncheck_slot', wait_after=0.25)
                            continue

                        # 实战强化这颗御魂
                        res = self._enhance_one_soul(snap, admit['mode_used'], cfg, smart_profile=smart_profile)
                        outcome = res['outcome']
                        if matched_draft is not None and outcome not in ('gold_low', 'fodder_empty', 'skipped'):
                            matched_draft.matched = True

                        if outcome in ('gold_low', 'fodder_empty'):
                            stats['stop_reason'] = res['reason']
                            logger.warning(f"[SoulEnhance] 触发安全熔断: {res['reason']}")
                            halted = True
                            break

                        if outcome == 'skipped':
                            stats['skipped'] += 1
                            continue

                        stats['processed'] += 1
                        if outcome in ('locked', 'kept', 'discarded', 'stopped'):
                            stats[outcome] += 1
                        final_snap: SoulSnapshot = res['final']
                        stats['items'].append({
                            'set': final_snap.set_name,
                            'slot': final_snap.slot,
                            'from_level': snap.level,
                            'to_level': final_snap.level,
                            'main': final_snap.main_attr,
                            'substats': dict(final_snap.substats),
                            'outcome': outcome,
                            'reason': res['reason'],
                        })

                    if halted:
                        break

                if halted:
                    break
                if page_new_count == 0 and page_idx > 0:
                    stats['stop_reason'] = '已翻至仓库底部，无更多未扫描御魂'
                    break
                if page_idx + 1 < max_pages:
                    self._swipe_grid_page()
        finally:
            if navigate:
                self._close_enhance_dialog()
                self.back_records()
                self.goto_page(page_main)

        self._log_summary(stats)
        return stats

    @staticmethod
    def _log_summary(stats: dict[str, Any]) -> None:
        logger.hr('自动强化御魂 总结')
        logger.info(
            f"[SoulEnhance] 模式={stats['mode']} | 试跑={stats['dry_run']} | "
            f"扫描={stats['scanned']} | 强化={stats['processed']} | 预览命中={stats['previewed']} | "
            f"拉满上锁={stats['locked']} | 保留={stats['kept']} | 歪腿标弃置={stats['discarded']} | "
            f"跳过={stats['skipped']}"
        )
        logger.info(f"[SoulEnhance] 结束原因: {stats['stop_reason']}")

    def run(self):
        self.run_enhance()
        self.set_next_run(task='SoulEnhance', success=True, finish=True)
        raise TaskEnd('SoulEnhance')


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    c = Config('oas3')
    d = Device(c)
    ScriptTask(c, d).run()
