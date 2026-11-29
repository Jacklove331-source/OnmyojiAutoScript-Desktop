# This file uses the following encoding: utf-8
"""自动阵容混合规划器：本地高练度模板择优 + DeepSeek AI 补全，统一落第 10 组「适配」。"""
from __future__ import annotations

from typing import Any

from module.lineup import roster as roster_mod
from module.lineup import souls as souls_mod
from module.lineup.spec import (
    DEFAULT_PRESET_GROUP,
    LineupSpec,
    MemberSpec,
    dungeon_key_of,
    resolve_task_dungeon,
)
from module.logger import logger

# 高质量实战模板库：每个槽位支持 (首选, 备选...) 与完整建阵参数；名称统一用「OAS<任务>-<特点>」便于 OCR 精准识别
CURATED_TEMPLATES: list[dict[str, Any]] = [
    {
        'name': 'OAS魂十-极速天照修',
        'dungeons': ('御魂/八岐大蛇/拾层',),
        'tasks': ('Orochi', 'SoulZones'),
        'strength': 98,
        'onmyoji': '晴明',
        'description': '天照破势171速满暴 阿修罗心眼168速满暴 晴明星灭 因幡火灵不见岳食灵尾速增伤',
        'slots': [
            {
                'role': '1速主C',
                'candidates': [('天照', 'SSR'), ('阿修罗', 'SSR'), ('玉藻前', 'SSR')],
                'soul4': '破势', 'soul2': '暴击', 'slot2': ['攻击加成', '速度'],
                'min_speed': 171, 'full_crit': True, 'lock_skill': 3, 'weight': 3.5,
            },
            {
                'role': '2速收尾',
                'candidates': [('阿修罗', 'SSR'), ('须佐之男', 'SSR'), ('烬天玉藻前', 'SP'), ('神堕八岐大蛇', 'SP')],
                'soul4': '心眼', 'soul2': '', 'slot2': ['攻击加成', '速度'],
                'min_speed': 168, 'full_crit': True, 'lock_skill': 3, 'weight': 3.0,
            },
            {
                'role': '火灵增伤',
                'candidates': [('因幡辉夜姬', 'SP'), ('辉夜姬', 'SSR'), ('座敷童子', 'R')],
                'soul4': '火灵', 'soul2': '', 'slot2': ['攻击加成'],
                'lock_skill': 2, 'weight': 2.0,
            },
            {
                'role': '被动增伤1',
                'candidates': [('不见岳', 'SSR'), ('纺愿缘结神', 'SP'), ('绘世花鸟卷', 'SP')],
                'soul4': '', 'soul2': '', 'slot2': ['攻击加成'],
                'lock_skill': 1, 'weight': 1.5,
            },
            {
                'role': '被动增伤2',
                'candidates': [('食灵', 'SSR'), ('铁鼠', 'R'), ('鬼王酒吞童子', 'SP'), ('座敷童子', 'R')],
                'soul4': '', 'soul2': '', 'slot2': ['攻击加成'],
                'lock_skill': 1, 'weight': 1.5,
            },
        ],
    },
    {
        'name': 'OAS魂土-极速天照修',
        'dungeons': ('御魂/八岐大蛇/悲鸣',),
        'tasks': ('Orochi', 'OrochiAdventure', 'SoulZones'),
        'strength': 96,
        'onmyoji': '晴明',
        'description': '天照破势158速满暴 阿修罗/须佐心眼156速满暴 因幡火灵不见岳食灵尾速增伤',
        'slots': [
            {
                'role': '1速主C',
                'candidates': [('天照', 'SSR'), ('阿修罗', 'SSR'), ('神堕八岐大蛇', 'SP')],
                'soul4': '破势', 'soul2': '暴击', 'slot2': ['攻击加成', '速度'],
                'min_speed': 158, 'full_crit': True, 'lock_skill': 3, 'weight': 3.5,
            },
            {
                'role': '2速收尾',
                'candidates': [('阿修罗', 'SSR'), ('须佐之男', 'SSR'), ('烬天玉藻前', 'SP')],
                'soul4': '心眼', 'soul2': '', 'slot2': ['攻击加成', '速度'],
                'min_speed': 156, 'full_crit': True, 'lock_skill': 3, 'weight': 3.0,
            },
            {
                'role': '火灵供火',
                'candidates': [('因幡辉夜姬', 'SP'), ('辉夜姬', 'SSR'), ('座敷童子', 'R')],
                'soul4': '火灵', 'soul2': '', 'lock_skill': 2, 'weight': 2.0,
            },
            {
                'role': '增伤1',
                'candidates': [('不见岳', 'SSR'), ('绘世花鸟卷', 'SP'), ('纺愿缘结神', 'SP')],
                'soul4': '', 'soul2': '', 'lock_skill': 1, 'weight': 1.5,
            },
            {
                'role': '增伤2',
                'candidates': [('食灵', 'SSR'), ('饭笥', 'SSR'), ('鬼王酒吞童子', 'SP')],
                'soul4': '', 'soul2': '', 'lock_skill': 1, 'weight': 1.5,
            },
        ],
    },
    {
        'name': 'OAS魂王-天照须佐',
        'dungeons': ('御魂/八岐大蛇/神罚',),
        'tasks': ('Orochi', 'SoulZones'),
        'strength': 95,
        'onmyoji': '晴明',
        'description': '天照隐念/海月145速满暴 须佐狂骨143速满暴 因幡火灵不见岳食灵增伤',
        'slots': [
            {
                'role': '群攻主C',
                'candidates': [('天照', 'SSR'), ('阿修罗', 'SSR'), ('神堕八岐大蛇', 'SP')],
                'soul4': '隐念', 'soul2': '暴击', 'slot2': ['攻击加成', '速度'],
                'min_speed': 145, 'full_crit': True, 'lock_skill': 3, 'weight': 3.5,
            },
            {
                'role': '单体收尾',
                'candidates': [('须佐之男', 'SSR'), ('阿修罗', 'SSR'), ('烬天玉藻前', 'SP')],
                'soul4': '狂骨', 'soul2': '', 'slot2': ['攻击加成', '速度'],
                'min_speed': 143, 'full_crit': True, 'lock_skill': 3, 'weight': 3.5,
            },
            {
                'role': '供火增伤',
                'candidates': [('因幡辉夜姬', 'SP'), ('辉夜姬', 'SSR')],
                'soul4': '火灵', 'soul2': '', 'lock_skill': 2, 'weight': 2.0,
            },
            {
                'role': '增伤1',
                'candidates': [('不见岳', 'SSR'), ('纺愿缘结神', 'SP')],
                'soul4': '', 'soul2': '', 'lock_skill': 1, 'weight': 1.5,
            },
            {
                'role': '增伤2',
                'candidates': [('伊邪那美', 'SSR'), ('食灵', 'SSR'), ('绘世花鸟卷', 'SP')],
                'soul4': '遗念火', 'soul2': '', 'lock_skill': 3, 'weight': 1.5,
            },
        ],
    },
    {
        'name': 'OAS业原火-超星速刷',
        'dungeons': ('御魂/业原火',),
        'tasks': ('Sougenbi',),
        'strength': 92,
        'onmyoji': '晴明',
        'description': '天照破势+阿修罗心眼双核超星速刷业原火，因幡火灵不见岳食灵增伤',
        'slots': [
            {
                'role': '1速主C',
                'candidates': [('天照', 'SSR'), ('阿修罗', 'SSR'), ('玉藻前', 'SSR')],
                'soul4': '破势', 'soul2': '暴击', 'slot2': ['攻击加成', '速度'],
                'super_star': True, 'full_crit': True, 'lock_skill': 3, 'weight': 3.5,
            },
            {
                'role': '2速收尾',
                'candidates': [('阿修罗', 'SSR'), ('须佐之男', 'SSR'), ('烬天玉藻前', 'SP')],
                'soul4': '心眼', 'soul2': '', 'slot2': ['攻击加成', '速度'],
                'super_star': True, 'full_crit': True, 'lock_skill': 3, 'weight': 3.0,
            },
            {
                'role': '供火',
                'candidates': [('因幡辉夜姬', 'SP'), ('辉夜姬', 'SSR'), ('座敷童子', 'R')],
                'soul4': '火灵', 'soul2': '', 'lock_skill': 2, 'weight': 2.0,
            },
            {
                'role': '增伤1',
                'candidates': [('不见岳', 'SSR'), ('绘世花鸟卷', 'SP')],
                'soul4': '', 'soul2': '', 'lock_skill': 1, 'weight': 1.5,
            },
            {
                'role': '增伤2',
                'candidates': [('食灵', 'SSR'), ('铁鼠', 'R')],
                'soul4': '', 'soul2': '', 'lock_skill': 1, 'weight': 1.5,
            },
        ],
    },
    {
        'name': 'OAS结界-散件一波',
        'dungeons': ('结界突破', '道馆突破'),
        'tasks': ('RealmRaid', 'RyouToppa', 'Dokan'),
        'strength': 95,
        'onmyoji': '神乐',
        'description': '空面/镰鼬散件一速拉条 阿修罗/天照破势先手 SP大蛇海月收尾 因幡火灵 不见岳蚌精防反击',
        'slots': [
            {
                'role': '一速拉条',
                'candidates': [('空相面灵气', 'SP'), ('面灵气', 'SSR'), ('镰鼬', 'SR'), ('山兔', 'R')],
                'soul4': '', 'soul2': '', 'slot2': ['速度'],
                'min_speed': 205, 'full_crit': False, 'lock_skill': 3, 'weight': 3.5,
            },
            {
                'role': '1号先手输出',
                'candidates': [('阿修罗', 'SSR'), ('天照', 'SSR'), ('须佐之男', 'SSR')],
                'soul4': '破势', 'soul2': '', 'slot2': ['攻击加成', '速度'],
                'min_speed': 145, 'full_crit': True, 'lock_skill': 3, 'weight': 3.2,
            },
            {
                'role': '2号收尾核',
                'candidates': [('神堕八岐大蛇', 'SP'), ('须佐之男', 'SSR'), ('天照', 'SSR'), ('烬天玉藻前', 'SP')],
                'soul4': '海月火玉', 'soul2': '', 'slot2': ['攻击加成', '速度'],
                'min_speed': 135, 'full_crit': True, 'lock_skill': 3, 'weight': 3.0,
            },
            {
                'role': '火灵增伤',
                'candidates': [('因幡辉夜姬', 'SP'), ('千姬', 'SSR'), ('辉夜姬', 'SSR')],
                'soul4': '火灵', 'soul2': '', 'slot2': ['攻击加成', '速度'],
                'lock_skill': 2, 'weight': 2.0,
            },
            {
                'role': '蚌精护盾增伤',
                'candidates': [('不见岳', 'SSR'), ('鬼王酒吞童子', 'SP'), ('帝释天', 'SSR'), ('纺愿缘结神', 'SP')],
                'soul4': '蚌精', 'soul2': '', 'slot2': ['防御加成', '生命加成'],
                'lock_skill': 1, 'weight': 1.8,
            },
        ],
    },
    {
        'name': 'OAS斗技-先手强攻',
        'dungeons': ('斗技',),
        'tasks': ('Duel',),
        'strength': 93,
        'onmyoji': '晴明',
        'description': '镰鼬/面灵气散件一速先手 千姬招财供火 帝释天控核 须佐针女爆发 不知火/SP荒保底',
        'slots': [
            {
                'role': '一速拉条',
                'candidates': [('镰鼬', 'SR'), ('空相面灵气', 'SP'), ('面灵气', 'SSR')],
                'soul4': '', 'soul2': '', 'slot2': ['速度'],
                'min_speed': 210, 'full_crit': False, 'lock_skill': 3, 'weight': 3.5,
            },
            {
                'role': '供火增伤',
                'candidates': [('千姬', 'SSR'), ('因幡辉夜姬', 'SP'), ('禅心云外镜', 'SP')],
                'soul4': '招财猫', 'soul2': '', 'slot2': ['速度'],
                'min_speed': 180, 'full_crit': False, 'lock_skill': 3, 'weight': 2.8,
            },
            {
                'role': '控制/反打辅助',
                'candidates': [('帝释天', 'SSR'), ('言灵', 'SSR'), ('鬼王酒吞童子', 'SP'), ('禅心云外镜', 'SP')],
                'soul4': '蚌精', 'soul2': '', 'slot2': ['速度'],
                'min_speed': 170, 'full_crit': False, 'lock_skill': 2, 'weight': 2.5,
            },
            {
                'role': '核心输出',
                'candidates': [('须佐之男', 'SSR'), ('神堕八岐大蛇', 'SP'), ('天照', 'SSR')],
                'soul4': '针女', 'soul2': '暴击', 'slot2': ['攻击加成', '速度'],
                'min_speed': 142, 'full_crit': True, 'lock_skill': 3, 'weight': 3.2,
            },
            {
                'role': '阵地保底核',
                'candidates': [('不知火', 'SSR'), ('神启荒', 'SP'), ('季', 'SSR'), ('不见岳', 'SSR')],
                'soul4': '地藏像', 'soul2': '生命加成', 'slot2': ['生命加成', '攻击加成'],
                'lock_skill': 3, 'weight': 2.2,
            },
        ],
    },
    {
        'name': 'OAS地鬼-单核强杀',
        'dungeons': ('地域鬼王',),
        'tasks': ('AreaBoss',),
        'strength': 92,
        'onmyoji': '晴明',
        'description': 'SP大蛇/天照破势清场 须佐海月斩首 因幡火灵 绘世花鸟卷/缘结神续航增伤 不见岳增伤',
        'slots': [
            {
                'role': '群攻破血主C',
                'candidates': [('神堕八岐大蛇', 'SP'), ('天照', 'SSR'), ('阿修罗', 'SSR')],
                'soul4': '破势', 'soul2': '暴击', 'slot2': ['攻击加成', '速度'],
                'super_star': True, 'full_crit': True, 'lock_skill': 3, 'weight': 3.5,
            },
            {
                'role': '单体高伤副C',
                'candidates': [('须佐之男', 'SSR'), ('季', 'SSR'), ('烬天玉藻前', 'SP'), ('阿修罗', 'SSR')],
                'soul4': '海月火玉', 'soul2': '', 'slot2': ['攻击加成', '速度'],
                'super_star': True, 'full_crit': True, 'lock_skill': 3, 'weight': 3.2,
            },
            {
                'role': '供火增伤',
                'candidates': [('因幡辉夜姬', 'SP'), ('千姬', 'SSR'), ('辉夜姬', 'SSR')],
                'soul4': '火灵', 'soul2': '', 'slot2': ['攻击加成', '生命加成'],
                'lock_skill': 2, 'weight': 2.0,
            },
            {
                'role': '治疗增伤辅助',
                'candidates': [('绘世花鸟卷', 'SP'), ('纺愿缘结神', 'SP'), ('缘结神', 'SSR')],
                'soul4': '遗念火', 'soul2': '生命加成', 'slot2': ['速度', '生命加成'],
                'lock_skill': 3, 'weight': 2.0,
            },
            {
                'role': '尾速增伤',
                'candidates': [('不见岳', 'SSR'), ('食灵', 'SSR'), ('鬼王酒吞童子', 'SP')],
                'soul4': '', 'soul2': '防御加成', 'slot2': ['防御加成', '攻击加成'],
                'lock_skill': 1, 'weight': 1.8,
            },
        ],
    },
    {
        'name': 'OAS秘闻-稳过续航',
        'dungeons': ('秘闻副本',),
        'tasks': ('Secret',),
        'strength': 91,
        'onmyoji': '晴明',
        'description': '季/须佐稳定爆发 千姬招财供火 缘结神/花鸟卷治疗增伤 鬼吞/不见岳地藏减伤防反伤翻车',
        'slots': [
            {
                'role': '持续主C',
                'candidates': [('季', 'SSR'), ('须佐之男', 'SSR'), ('铃彦姬', 'SSR'), ('天照', 'SSR')],
                'soul4': '针女', 'soul2': '暴击', 'slot2': ['攻击加成', '速度'],
                'super_star': True, 'full_crit': True, 'lock_skill': 3, 'weight': 3.5,
            },
            {
                'role': '供火增伤',
                'candidates': [('千姬', 'SSR'), ('因幡辉夜姬', 'SP'), ('辉夜姬', 'SSR')],
                'soul4': '招财猫', 'soul2': '生命加成', 'slot2': ['速度'],
                'min_speed': 175, 'lock_skill': 3, 'weight': 2.5,
            },
            {
                'role': '治疗增伤',
                'candidates': [('纺愿缘结神', 'SP'), ('缘结神', 'SSR'), ('绘世花鸟卷', 'SP'), ('日和坊', 'SR')],
                'soul4': '招财猫', 'soul2': '生命加成', 'slot2': ['速度', '生命加成'],
                'min_speed': 165, 'lock_skill': 3, 'weight': 2.8,
            },
            {
                'role': '减伤护盾',
                'candidates': [('鬼王酒吞童子', 'SP'), ('一目连', 'SSR'), ('不见岳', 'SSR'), ('白藏主', 'SSR')],
                'soul4': '地藏像', 'soul2': '生命加成', 'slot2': ['生命加成'],
                'lock_skill': 1, 'weight': 2.4,
            },
            {
                'role': '补刀副C',
                'candidates': [('神堕八岐大蛇', 'SP'), ('阿修罗', 'SSR'), ('天照', 'SSR'), ('食灵', 'SSR')],
                'soul4': '心眼', 'soul2': '', 'slot2': ['攻击加成'],
                'full_crit': True, 'lock_skill': 3, 'weight': 2.5,
            },
        ],
    },
    {
        'name': 'OAS石距-金币速刷',
        'dungeons': ('探索/石距', '探索/金币妖怪', '探索/经验妖怪'),
        'tasks': ('Tako', 'GoldYoukai', 'ExperienceYoukai'),
        'strength': 92,
        'onmyoji': '晴明',
        'description': '天照破势+须佐狂骨双核超星秒杀 带铁鼠吃金币加成 因幡火灵 食灵尾速增伤',
        'slots': [
            {
                'role': '1速主C',
                'candidates': [('天照', 'SSR'), ('阿修罗', 'SSR'), ('玉藻前', 'SSR')],
                'soul4': '破势', 'soul2': '暴击', 'slot2': ['攻击加成', '速度'],
                'super_star': True, 'full_crit': True, 'lock_skill': 3, 'weight': 3.5,
            },
            {
                'role': '2速收尾',
                'candidates': [('须佐之男', 'SSR'), ('阿修罗', 'SSR'), ('烬天玉藻前', 'SP')],
                'soul4': '狂骨', 'soul2': '', 'slot2': ['攻击加成', '速度'],
                'super_star': True, 'full_crit': True, 'lock_skill': 3, 'weight': 3.0,
            },
            {
                'role': '火灵供火',
                'candidates': [('因幡辉夜姬', 'SP'), ('辉夜姬', 'SSR'), ('座敷童子', 'R')],
                'soul4': '火灵', 'soul2': '', 'lock_skill': 2, 'weight': 2.0,
            },
            {
                'role': '金币增伤',
                'candidates': [('铁鼠', 'R'), ('不见岳', 'SSR'), ('绘世花鸟卷', 'SP')],
                'soul4': '遗念火', 'soul2': '', 'lock_skill': 3, 'weight': 2.2,
            },
            {
                'role': '尾速增伤',
                'candidates': [('食灵', 'SSR'), ('不见岳', 'SSR'), ('鬼王酒吞童子', 'SP')],
                'soul4': '', 'soul2': '', 'lock_skill': 1, 'weight': 1.5,
            },
        ],
    },
    {
        'name': 'OAS日轮-双核速刷',
        'dungeons': ('御魂/日轮之陨', '御魂/永生之海', '探查/契灵'),
        'tasks': ('FallenSun', 'EternitySea', 'BondlingFairyland'),
        'strength': 92,
        'onmyoji': '晴明',
        'description': '天照隐念143速满暴 须佐狂骨140速满暴 因幡火灵 绘世花鸟卷/不见岳增伤 食灵尾速',
        'slots': [
            {
                'role': '群攻主C',
                'candidates': [('天照', 'SSR'), ('阿修罗', 'SSR'), ('神堕八岐大蛇', 'SP')],
                'soul4': '隐念', 'soul2': '暴击', 'slot2': ['攻击加成', '速度'],
                'min_speed': 143, 'full_crit': True, 'lock_skill': 3, 'weight': 3.5,
            },
            {
                'role': '单体收尾',
                'candidates': [('须佐之男', 'SSR'), ('烬天玉藻前', 'SP'), ('阿修罗', 'SSR')],
                'soul4': '狂骨', 'soul2': '', 'slot2': ['攻击加成', '速度'],
                'min_speed': 140, 'full_crit': True, 'lock_skill': 3, 'weight': 3.2,
            },
            {
                'role': '供火增伤',
                'candidates': [('因幡辉夜姬', 'SP'), ('千姬', 'SSR'), ('辉夜姬', 'SSR')],
                'soul4': '火灵', 'soul2': '', 'lock_skill': 2, 'weight': 2.0,
            },
            {
                'role': '增伤1',
                'candidates': [('绘世花鸟卷', 'SP'), ('不见岳', 'SSR'), ('伊邪那美', 'SSR')],
                'soul4': '遗念火', 'soul2': '', 'lock_skill': 3, 'weight': 1.8,
            },
            {
                'role': '增伤2',
                'candidates': [('食灵', 'SSR'), ('不见岳', 'SSR'), ('纺愿缘结神', 'SP')],
                'soul4': '', 'soul2': '', 'lock_skill': 1, 'weight': 1.5,
            },
        ],
    },
    {
        'name': 'OAS逢魔-鬼灵歌姬',
        'dungeons': ('逢魔之时/鬼灵歌姬', '逢魔之时/极鬼灵歌姬'),
        'tasks': ('DemonEncounter', 'DemonicEncounter'),
        'strength': 94,
        'onmyoji': '晴明',
        'description': '周一歌姬多段群攻+单体爆发：天照针女 须佐狂骨 千姬涂佛 缘结神招财 食灵/绘卷遗念火',
        'slots': [
            {
                'role': '群体多段主C',
                'candidates': [('天照', 'SSR'), ('铃鹿御前', 'SSR'), ('阿修罗', 'SSR'), ('季', 'SSR')],
                'soul4': '针女', 'soul2': '暴击', 'slot2': ['攻击加成', '速度'],
                'super_star': True, 'full_crit': True, 'lock_skill': 3, 'weight': 3.5,
            },
            {
                'role': '单体爆发副C',
                'candidates': [('须佐之男', 'SSR'), ('紧那罗', 'SSR'), ('神堕八岐大蛇', 'SP')],
                'soul4': '狂骨', 'soul2': '', 'slot2': ['攻击加成'],
                'full_crit': True, 'lock_skill': 3, 'weight': 3.2,
            },
            {
                'role': '长线供火增伤',
                'candidates': [('千姬', 'SSR'), ('因幡辉夜姬', 'SP'), ('辉夜姬', 'SSR')],
                'soul4': '涂佛', 'soul2': '生命加成', 'slot2': ['速度', '攻击加成'],
                'min_speed': 160, 'lock_skill': 3, 'weight': 2.5,
            },
            {
                'role': '治疗拉条增伤',
                'candidates': [('纺愿缘结神', 'SP'), ('缘结神', 'SSR'), ('绘世花鸟卷', 'SP')],
                'soul4': '招财猫', 'soul2': '生命加成', 'slot2': ['速度', '生命加成'],
                'min_speed': 155, 'lock_skill': 3, 'weight': 2.5,
            },
            {
                'role': '协战/易伤辅助',
                'candidates': [('食灵', 'SSR'), ('蝎女', 'SR'), ('帝释天', 'SSR'), ('不见岳', 'SSR')],
                'soul4': '遗念火', 'soul2': '攻击加成', 'slot2': ['攻击加成'],
                'lock_skill': 3, 'weight': 2.2,
            },
        ],
    },
    {
        'name': 'OAS逢魔-蜃气楼',
        'dungeons': ('逢魔之时/蜃气楼', '逢魔之时/极蜃气楼'),
        'tasks': ('DemonEncounter', 'DemonicEncounter'),
        'strength': 94,
        'onmyoji': '晴明',
        'description': '周二蜃气楼/极蜃气楼：须佐狂骨主核 天照海月清分身 千姬涂佛 帝释天招财 缘结神续航增伤',
        'slots': [
            {
                'role': '单体主C',
                'candidates': [('须佐之男', 'SSR'), ('紧那罗', 'SSR'), ('季', 'SSR')],
                'soul4': '狂骨', 'soul2': '暴击', 'slot2': ['攻击加成', '速度'],
                'super_star': True, 'full_crit': True, 'lock_skill': 3, 'weight': 3.5,
            },
            {
                'role': '破盾群清副C',
                'candidates': [('天照', 'SSR'), ('神堕八岐大蛇', 'SP'), ('伊邪那美', 'SSR')],
                'soul4': '海月火玉', 'soul2': '', 'slot2': ['攻击加成'],
                'full_crit': True, 'lock_skill': 3, 'weight': 3.2,
            },
            {
                'role': '供火增伤',
                'candidates': [('千姬', 'SSR'), ('因幡辉夜姬', 'SP')],
                'soul4': '涂佛', 'soul2': '攻击加成', 'slot2': ['速度', '攻击加成'],
                'min_speed': 165, 'lock_skill': 3, 'weight': 2.5,
            },
            {
                'role': '金莲增伤',
                'candidates': [('帝释天', 'SSR'), ('绘世花鸟卷', 'SP'), ('寻香行', 'SSR')],
                'soul4': '招财猫', 'soul2': '攻击加成', 'slot2': ['攻击加成'],
                'lock_skill': 2, 'weight': 2.4,
            },
            {
                'role': '治疗增伤',
                'candidates': [('纺愿缘结神', 'SP'), ('缘结神', 'SSR'), ('不见岳', 'SSR')],
                'soul4': '遗念火', 'soul2': '生命加成', 'slot2': ['速度', '生命加成'],
                'min_speed': 150, 'lock_skill': 3, 'weight': 2.4,
            },
        ],
    },
    {
        'name': 'OAS逢魔-土蜘蛛',
        'dungeons': ('逢魔之时/土蜘蛛', '逢魔之时/极土蜘蛛'),
        'tasks': ('DemonEncounter', 'DemonicEncounter'),
        'strength': 94,
        'onmyoji': '晴明',
        'description': '周三土蜘蛛/极土蜘蛛：天照隐念多部位群伤 须佐狂骨 千姬涂佛 绘世花鸟卷传导 缘结神增伤',
        'slots': [
            {
                'role': '多部位群攻主C',
                'candidates': [('天照', 'SSR'), ('季', 'SSR'), ('神堕八岐大蛇', 'SP')],
                'soul4': '隐念', 'soul2': '暴击', 'slot2': ['攻击加成', '速度'],
                'super_star': True, 'full_crit': True, 'lock_skill': 3, 'weight': 3.5,
            },
            {
                'role': '爆发副C',
                'candidates': [('须佐之男', 'SSR'), ('阿修罗', 'SSR'), ('烬天玉藻前', 'SP')],
                'soul4': '狂骨', 'soul2': '', 'slot2': ['攻击加成'],
                'full_crit': True, 'lock_skill': 3, 'weight': 3.2,
            },
            {
                'role': '供火增伤',
                'candidates': [('千姬', 'SSR'), ('因幡辉夜姬', 'SP')],
                'soul4': '涂佛', 'soul2': '生命加成', 'slot2': ['速度', '攻击加成'],
                'min_speed': 160, 'lock_skill': 3, 'weight': 2.5,
            },
            {
                'role': '传导增伤',
                'candidates': [('绘世花鸟卷', 'SP'), ('伊邪那美', 'SSR'), ('帝释天', 'SSR')],
                'soul4': '遗念火', 'soul2': '攻击加成', 'slot2': ['速度', '攻击加成'],
                'min_speed': 155, 'lock_skill': 3, 'weight': 2.6,
            },
            {
                'role': '治疗/护盾增伤',
                'candidates': [('纺愿缘结神', 'SP'), ('不见岳', 'SSR'), ('缘结神', 'SSR')],
                'soul4': '招财猫', 'soul2': '生命加成', 'slot2': ['生命加成', '防御加成'],
                'lock_skill': 3, 'weight': 2.4,
            },
        ],
    },
    {
        'name': 'OAS逢魔-荒骷髅',
        'dungeons': ('逢魔之时/荒骷髅', '逢魔之时/极荒骷髅'),
        'tasks': ('DemonEncounter', 'DemonicEncounter'),
        'strength': 94,
        'onmyoji': '晴明',
        'description': '周四荒骷髅/极荒骷髅：须佐狂骨点杀 季/天照针女破防 千姬涂佛 帝释天招财 缘结神解控续航',
        'slots': [
            {
                'role': '核心输出',
                'candidates': [('须佐之男', 'SSR'), ('紧那罗', 'SSR'), ('天照', 'SSR')],
                'soul4': '狂骨', 'soul2': '暴击', 'slot2': ['攻击加成', '速度'],
                'super_star': True, 'full_crit': True, 'lock_skill': 3, 'weight': 3.5,
            },
            {
                'role': '多段副C',
                'candidates': [('季', 'SSR'), ('天照', 'SSR'), ('神堕八岐大蛇', 'SP')],
                'soul4': '针女', 'soul2': '', 'slot2': ['攻击加成'],
                'full_crit': True, 'lock_skill': 3, 'weight': 3.2,
            },
            {
                'role': '供火增伤',
                'candidates': [('千姬', 'SSR'), ('因幡辉夜姬', 'SP')],
                'soul4': '涂佛', 'soul2': '生命加成', 'slot2': ['速度'],
                'min_speed': 165, 'lock_skill': 3, 'weight': 2.5,
            },
            {
                'role': '增伤辅助',
                'candidates': [('帝释天', 'SSR'), ('蝎女', 'SR'), ('伊邪那美', 'SSR')],
                'soul4': '招财猫', 'soul2': '攻击加成', 'slot2': ['攻击加成'],
                'lock_skill': 2, 'weight': 2.4,
            },
            {
                'role': '治疗续航',
                'candidates': [('纺愿缘结神', 'SP'), ('绘世花鸟卷', 'SP'), ('缘结神', 'SSR')],
                'soul4': '遗念火', 'soul2': '生命加成', 'slot2': ['速度', '生命加成'],
                'min_speed': 155, 'lock_skill': 3, 'weight': 2.5,
            },
        ],
    },
    {
        'name': 'OAS逢魔-地震鲶',
        'dungeons': ('逢魔之时/地震鲶', '逢魔之时/极地震鲶'),
        'tasks': ('DemonEncounter', 'DemonicEncounter'),
        'strength': 93,
        'onmyoji': '晴明',
        'description': '周五地震鲶/极地震鲶：须佐狂骨本体强杀 天照破势清海坊主/猴 因幡火灵 绘卷/帝释天 不见岳增伤',
        'slots': [
            {
                'role': '单体主C',
                'candidates': [('须佐之男', 'SSR'), ('紧那罗', 'SSR'), ('烬天玉藻前', 'SP')],
                'soul4': '狂骨', 'soul2': '暴击', 'slot2': ['攻击加成', '速度'],
                'super_star': True, 'full_crit': True, 'lock_skill': 3, 'weight': 3.5,
            },
            {
                'role': '清场副C',
                'candidates': [('天照', 'SSR'), ('神堕八岐大蛇', 'SP'), ('阿修罗', 'SSR')],
                'soul4': '破势', 'soul2': '', 'slot2': ['攻击加成'],
                'full_crit': True, 'lock_skill': 3, 'weight': 3.2,
            },
            {
                'role': '供火增伤',
                'candidates': [('因幡辉夜姬', 'SP'), ('千姬', 'SSR')],
                'soul4': '火灵', 'soul2': '', 'slot2': ['攻击加成'],
                'lock_skill': 2, 'weight': 2.4,
            },
            {
                'role': '传导/金莲辅助',
                'candidates': [('绘世花鸟卷', 'SP'), ('帝释天', 'SSR'), ('纺愿缘结神', 'SP')],
                'soul4': '招财猫', 'soul2': '攻击加成', 'slot2': ['速度', '攻击加成'],
                'min_speed': 155, 'lock_skill': 3, 'weight': 2.4,
            },
            {
                'role': '尾速增伤',
                'candidates': [('不见岳', 'SSR'), ('食灵', 'SSR')],
                'soul4': '遗念火', 'soul2': '防御加成', 'slot2': ['防御加成', '攻击加成'],
                'lock_skill': 1, 'weight': 2.2,
            },
        ],
    },
    {
        'name': 'OAS逢魔-胧车',
        'dungeons': ('逢魔之时/胧车', '逢魔之时/极胧车'),
        'tasks': ('DemonEncounter', 'DemonicEncounter'),
        'strength': 93,
        'onmyoji': '晴明',
        'description': '周六胧车：天照隐念速清小呱 须佐狂骨斩本体 因幡火灵 绘卷/食灵遗念火 不见岳增伤',
        'slots': [
            {
                'role': '群清主C',
                'candidates': [('天照', 'SSR'), ('阿修罗', 'SSR'), ('神堕八岐大蛇', 'SP')],
                'soul4': '隐念', 'soul2': '暴击', 'slot2': ['攻击加成', '速度'],
                'super_star': True, 'full_crit': True, 'lock_skill': 3, 'weight': 3.5,
            },
            {
                'role': '单体收尾',
                'candidates': [('须佐之男', 'SSR'), ('阿修罗', 'SSR'), ('烬天玉藻前', 'SP')],
                'soul4': '狂骨', 'soul2': '', 'slot2': ['攻击加成'],
                'full_crit': True, 'lock_skill': 3, 'weight': 3.2,
            },
            {
                'role': '供火增伤',
                'candidates': [('因幡辉夜姬', 'SP'), ('千姬', 'SSR')],
                'soul4': '火灵', 'soul2': '', 'lock_skill': 2, 'weight': 2.2,
            },
            {
                'role': '增伤辅助',
                'candidates': [('绘世花鸟卷', 'SP'), ('食灵', 'SSR'), ('纺愿缘结神', 'SP')],
                'soul4': '遗念火', 'soul2': '', 'lock_skill': 3, 'weight': 2.2,
            },
            {
                'role': '尾速增伤',
                'candidates': [('不见岳', 'SSR'), ('食灵', 'SSR')],
                'soul4': '', 'soul2': '防御加成', 'slot2': ['防御加成', '攻击加成'],
                'lock_skill': 1, 'weight': 2.0,
            },
        ],
    },
    {
        'name': 'OAS逢魔-夜荒魂',
        'dungeons': ('逢魔之时/夜荒魂', '逢魔之时/极夜荒魂'),
        'tasks': ('DemonEncounter', 'DemonicEncounter'),
        'strength': 93,
        'onmyoji': '晴明',
        'description': '周日夜荒魂：季/天照隐念群攻 须佐狂骨收尾 千姬涂佛 缘结神招财续航 帝释天增伤',
        'slots': [
            {
                'role': '群攻主C',
                'candidates': [('季', 'SSR'), ('天照', 'SSR'), ('神堕八岐大蛇', 'SP')],
                'soul4': '隐念', 'soul2': '暴击', 'slot2': ['攻击加成', '速度'],
                'super_star': True, 'full_crit': True, 'lock_skill': 3, 'weight': 3.5,
            },
            {
                'role': '爆发副C',
                'candidates': [('须佐之男', 'SSR'), ('天照', 'SSR'), ('阿修罗', 'SSR')],
                'soul4': '狂骨', 'soul2': '', 'slot2': ['攻击加成'],
                'full_crit': True, 'lock_skill': 3, 'weight': 3.2,
            },
            {
                'role': '供火增伤',
                'candidates': [('千姬', 'SSR'), ('因幡辉夜姬', 'SP')],
                'soul4': '涂佛', 'soul2': '生命加成', 'slot2': ['速度', '攻击加成'],
                'min_speed': 160, 'lock_skill': 3, 'weight': 2.5,
            },
            {
                'role': '治疗增伤',
                'candidates': [('纺愿缘结神', 'SP'), ('绘世花鸟卷', 'SP'), ('缘结神', 'SSR')],
                'soul4': '招财猫', 'soul2': '生命加成', 'slot2': ['速度', '生命加成'],
                'min_speed': 155, 'lock_skill': 3, 'weight': 2.5,
            },
            {
                'role': '增伤辅助',
                'candidates': [('帝释天', 'SSR'), ('不见岳', 'SSR'), ('伊邪那美', 'SSR')],
                'soul4': '遗念火', 'soul2': '攻击加成', 'slot2': ['攻击加成'],
                'lock_skill': 2, 'weight': 2.2,
            },
        ],
    },
    {
        'name': 'OAS觉醒-超星速刷',
        'dungeons': ('觉醒材料', '御灵', '探索'),
        'tasks': ('EvoZone', 'GoryouRealm', 'Exploration'),
        'strength': 89,
        'onmyoji': '晴明',
        'description': '天照破势+阿修罗心眼超星秒清 觉醒/探索/御灵通用高频速刷',
        'slots': [
            {
                'role': '主C',
                'candidates': [('天照', 'SSR'), ('阿修罗', 'SSR'), ('须佐之男', 'SSR'), ('玉藻前', 'SSR')],
                'soul4': '破势', 'soul2': '暴击', 'slot2': ['攻击加成', '速度'],
                'super_star': True, 'full_crit': True, 'lock_skill': 3, 'weight': 3.5,
            },
            {
                'role': '副C',
                'candidates': [('阿修罗', 'SSR'), ('须佐之男', 'SSR'), ('烬天玉藻前', 'SP'), ('神堕八岐大蛇', 'SP')],
                'soul4': '心眼', 'soul2': '', 'slot2': ['攻击加成', '速度'],
                'super_star': True, 'full_crit': True, 'lock_skill': 3, 'weight': 3.0,
            },
            {
                'role': '供火',
                'candidates': [('因幡辉夜姬', 'SP'), ('辉夜姬', 'SSR'), ('座敷童子', 'R')],
                'soul4': '火灵', 'soul2': '', 'lock_skill': 2, 'weight': 2.0,
            },
            {
                'role': '增伤1',
                'candidates': [('不见岳', 'SSR'), ('纺愿缘结神', 'SP'), ('绘世花鸟卷', 'SP')],
                'soul4': '', 'soul2': '', 'lock_skill': 1, 'weight': 1.5,
            },
            {
                'role': '增伤2',
                'candidates': [('食灵', 'SSR'), ('铁鼠', 'R'), ('鬼王酒吞童子', 'SP')],
                'soul4': '', 'soul2': '', 'lock_skill': 1, 'weight': 1.5,
            },
        ],
    },
]


