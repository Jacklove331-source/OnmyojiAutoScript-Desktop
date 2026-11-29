# This Python file uses the following encoding: utf-8
"""自动批量强化御魂（SoulEnhance）配置模型。"""
from enum import Enum

from pydantic import BaseModel, Field

from tasks.Component.config_base import ConfigBase
from tasks.Component.config_scheduler import Scheduler


class EnhanceMode(str, Enum):
    WORKBENCH_DRAFT = 'workbench_draft'  # 按工作台「强化草稿」清单批量强化
    STEP_STOP_LOSS = 'step_stop_loss'    # 仓库扫描 + 阶梯赌坯止损
    HYBRID = 'hybrid'                    # 优先工作台强化草稿，缺草稿时自动按阶梯规则扫描


class StrategyPreset(str, Enum):
    WORKBENCH = 'workbench'  # 平安志 28 条细分规则 + 理论上限数学止损（铁血战士胖虎标准，推荐）
    AUTO = 'auto'            # 通用按主副属性自动判别赌速/输出/辅助
    SPEED = 'speed'          # 专赌速度头/散件高速
    DPS = 'dps'              # 暴击/暴伤输出坯子
    SUPPORT = 'support'      # 生命/防御/命中/抵抗辅助坯子


class MaturityTier(str, Enum):
    LOW = 'low'              # 低练度标准（3/4 腿过渡，60 分留存线）
    MEDIUM = 'medium'        # 中练度标准（主流推荐，70 分留存线）
    HIGH = 'high'            # 高练度标准（全 4 腿严苛毕业线，70 分留存线）


class StopLossAction(str, Enum):
    DISCARD = 'discard'  # 标为「弃置」（不直接奉纳，安全可反悔）
    SKIP = 'skip'        # 仅跳过不动


class SoulEnhanceConfig(BaseModel):
    mode: EnhanceMode = Field(
        default=EnhanceMode.WORKBENCH_DRAFT,
        description='soul_enhance_mode_help',
    )
    strategy: StrategyPreset = Field(
        default=StrategyPreset.WORKBENCH,
        description='soul_enhance_strategy_help',
    )
    maturity_tier: MaturityTier = Field(
        default=MaturityTier.MEDIUM,
        description='soul_enhance_maturity_tier_help',
    )
    target_level: int = Field(
        default=15, ge=3, le=15,
        description='soul_enhance_target_level_help',
    )
    enable_step_stop_loss: bool = Field(
        default=True,
        description='soul_enhance_step_stop_loss_help',
    )
    stop_loss_action: StopLossAction = Field(
        default=StopLossAction.DISCARD,
        description='soul_enhance_stop_loss_action_help',
    )
    auto_lock_good: bool = Field(
        default=True,
        description='soul_enhance_auto_lock_help',
    )
    max_enhance_count: int = Field(
        default=20, ge=1, le=200,
        description='soul_enhance_max_count_help',
    )
    min_gold_reserve: int = Field(
        default=5000000, ge=0,
        description='soul_enhance_min_gold_help',
    )
    max_bad_rolls: int = Field(
        default=1, ge=0, le=5,
        description='soul_enhance_max_bad_rolls_help',
    )
    min_valid_substats: int = Field(
        default=2, ge=1, le=4,
        description='soul_enhance_min_valid_substats_help',
    )
    require_4_lines: bool = Field(
        default=False,
        description='soul_enhance_require_4_lines_help',
    )
    speed_min_plus3: float = Field(default=4.5, ge=0.0, le=20.0, description='soul_enhance_speed_3_help')
    speed_min_plus6: float = Field(default=8.0, ge=0.0, le=20.0, description='soul_enhance_speed_6_help')
    speed_min_plus9: float = Field(default=11.0, ge=0.0, le=20.0, description='soul_enhance_speed_9_help')
    speed_min_plus12: float = Field(default=14.0, ge=0.0, le=20.0, description='soul_enhance_speed_12_help')
    sets_filter: str = Field(
        default='',
        description='soul_enhance_sets_filter_help',
    )
    slots_filter: str = Field(
        default='',
        description='soul_enhance_slots_filter_help',
    )
    auto_draft_if_empty: bool = Field(
        default=True,
        description='soul_enhance_auto_draft_help',
    )
    enable_smart_profile: bool = Field(
        default=True,
        description='soul_enhance_smart_profile_help',
    )
    profile_cache_hours: int = Field(
        default=24, ge=1, le=24 * 14,
        description='soul_enhance_profile_cache_help',
    )
    dry_run: bool = Field(
        default=False,
        description='soul_enhance_dry_run_help',
    )


class SoulEnhance(ConfigBase):
    scheduler: Scheduler = Field(default_factory=Scheduler)
    soul_enhance_config: SoulEnhanceConfig = Field(default_factory=SoulEnhanceConfig)
