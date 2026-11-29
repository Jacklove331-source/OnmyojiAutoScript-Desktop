"""通过游戏的「御魂批量强化」页面提交整批升级，逐档复用原止损规则。"""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from time import sleep
from typing import Any

from module.logger import logger
from tasks.SoulEnhance.evaluator import (
    SoulSnapshot, decide_after_step, evaluate_admission, parse_gold_text,
)


class BatchUiError(RuntimeError):
    """页面、目标或消耗无法核对时结束当前任务。"""


def identity(soul: SoulSnapshot) -> tuple:
    return soul.set_name, soul.slot, soul.main_attr


@dataclass
class Candidate:
    initial: SoulSnapshot
    current: SoulSnapshot
    strategy: str
    position: tuple[int, int]
    draft: Any = None
    bad_rolls: int = 0
    rolls_map: dict[str, int] = field(default_factory=dict)


class BatchEnhancer:
    # 单批最多六颗，全部预览卡片可见后才允许提交。
    BATCH_SIZE = 6
    LEVELS = (3, 6, 9, 12, 15)
    TITLE = (65, 0, 450, 85)
    CARDS = (35, 140, 640, 610)
    LEVEL_ROW = (685, 135, 1060, 225)
    MATERIALS = (675, 230, 1190, 370)
    COST = (945, 610, 1160, 690)
    ACTION = (1115, 570, 1278, 718)

    def __init__(self, task, cfg, draft_targets, profile, stats, max_pages):
        self.task = task
        self.cfg = cfg
        self.draft_targets = draft_targets
        self.profile = profile
        self.stats = stats
        self.max_pages = max(1, int(max_pages))
        self.seen: set[tuple] = set()
        self.opened = False

    @staticmethod
    def _text(value):
        return re.sub(r'\s+', '', str(value or '')).replace('－', '-').replace('—', '-')

    def _shot(self):
        self.task.screenshot()
        image = self.task.device.image
        if image is None or image.shape[:2] != (720, 1280):
            raise BatchUiError('批量强化要求 1280×720 游戏画面，当前画面尺寸不符')

    def _text_box(self, roi, keyword, exact=False):
        for item in self.task._detect_boxes(roi, name='se_batch_text'):
            text = self._text(getattr(item, 'ocr_text', ''))
            if (text == keyword if exact else keyword in text):
                points = getattr(item, 'box', None)
                if points is None:
                    continue
                xs = [float(p[0]) for p in points]
                ys = [float(p[1]) for p in points]
                return (int(roi[0] + min(xs)), int(roi[1] + min(ys)),
                        int(roi[0] + max(xs)), int(roi[1] + max(ys)))
        return None

    def _button(self, roi, word, name):
        rect = self._text_box(roi, word)
        if rect:
            self.task._click_xy((rect[0]+rect[2])//2, (rect[1]+rect[3])//2, name=name)
            return True
        # 游戏右下角印章按钮会把「计算 / 强化」拆成两个竖排 OCR 框。
        boxes = self.task._detect_boxes(roi, name='se_batch_stamp')
        hits = [item for item in boxes if self._text(getattr(item, 'ocr_text', ''))
                and self._text(item.ocr_text) in word and getattr(item,'box',None) is not None]
        hits.sort(key=lambda item:(min(p[1] for p in item.box),min(p[0] for p in item.box)))
        if ''.join(self._text(item.ocr_text) for item in hits) == word:
            coords = [p for item in hits for p in item.box]
            self.task._click_xy(int(roi[0]+sum(p[0] for p in coords)/len(coords)),
                                int(roi[1]+sum(p[1] for p in coords)/len(coords)), name=name)
            return True
        return False

    def _in_batch(self):
        return '御魂批量强化' in self._text(''.join(self.task._read_roi_lines(self.TITLE,name='se_batch_title')))

    def _close_detail(self):
        self.task._click_xy(642, 685, name='se_batch_close_detail', wait_after=.25)

    def _clear_selection(self):
        """全选后取消全选，清掉跨页残留选中；此处只操作整理页选择状态。"""
        self._shot()
        rect = self._text_box((360, 65, 625, 155), '全选')
        if not rect:
            raise BatchUiError('未识别整理页全选控件，未提交批量强化')
        point = self._checkbox_point(rect)
        # 先观察当前复选框，再统一设为全选，最后清空。
        if not self._checked(point):
            self.task._click_xy(*point, name='se_batch_select_all', wait_after=.25)
            self._shot()
            if not self._checked(point):
                raise BatchUiError('无法确认御魂全选状态')
        self.task._click_xy(*point, name='se_batch_clear_all', wait_after=.25)
        self._shot()
        if self._checked(point):
            raise BatchUiError('无法清空原有御魂选择')

    def _checkbox_point(self, label_rect):
        import cv2
        left,top,_,bottom = label_rect
        cy = (top+bottom)//2
        x0,y0 = max(0,left-62),max(0,cy-25)
        patch = self.task.device.image[y0:cy+26,x0:left-5]
        edges = cv2.Canny(cv2.cvtColor(patch,cv2.COLOR_BGR2GRAY),35,95)
        contours,_ = cv2.findContours(edges,cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)
        candidates = []
        for contour in contours:
            x,y,w,h = cv2.boundingRect(contour)
            if 12 <= w <= 43 and 12 <= h <= 43 and .6 <= w/h <= 1.5:
                center = (x0+x+w//2,y0+y+h//2)
                if abs(center[1]-cy) <= 13:
                    candidates.append((abs(center[1]-cy),-w*h,center))
        if not candidates:
            raise BatchUiError('未识别文字左侧的复选框，未提交强化')
        return min(candidates)[2]

    def _checked(self, point):
        import cv2
        x, y = point
        image = self.task.device.image
        patch = image[max(0,y-4):y+5, max(0,x-4):x+5]
        if patch.shape[:2] != (9, 9):
            raise BatchUiError('复选框超出当前画面')
        # 实心白色勾位于菱形内部；空框的金色边线不参与此区域判断。
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        return float(((hsv[:,:,2] >= 190) & (hsv[:,:,1] <= 105)).mean()) >= .15

    def _filter_level(self, level):
        self.task._prepare_sort_filter(level=level)
        self._clear_selection()
        # 筛选或上次批次会改变列表位置；先回到顶部再按属性定位。
        import cv2
        previous = None
        for _ in range(self.max_pages):
            self._shot()
            small = cv2.resize(self.task.device.image[145:570,70:600],(32,32))
            signature = (small//16).tobytes()
            if signature == previous:break
            previous = signature
            self.task.device.swipe(p1=(318,180),p2=(318,550),duration=.35)
            sleep(.4)

    def _complete(self, snapshot):
        return bool(snapshot.set_name and snapshot.slot in range(1, 7)
                    and snapshot.main_attr and snapshot.substats)

    def _scan(self, wanted=None):
        """初次只取同页候选；续档按完整属性指纹重新定位，不沿用变化前的格子。"""
        group = []
        found = set()
        reserved_drafts = set()
        level = min(item.current.level for item in wanted) if wanted else 0
        self._filter_level(level)
        wanted_map = {self.task._soul_fingerprint(item.current): item for item in wanted or []}
        pages_seen = set()
        for _ in range(self.max_pages):
            page_fps = []
            self._shot()
            positions = self._positions((65,140,610,580))
            if not positions:
                empty = ''.join(self.task._read_roi_lines((40,160,600,570),name='se_batch_empty'))
                if any(word in empty for word in ('暂无','没有','无符合','未找到')):break
                raise BatchUiError('无法识别整理列表御魂卡片，未提交本批强化')
            for gx,gy in positions:
                self._close_detail()
                self.task._click_xy(gx, gy, name='se_batch_inspect', wait_after=.35)
                self._shot()
                soul, locked = self.task._read_selected_soul()
                fp = self.task._soul_fingerprint(soul)
                if not self._complete(soul):
                    # 读不到详情时无法知道点击是否改变了选中，整批停止并清理。
                    raise BatchUiError('未能完整读取御魂详情，未提交本批强化')
                page_fps.append(fp)
                if wanted is not None:
                    if fp in found:
                        # 翻页有重叠：本次点击取消了已选项，恢复它。
                        self.task._click_xy(gx, gy, name='se_batch_restore_selected', wait_after=.2)
                    elif fp in wanted_map and not locked:
                        group.append(wanted_map[fp]);found.add(fp)
                    else:
                        self.task._click_xy(gx, gy, name='se_batch_uncheck', wait_after=.2)
                else:
                    self.task._click_xy(gx, gy, name='se_batch_uncheck', wait_after=.2)
                    if fp in self.seen:
                        continue
                    self.seen.add(fp);self.stats['scanned'] += 1
                    if locked:
                        self.stats['skipped'] += 1
                        continue
                    admit = evaluate_admission(soul, self.cfg, self.draft_targets, self.profile)
                    draft = admit.get('draft')
                    if not admit['admit']:
                        self.stats['skipped'] += 1
                        continue
                    if (identity(soul) in {identity(item.initial) for item in group}
                            or (draft is not None and id(draft) in reserved_drafts)):
                        # 同套装/号位/主属性分到下一批，避免强化后排序造成身份歧义。
                        self.seen.discard(fp)
                        continue
                    group.append(Candidate(soul, soul, admit['mode_used'], (gx,gy), draft))
                    if draft is not None:reserved_drafts.add(id(draft))
                self._close_detail()
                if wanted is not None and len(found) == len(wanted_map):
                    return group
                if wanted is None and len(group) >= min(self.BATCH_SIZE, self._remaining()):
                    return group
            if group and wanted is None:
                return group
            page_key = tuple(page_fps)
            if page_key in pages_seen:
                break
            pages_seen.add(page_key)
            self._close_detail();self.task._swipe_grid_page()
        if wanted is not None:
            raise BatchUiError('续档未能重新定位本批全部御魂，已停止，避免选中其他御魂')
        return group

    def _remaining(self):
        count = self.stats['previewed'] if self.cfg.dry_run else self.stats['processed']
        return max(0, int(self.cfg.max_enhance_count)-count)

    def _open(self, group, already_selected=False):
        if not already_selected:
            for item in group:
                self.task._click_xy(*item.position, name='se_batch_select_candidate', wait_after=.25)
                self._close_detail()
        self._shot()
        if not self._button((25, 575, 220, 715), '批量强化', 'se_open_batch_enhance'):
            raise BatchUiError('未找到整理页左下角「批量强化」，本批未提交')
        self._shot()
        if not self._in_batch():
            raise BatchUiError('没有进入「御魂批量强化」页面，本批未提交')
        self.opened = True

    def _positions(self, roi):
        positions = []
        for item in self.task._detect_boxes(roi, name='se_batch_card_levels'):
            text = self._text(getattr(item, 'ocr_text', ''))
            if not re.fullmatch(r'\+?\d{1,2}', text) or int(text.lstrip('+')) > 15:
                continue
            points = getattr(item, 'box', None)
            if points is None:
                continue
            left = roi[0]+min(p[0] for p in points)
            top = roi[1]+sum(p[1] for p in points)/len(points)
            point = (int(left+32), int(top+36))
            if not any(abs(x-point[0])<25 and abs(y-point[1])<25 for x,y in positions):
                positions.append(point)
        return sorted(positions, key=lambda point:(point[1],point[0]))

    def _card_positions(self, expected):
        positions = self._positions(self.CARDS)
        if len(positions) != expected:
            raise BatchUiError(f'批量页御魂数量无法核对（期望 {expected}，识别 {len(positions)}）')
        return positions

    def _read_cards(self, group, target=None):
        self._shot()
        positions = self._card_positions(len(group))
        pending = {identity(item.current):item for item in group}
        result = []
        for point in positions:
            self.task._click_xy(*point, name='se_batch_read_card', wait_after=.35)
            self._shot()
            soul, locked = self.task._read_selected_soul()
            if not self._complete(soul):
                self.task.device.long_click(*point, duration=(.6,.8), control_name='se_batch_card_detail')
                sleep(.35);self._shot();soul, locked = self.task._read_selected_soul()
            item = pending.pop(identity(soul), None)
            if item is None or not self._complete(soul):
                raise BatchUiError('批量卡片与本批候选不匹配，已停止')
            if target is None:
                if locked or self.task._soul_fingerprint(soul) != self.task._soul_fingerprint(item.current):
                    raise BatchUiError('提交前发现御魂属性或锁定状态变化，本批未提交')
            elif soul.level != target:
                raise BatchUiError(f'批量强化结果未达到本档 +{target}，停止后续提交')
            result.append((item,soul,point));self._close_detail()
        return result

    def _material(self, label, desired):
        self._shot()
        rect = self._text_box(self.MATERIALS, label)
        if rect is None:
            raise BatchUiError(f'未识别批量强化材料选项「{label}」，本批未提交')
        point = self._checkbox_point(rect)
        if self._checked(point) != desired:
            self.task._click_xy(*point, name='se_batch_material', wait_after=.25)
            self._shot()
            if self._checked(point) != desired:
                raise BatchUiError(f'无法确认材料选项「{label}」，本批未提交')

    def _submit(self, group, target):
        self._shot()
        rect = self._text_box(self.LEVEL_ROW, str(target), exact=True)
        if not self._in_batch():
            raise BatchUiError(f'无法识别批量目标等级 +{target}，本批未提交')
        if rect is not None:
            point = ((rect[0]+rect[2])//2,(rect[1]+rect[3])//2)
        else:
            row = self._text(''.join(self.task._read_roi_lines(self.LEVEL_ROW,name='se_batch_levels')))
            if '3691215' not in row:
                raise BatchUiError('无法读取批量强化五档等级选项，本批未提交')
            point = ((750,798,843,895,952)[self.LEVELS.index(target)],180)
        self.task._click_xy(*point, name='se_batch_target')
        self._shot()
        self._verify_level(target)
        self._material('已强化御魂',False)
        self._material('未强化6星御魂',False)
        self._material('青吉鬼',True)
        self._material('贪吃鬼经验',True)
        self._shot()

        # 先计算整批消耗；计算不会消耗资源。
        if self._button(self.ACTION,'计算','se_batch_calculate'):
            sleep(.6);self._shot()
        cost = parse_gold_text(self.task._read_roi_lines(self.COST, name='se_batch_total_cost'))
        gold = self.task._read_gold()
        if cost is None or cost <= 0 or gold is None:
            raise BatchUiError('未取得明确的整批金币消耗或余额，本批未提交')
        if gold-cost < int(self.cfg.min_gold_reserve):
            raise BatchUiError(f'整批金币不足保留线（余额 {gold:,}，消耗 {cost:,}，保留 {self.cfg.min_gold_reserve:,}）')
        if not self._in_batch() or not self._button(self.ACTION,'强化','se_batch_execute'):
            raise BatchUiError('未识别已计算完成的批量强化按钮，本批未提交')
        self.stats['batch_submissions'] += 1
        logger.info(f'[SoulEnhance] 已提交批量强化：{len(group)} 颗 → +{target}，整批金币 {cost:,}')
        self.task._dismiss_confirm_if_any()
        self.task._wait_enhance_anim()
        self._shot()
        # 仅关闭明确的本次结果提示，不重试强化按钮。
        self._button((410,480,890,680),'确定','se_batch_result_confirm')
        self._shot()

    def _verify_level(self, target):
        """确认高亮目标，避免 OCR 把一整行等级合并时点到相邻档位。"""
        import cv2
        image = self.task.device.image
        scores = []
        for x in (750,798,843,895,952):
            patch = cv2.cvtColor(image[162:201,x-22:x+23],cv2.COLOR_BGR2HSV)
            gold = ((patch[:,:,0] >= 10) & (patch[:,:,0] <= 40)
                    & (patch[:,:,1] >= 70) & (patch[:,:,2] >= 155))
            scores.append(float(gold.mean()))
        ordered = sorted(scores,reverse=True)
        selected = max(range(5),key=lambda i:scores[i])
        if (self.LEVELS[selected] != target or ordered[0] < .18
                or ordered[0]-ordered[1] < .06):
            raise BatchUiError(f'未能确认目标 +{target} 的高亮状态，本批未提交')

    def _leave(self):
        self._close_detail()
        for _ in range(3):
            self._shot()
            if not self._in_batch():
                self.opened = False
                return
            self.task._click_xy(*self.task.POS_ENH_BACK,name='se_batch_back',wait_after=.6)
        raise BatchUiError('无法从批量强化页返回整理列表')

    def _record(self, item, outcome, reason):
        self.seen.add(self.task._soul_fingerprint(item.current))
        self.stats['processed'] += 1
        self.stats[outcome] += 1
        if item.draft is not None:item.draft.matched = True
        self.stats['items'].append({'set':item.current.set_name,'slot':item.current.slot,
            'from_level':item.initial.level,'to_level':item.current.level,'main':item.current.main_attr,
            'substats':dict(item.current.substats),'outcome':outcome,'reason':reason})

    def _enhance_group(self, group):
        selected = False
        while group:
            self._open(group, already_selected=selected)
            self._read_cards(group)  # 核对整批数量、身份、等级和属性后再花金币。
            target = min(int(self.cfg.target_level), min((item.current.level//3+1)*3 for item in group))
            if not self.cfg.enable_step_stop_loss:target = int(self.cfg.target_level)
            self._submit(group,target)
            survivors = []
            for item,current,point in self._read_cards(group,target):
                decision = decide_after_step(item.current,current,item.strategy,item.bad_rolls,self.cfg,
                    rolls_map=item.rolls_map,initial_legs=item.initial.sub_count,smart_profile=self.profile)
                item.current = current;item.bad_rolls = int(decision['bad_rolls'])
                item.rolls_map = dict(decision.get('rolls_map') or item.rolls_map)
                action = decision['action']
                logger.info(f"[SoulEnhance] 批量结果 {current.set_name}{current.slot}号 +{current.level}: {decision['reason']}")
                if action == 'continue' and current.level < int(self.cfg.target_level):
                    survivors.append(item)
                    continue
                if action in ('finish_lock','stop_discard'):
                    # 仍逐颗核对标记对象；升级操作始终由批量页提交。
                    self.task._click_xy(*point,name='se_batch_result_mark',wait_after=.3)
                    self._shot();verified,_ = self.task._read_selected_soul()
                    if self.task._soul_fingerprint(verified) != self.task._soul_fingerprint(current):
                        raise BatchUiError('标记前御魂详情不匹配，已停止')
                    ok = self.task._mark_lock() if action == 'finish_lock' else self.task._mark_discard()
                    if not ok:raise BatchUiError('未找到本颗御魂的标记控件，已停止后续强化')
                    self._close_detail()
                outcome = {'finish_lock':'locked','finish_keep':'kept','stop_discard':'discarded'}.get(action,'stopped')
                self._record(item,outcome,decision['reason'])
            self._leave()
            if not survivors:return
            # 筛选会因等级/上锁/弃置而重排；按新指纹重新找幸存者，禁止复用原格子。
            group = self._scan(wanted=survivors)
            selected = True

    def run(self):
        self.stats.update(execution='game_batch',batch_submissions=0)
        if int(self.cfg.target_level) not in self.LEVELS:
            self.stats['stop_reason'] = '批量强化目标等级仅支持 3 / 6 / 9 / 12 / 15'
            return
        try:
            while self._remaining():
                if (self.draft_targets and str(getattr(self.cfg.mode,'value',self.cfg.mode)) == 'workbench_draft'
                        and all(item.matched for item in self.draft_targets)):
                    self.stats['stop_reason'] = '工作台强化草稿清单已全部处理完毕';break
                group = self._scan()
                if not group:
                    self.stats['stop_reason'] = '没有更多通过筛选的六星御魂';break
                if self.cfg.dry_run:
                    for item in group:
                        if item.draft is not None:item.draft.matched = True
                        self.stats['previewed'] += 1
                        self.stats['items'].append({'set':item.initial.set_name,'slot':item.initial.slot,
                            'level':item.initial.level,'outcome':'dry_run_preview','execution':'game_batch'})
                    continue
                self._enhance_group(group)
            else:self.stats['stop_reason'] = f'已达到单次最大强化数量上限 ({self.cfg.max_enhance_count})'
        except BatchUiError as error:
            self.stats['stop_reason'] = str(error)
            self.stats['batch_stopped'] = True
            logger.warning(f'[SoulEnhance] 批量强化停止：{error}')
        finally:
            if self.opened:
                try:self._leave()
                except BatchUiError as error:logger.warning(f'[SoulEnhance] {error}')
            # 任务退出时清掉待选，避免下次运行继承选中。
            try:self._clear_selection()
            except BatchUiError:pass