def _soul_set_counts(inventory: list) -> dict[str, int]:
    counts: dict[str, int] = {}
    for s in inventory or []:
        name = getattr(s, 'set_name', '')
        if name:
            counts[name] = counts.get(name, 0) + 1
    return counts


def _evaluate_template(tpl: dict[str, Any], dungeon_key: str, task_name: str,
                       roster: dict[str, roster_mod.Shikigami],
                       soul_counts: dict[str, int],
                       preset_group: int, preset_team: int) -> dict[str, Any]:
    aliases = roster_mod.alias_map()
    used_names: set[str] = set()
    members: list[MemberSpec] = []
    missing: list[dict[str, Any]] = []
    total_w = 0.0
    earned_w = 0.0

    for slot in tpl['slots']:
        w = float(slot.get('weight', 1.0))
        total_w += w
        picked = None
        picked_rarity = ''
        for cand_name, cand_rarity in slot['candidates']:
            if cand_name in used_names:
                continue
            shiki = roster_mod.find_shikigami(roster, cand_name, aliases)
            if shiki is not None:
                picked = shiki
                picked_rarity = cand_rarity or shiki.rarity
                break
        if picked is None:
            missing.append({
                'role': slot.get('role', ''),
                'candidates': [c[0] for c in slot['candidates']],
            })
            continue

        used_names.add(picked.name)
        lv_factor = 1.0 if picked.level >= 40 else max(0.5, picked.level / 40.0)
        star_factor = 1.0 if picked.star >= 6 else max(0.6, picked.star / 6.0)
        skill_factor = 1.0 if (not picked.skills or picked.skill_total >= 12) else max(0.7, picked.skill_total / 15.0)
        soul4 = slot.get('soul4', '')
        soul_factor = 1.0
        if soul4 and soul_counts and soul_counts.get(soul4, 0) < 4:
            soul_factor = 0.85

        earned_w += w * lv_factor * star_factor * skill_factor * soul_factor
        members.append(MemberSpec(
            name=picked.name,
            rarity=(picked_rarity or picked.rarity or '').upper(),
            soul4=soul4,
            soul2=slot.get('soul2', ''),
            effect_metric=slot.get('effect_metric', '伤害输出'),
            slot2=list(slot.get('slot2') or ['攻击加成']),
            slot4=list(slot.get('slot4') or ['攻击加成']),
            slot6=list(slot.get('slot6') or ['暴击', '暴击伤害']),
            min_speed=slot.get('min_speed'),
            max_speed=slot.get('max_speed'),
            super_star=bool(slot.get('super_star', False)),
            full_crit=bool(slot.get('full_crit', False)),
            lock_skill=slot.get('lock_skill', 'auto'),
            role=slot.get('role', ''),
        ))

    fit = earned_w / total_w if total_w > 0 else 0.0
    exact_dungeon = 1 if dungeon_key and dungeon_key in tpl.get('dungeons', ()) else 0
    task_match = 1 if task_name in tpl.get('tasks', ()) else 0
    score = round(0.65 * fit * 100.0 + 0.35 * float(tpl.get('strength', 80)), 1)

    short_dg = dungeon_key.split('/')[-1] if dungeon_key else task_name
    spec_name = tpl['name'] if (exact_dungeon or task_match) else f'OAS{short_dg}-自动适配'
    spec = LineupSpec(
        name=spec_name,
        dungeon=dungeon_key or (tpl['dungeons'][0] if tpl.get('dungeons') else ''),
        task_name=task_name,
        onmyoji=tpl.get('onmyoji', '晴明'),
        members=members,
        description=tpl.get('description', ''),
        preset_group=int(preset_group),
        preset_team=int(preset_team),
        source='local-template',
        score=score,
    )
    return {
        'spec': spec,
        'score': score,
        'fit': round(fit, 3),
        'exact_dungeon': exact_dungeon,
        'task_match': task_match,
        'missing': missing,
    }


def plan_lineup(task_name: str, dungeon: str = '',
                roster: dict[str, roster_mod.Shikigami] | None = None,
                inventory: list | None = None,
                mode: str = 'hybrid',
                preset_group: int = DEFAULT_PRESET_GROUP,
                preset_team: int = 1,
                config_model=None,
                ai_config: dict | None = None,
                roster_file: str | None = None,
                enable_web_search: bool = True,
                web_cache_hours: float = 24.0,
                web_url: str = '',
                web_guides: dict | None = None) -> dict[str, Any]:
    """按账号真实式神+技能+御魂，并联合 B站/NGA/网易大神/网页最新攻略规划最优 LineupSpec，统一落指定预设组（默认第 10 组）。"""
    dungeon_tuple = resolve_task_dungeon(task_name, config_model=config_model, override=dungeon)
    dungeon_key = dungeon_key_of(dungeon_tuple)

    if roster is None:
        roster = roster_mod.load_account_roster(roster_file)
    if inventory is None:
        inventory = souls_mod.load_inventory()
    soul_counts = _soul_set_counts(inventory)

    # 先对所有本地模板打分
    ranked = [
        _evaluate_template(tpl, dungeon_key, task_name, roster, soul_counts, preset_group, preset_team)
        for tpl in CURATED_TEMPLATES
    ]
    ranked.sort(key=lambda r: (r['exact_dungeon'], r['task_match'], r['score']), reverse=True)
    best_local = ranked[0] if ranked else None

    # 若要求 AI 模式，或 hybrid 模式下本地未精确命中（既没命中副本也没命中任务）/得分偏低，尝试「联网社区攻略 + DeepSeek」联合规划
    local_matched = bool(best_local and (best_local['exact_dungeon'] or best_local['task_match']))
    want_ai = (
        mode == 'ai'
        or (mode == 'hybrid' and (best_local is None or best_local['score'] < 75 or not local_matched))
    )
    if want_ai and mode != 'local':
        guides_data = web_guides
        if guides_data is None and enable_web_search:
            try:
                from module.lineup import deepseek as _ds_mod
                from module.lineup import web_guide as _wg_mod
                eff_ai_cfg = ai_config or _ds_mod.load_config()
                guides_data = _wg_mod.fetch_community_guides(
                    task_name=task_name,
                    dungeon=dungeon_key,
                    ttl_hours=float(web_cache_hours or 24.0),
                    web_url=str(web_url or ''),
                    ai_config=eff_ai_cfg,
                )
                hit_cnt = len(guides_data.get('items') or [])
                src_str = '/'.join(guides_data.get('sources') or []) or '无'
                cache_tag = '缓存命中' if guides_data.get('from_cache') else '实时检索'
                logger.info(
                    f'[AutoLineup] 社区攻略({cache_tag}): 主题={guides_data.get("topic")} '
                    f'命中 {hit_cnt} 条 [{src_str}]'
                )
            except Exception as wg_exc:  # noqa: BLE001
                logger.warning(f'[AutoLineup] 社区攻略联网检索失败，继续纯 DeepSeek 规划: {wg_exc}')
                guides_data = None

        local_hint = None
        if best_local and best_local.get('spec') is not None:
            l_spec = best_local['spec']
            local_hint = {
                'name': l_spec.name,
                'score': best_local['score'],
                'members': [m.name for m in l_spec.members],
                'description': l_spec.description,
            }

        try:
            from module.lineup import deepseek
            spec = deepseek.ask_lineup_spec(
                task_name=task_name,
                dungeon=dungeon_key,
                roster=roster,
                inventory=inventory,
                preset_group=preset_group,
                preset_team=preset_team,
                config=ai_config,
                web_guides=guides_data,
                local_reference=local_hint,
            )
            spec.preset_group = int(preset_group)
            spec.preset_team = int(preset_team)
            g_cnt = len((guides_data or {}).get('items') or [])
            g_srcs = '/'.join((guides_data or {}).get('sources') or [])
            if g_cnt > 0:
                src_label = 'deepseek-ai+web'
                reason = f'DeepSeek AI+联网攻略({g_srcs}, {g_cnt}条)定制阵容: {spec.name}'
            else:
                src_label = 'deepseek-ai'
                reason = f'DeepSeek AI 定制阵容: {spec.name}'
            return {
                'ok': True,
                'spec': spec,
                'dungeon_tuple': dungeon_tuple,
                'dungeon_key': dungeon_key,
                'source': src_label,
                'reason': reason,
                'missing': [],
                'web_guides': {
                    'count': g_cnt,
                    'sources': list((guides_data or {}).get('sources') or []),
                    'from_cache': bool((guides_data or {}).get('from_cache', False)),
                    'topic': str((guides_data or {}).get('topic') or ''),
                },
            }
        except Exception as exc:  # noqa: BLE001
            logger.warning(f'[AutoLineup] DeepSeek 规划失败，回退本地最优模板: {exc}')

    if best_local is None or not best_local['spec'].members:
        return {
            'ok': False,
            'spec': None,
            'dungeon_tuple': dungeon_tuple,
            'dungeon_key': dungeon_key,
            'source': 'none',
            'reason': '账号式神池为空或无匹配阵容模板',
            'missing': [],
        }

    spec = best_local['spec']
    spec.preset_group = int(preset_group)
    spec.preset_team = int(preset_team)
    return {
        'ok': True,
        'spec': spec,
        'dungeon_tuple': dungeon_tuple,
        'dungeon_key': dungeon_key,
        'source': 'local-template',
        'reason': (f"本地模板择优: {spec.name} (score={best_local['score']}, "
                   f"fit={best_local['fit']}, exact={bool(best_local['exact_dungeon'])})"),
        'missing': best_local['missing'],
    }
