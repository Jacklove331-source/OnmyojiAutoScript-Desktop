# This Python file uses the following encoding: utf-8
"""自动阵容联网社区攻略检索引擎（B站视频 / B站专栏 / NGA / 网易大神 / 全网攻略）。

设计原则：
1. 仅访问公开、标准 HTTP 接口（可选官方搜索 API：Tavily / Bocha / Serper，
   零配置默认走 B站公开搜索接口 + Bing 公开 RSS），绝不触碰验证码或登录墙；
2. 强相关性过滤 + 去重 + 时效标注，自动剔除与阴阳师攻略无关的百科/噪音结果；
3. 本地 24h 持久化缓存（``config/meta_cache.json``），同副本不重复联网，断网优雅降级。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import html
import http.cookiejar
import json
import os
import re
import time
from typing import Any
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from module.lineup import meta_version
from module.logger import logger

DEFAULT_USER_AGENT = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
    'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36'
)

# OAS 任务名 -> 社区常用玩法检索关键词
TASK_QUERY_KEYWORDS: dict[str, tuple[str, ...]] = {
    'Orochi': ('魂王 神罚', '魂土 悲鸣'),
    'OrochiAdventure': ('魂王 神罚',),
    'SoulZones': ('魂王 神罚', '魂土'),
    'Sougenbi': ('业原火 痴之阵',),
    'FallenSun': ('日轮之陨',),
    'EternitySea': ('永生之海',),
    'TrueOrochi': ('真蛇 真八岐大蛇',),
    'EvoZone': ('觉醒十层',),
    'RealmRaid': ('结界突破',),
    'RyouToppa': ('寮突破 结界突破',),
    'Dokan': ('道馆突破 道馆',),
    'Duel': ('斗技',),
    'DemonEncounter': ('逢魔之时 逢魔',),
    'DemonicEncounter': ('逢魔之时 逢魔',),
    'AreaBoss': ('地域鬼王 地鬼',),
    'Secret': ('秘闻副本 秘闻',),
    'BondlingFairyland': ('契灵',),
    'Hunt': ('麒麟 狩猎战',),
    'Tako': ('石距',),
    'GoldYoukai': ('金币妖怪',),
    'ExperienceYoukai': ('经验妖怪',),
    'Nian': ('年兽',),
    'AbyssShadows': ('阴界之门',),
    'GuildBanquet': ('狭间暗域',),
    'WeeklyTrifles': ('秘闻 结界突破',),
}

# 用于强相关性校验的阴阳师领域词（至少命中其一才保留，彻底杜绝“哲学阴阳”类噪音）
_DOMAIN_HINTS = (
    '阴阳师', 'yys', '御魂', '式神', '配速', '阵容', '破势', '狂骨', '心眼', '海月',
    '招财', '火灵', '蚌精', '隐念', '针女', '歌姬', '荒骷髅', '土蜘蛛', '因幡',
    '不见岳', '天照', '须佐', '阿修罗', '季', '祸津神', '伊邪那美', '龙珏', '神启荒',
    '千姬', '食灵', '绘世花鸟卷', '源赖光', '晴明', '神乐', '博雅', '魂王', '魂土',
    '神罚', '结界突破', '道馆', '逢魔', '地鬼', '地域鬼王', '斗技', '契灵', '秘闻',
    '业原火', '日轮之陨', '永生之海', '真蛇', '麒麟', '狭间', '阴界之门',
)

# 明确无关的噪音标题特征
_NOISE_TITLE_PATTERNS = (
    '百度百科',
    '汉典',
    '中国古代哲学',
    '汉语词汇',
    '阴阳学说',
    '什么是阴阳',
    '网易免费邮',
)


def _clean_text(raw: str, max_len: int = 240) -> str:
    text = html.unescape(re.sub(r'<[^>]+>', '', str(raw or '')))
    text = re.sub(r'\s+', ' ', text).strip()
    if len(text) > max_len:
        text = text[:max_len].rstrip() + '…'
    return text


def _is_relevant_guide(title: str, snippet: str, url: str, topic_tokens: list[str]) -> bool:
    """严格过滤非阴阳师攻略的百科/噪音结果。"""
    t = str(title or '')
    s = str(snippet or '')
    u = str(url or '').lower()
    combined = f'{t} {s}'.lower()

    if not t.strip():
        return False
    if any(noise in t for noise in _NOISE_TITLE_PATTERNS):
        return False
    if 'baike.baidu.com/item/%e9%98%b4%e9%98%b3/' in u:
        return False

    # 必须命中至少一个领域特征词，且命中主题词或“阵容/配速/攻略”
    has_domain = any(h in combined for h in _DOMAIN_HINTS)
    if not has_domain:
        return False
    has_topic = any(tok.lower() in combined for tok in topic_tokens if len(tok) >= 2)
    has_lineup_intent = any(k in combined for k in ('阵容', '配速', '攻略', '御魂', '速刷', '挂机', '通关'))
    return has_topic or has_lineup_intent


def resolve_topic_terms(task_name: str, dungeon: str = '') -> tuple[str, list[str]]:
    """根据任务名与副本路径生成最贴合玩家社区习惯的中文攻略主题词。"""
    tokens: list[str] = []
    if dungeon:
        parts = [p.strip() for p in re.split(r'[/·•\s]+', str(dungeon)) if p.strip()]
        # 优先具体副本名（如 “神罚”“悲鸣”“逢魔之时”），跳过泛化的分类/父级词
        for part in reversed(parts):
            if part not in ('御魂', '探索', '探查', '其他', '八岐大蛇') and part not in tokens:
                tokens.append(part)
    mapped = TASK_QUERY_KEYWORDS.get(str(task_name or '').strip(), ())
    for item in mapped:
        for seg in item.split():
            if seg not in tokens:
                tokens.append(seg)
    if not tokens and task_name:
        tokens.append(str(task_name).strip())

    # 魂王/神罚特殊增强，社区常用“魂王”称呼神罚
    if '神罚' in tokens:
        tokens = ['魂王', '神罚'] + [t for t in tokens if t not in ('魂王', '神罚')]
    elif '悲鸣' in tokens:
        tokens = ['魂土', '悲鸣'] + [t for t in tokens if t not in ('魂土', '悲鸣')]

    primary = ' '.join(tokens[:2]) if tokens else 'PVE'
    return primary, tokens


def _make_bilibili_opener(timeout: float = 6.0) -> urllib.request.OpenerDirector:
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    opener.addheaders = [
        ('User-Agent', DEFAULT_USER_AGENT),
        ('Accept-Language', 'zh-CN,zh;q=0.9'),
    ]
    try:
        # 标准浏览器访客会话初始化（拿到正常匿名会话 cookie，避免公开搜索接口 412）
        opener.open('https://www.bilibili.com/', timeout=timeout).read(1024)
    except Exception:  # noqa: BLE001
        pass
    return opener


def _search_bilibili(topic: str, topic_tokens: list[str], timeout: float = 6.0,
                     max_videos: int = 4, max_articles: int = 3) -> list[dict[str, Any]]:
    """检索 B站公开视频攻略与 B站图文专栏攻略（按最新+综合双路融合去重）。"""
    items: list[dict[str, Any]] = []
    opener = _make_bilibili_opener(timeout=min(timeout, 5.0))
    seen_urls: set[str] = set()

    def _fetch_type(search_type: str, order: str, page_size: int, keyword: str) -> list[dict[str, Any]]:
        url = 'https://api.bilibili.com/x/web-interface/search/type?' + urllib.parse.urlencode({
            'search_type': search_type,
            'keyword': keyword,
            'order': order,
            'page_size': page_size,
        })
        req = urllib.request.Request(url, headers={'Referer': 'https://search.bilibili.com/'})
        with opener.open(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode('utf-8', errors='ignore'))
        if int(payload.get('code') or 0) != 0:
            return []
        return list((payload.get('data') or {}).get('result') or [])

    # 1) B站视频（最新 pubdate 优先 + 综合热度 totalrank 补充）
    video_kw = f'阴阳师 {topic} 阵容 配速'
    video_rows: list[dict[str, Any]] = []
    for order in ('pubdate', 'totalrank'):
        try:
            video_rows.extend(_fetch_type('video', order, 5, video_kw))
        except Exception as exc:  # noqa: BLE001
            logger.debug(f'[WebGuide] B站视频({order})检索跳过: {exc}')

    v_added = 0
    for row in video_rows:
        if v_added >= max_videos:
            break
        bvid = str(row.get('bvid') or '').strip()
        link = f'https://www.bilibili.com/video/{bvid}' if bvid else str(row.get('arcurl') or '').strip()
        if not link or link in seen_urls:
            continue
        title = _clean_text(row.get('title', ''), max_len=110)
        desc = _clean_text(row.get('description', ''), max_len=240)
        if not _is_relevant_guide(title, desc, link, topic_tokens):
            continue
        pub_ts = int(row.get('pubdate') or 0)
        pub_date = time.strftime('%Y-%m-%d', time.localtime(pub_ts)) if pub_ts > 0 else ''
        seen_urls.add(link)
        items.append({
            'source': 'B站视频',
            'title': title,
            'snippet': desc,
            'url': link,
            'date': pub_date,
            'play': int(row.get('play') or 0),
        })
        v_added += 1

    # 2) B站图文专栏（含大量精确式神+御魂+配速文字）
    article_kw = f'阴阳师 {topic} 阵容'
    art_rows: list[dict[str, Any]] = []
    for order in ('pubdate', 'totalrank'):
        try:
            art_rows.extend(_fetch_type('article', order, 4, article_kw))
        except Exception as exc:  # noqa: BLE001
            logger.debug(f'[WebGuide] B站专栏({order})检索跳过: {exc}')

    a_added = 0
    for row in art_rows:
        if a_added >= max_articles:
            break
        aid = str(row.get('id') or '').strip()
        link = f'https://www.bilibili.com/read/cv{aid}' if aid else ''
        if not link or link in seen_urls:
            continue
        title = _clean_text(row.get('title', ''), max_len=110)
        desc = _clean_text(row.get('desc', ''), max_len=280)
        if not _is_relevant_guide(title, desc, link, topic_tokens):
            continue
        pub_ts = int(row.get('pub_time') or 0)
        pub_date = time.strftime('%Y-%m-%d', time.localtime(pub_ts)) if pub_ts > 0 else ''
        seen_urls.add(link)
        items.append({
            'source': 'B站专栏',
            'title': title,
            'snippet': desc,
            'url': link,
            'date': pub_date,
        })
        a_added += 1

    return items


def _classify_web_source(url: str) -> str:
    low = str(url or '').lower()
    if 'nga.cn' in low or 'nga.178.com' in low or 'ngabbs.com' in low:
        return 'NGA'
    if 'ds.163.com' in low:
        return '网易大神'
    if 'bilibili.com' in low:
        return 'B站'
    if '163.com' in low:
        return '网易官方/资讯'
    return '网页攻略'


def _load_search_api_config(ai_config: dict | None = None) -> tuple[str, str]:
    """读取可选正规搜索 API 配置（Tavily / Bocha / Serper）。"""
    cfg = ai_config or {}
    provider = str(cfg.get('search_provider') or '').strip().lower()
    api_key = str(cfg.get('search_api_key') or '').strip()
    if provider and api_key:
        return provider, api_key
    for env_name, prov in (
        ('BOCHA_API_KEY', 'bocha'),
        ('TAVILY_API_KEY', 'tavily'),
        ('SERPER_API_KEY', 'serper'),
    ):
        val = os.environ.get(env_name, '').strip()
        if val:
            return prov, val
    return '', ''


def _search_via_official_api(provider: str, api_key: str, query: str,
                             topic_tokens: list[str], timeout: float = 8.0) -> list[dict[str, Any]]:
    """通过正规官方搜索 API（Bocha / Tavily / Serper）检索 NGA / B站 / 大神 / 全网攻略。"""
    results: list[dict[str, Any]] = []
    if provider == 'tavily':
        body = json.dumps({
            'api_key': api_key,
            'query': query,
            'max_results': 6,
            'search_depth': 'basic',
        }).encode('utf-8')
        req = urllib.request.Request(
            'https://api.tavily.com/search',
            data=body,
            headers={'Content-Type': 'application/json'},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode('utf-8', errors='ignore'))
        for row in data.get('results') or []:
            title = _clean_text(row.get('title', ''), max_len=110)
            snippet = _clean_text(row.get('content', ''), max_len=260)
            url = str(row.get('url') or '').strip()
            if _is_relevant_guide(title, snippet, url, topic_tokens):
                results.append({
                    'source': _classify_web_source(url),
                    'title': title,
                    'snippet': snippet,
                    'url': url,
                    'date': str(row.get('published_date') or '')[:10],
                })
    elif provider == 'bocha':
        body = json.dumps({
            'query': query,
            'freshness': 'oneYear',
            'summary': True,
            'count': 6,
        }).encode('utf-8')
        req = urllib.request.Request(
            'https://api.bochaai.com/v1/web-search',
            data=body,
            headers={
                'Content-Type': 'application/json',
                'Authorization': f'Bearer {api_key}',
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode('utf-8', errors='ignore'))
        web_pages = ((data.get('data') or {}).get('webPages') or {}).get('value') or []
        for row in web_pages:
            title = _clean_text(row.get('name', ''), max_len=110)
            snippet = _clean_text(row.get('summary') or row.get('snippet', ''), max_len=260)
            url = str(row.get('url') or '').strip()
            if _is_relevant_guide(title, snippet, url, topic_tokens):
                results.append({
                    'source': _classify_web_source(url),
                    'title': title,
                    'snippet': snippet,
                    'url': url,
                    'date': str(row.get('datePublished') or '')[:10],
                })
    elif provider == 'serper':
        body = json.dumps({'q': query, 'gl': 'cn', 'hl': 'zh-cn', 'num': 6}).encode('utf-8')
        req = urllib.request.Request(
            'https://google.serper.dev/search',
            data=body,
            headers={'Content-Type': 'application/json', 'X-API-KEY': api_key},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode('utf-8', errors='ignore'))
        for row in data.get('organic') or []:
            title = _clean_text(row.get('title', ''), max_len=110)
            snippet = _clean_text(row.get('snippet', ''), max_len=260)
            url = str(row.get('link') or '').strip()
            if _is_relevant_guide(title, snippet, url, topic_tokens):
                results.append({
                    'source': _classify_web_source(url),
                    'title': title,
                    'snippet': snippet,
                    'url': url,
                    'date': str(row.get('date') or '')[:10],
                })
    return results


def _search_bing_rss(topic: str, topic_tokens: list[str], timeout: float = 6.0,
                     max_items: int = 4) -> list[dict[str, Any]]:
    """零配置公开 Bing RSS 通道：精准检索 NGA / 网易大神 / 网页攻略并过滤噪音。"""
    queries = (
        f'site:nga.178.com OR site:bbs.nga.cn 阴阳师 {topic} 阵容',
        f'site:ds.163.com OR site:nga.178.com 阴阳师 {topic} 攻略',
    )
    headers = {
        'User-Agent': DEFAULT_USER_AGENT,
        'Accept-Language': 'zh-CN,zh;q=0.9',
    }
    items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    for q in queries:
        if len(items) >= max_items:
            break
        url = 'https://cn.bing.com/search?' + urllib.parse.urlencode({'format': 'rss', 'q': q})
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode('utf-8', errors='ignore')
            if not body.strip().startswith('<'):
                continue
            root = ET.fromstring(body)
            for node in root.findall('.//item'):
                if len(items) >= max_items:
                    break
                link = str(node.findtext('link') or '').strip()
                if not link or link in seen_urls:
                    continue
                title = _clean_text(node.findtext('title') or '', max_len=110)
                desc = _clean_text(node.findtext('description') or '', max_len=240)
                if not _is_relevant_guide(title, desc, link, topic_tokens):
                    continue
                pub = _clean_text(node.findtext('pubDate') or '', max_len=32)
                seen_urls.add(link)
                items.append({
                    'source': _classify_web_source(link),
                    'title': title,
                    'snippet': desc,
                    'url': link,
                    'date': pub,
                })
        except Exception as exc:  # noqa: BLE001
            logger.debug(f'[WebGuide] Bing RSS({q}) 检索跳过: {exc}')

    return items


def format_guides_for_prompt(items: list[dict[str, Any]], max_chars: int = 2600) -> str:
    """将多源攻略条目格式化为紧凑、高信息密度的提示词参考文本。"""
    if not items:
        return ''
    lines: list[str] = []
    used_chars = 0
    for idx, it in enumerate(items, 1):
        src = str(it.get('source') or '网页攻略')
        date = str(it.get('date') or '').strip()
        date_tag = f' {date}' if date else ''
        title = _clean_text(it.get('title', ''), max_len=100)
        snippet = _clean_text(it.get('snippet', ''), max_len=220)
        entry = f'{idx}. [{src}{date_tag}] {title}'
        if snippet:
            entry += f'\n   要点: {snippet}'
        if used_chars + len(entry) > max_chars and lines:
            break
        lines.append(entry)
        used_chars += len(entry) + 1
    return '\n'.join(lines)


def fetch_community_guides(
    task_name: str,
    dungeon: str = '',
    *,
    ttl_hours: float = 24.0,
    cache_path: str = meta_version.CACHE_PATH,
    timeout: float = 6.0,
    web_url: str = '',
    ai_config: dict | None = None,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """多源并发检索当前玩法/副本的 B站、NGA、网易大神及网页攻略，并自动缓存。

    返回结构：
    {
        'topic': '魂王 神罚',
        'items': [...],
        'summary_text': '1. [B站视频 ...] ...',
        'sources': ['B站视频', 'B站专栏', 'NGA'],
        'from_cache': False,
        'stale': False,
        'offline': False,
        'fetched_at': 1795...,
    }
    """
    topic, topic_tokens = resolve_topic_terms(task_name, dungeon)
    cache_key = f'community_guides::{task_name}::{dungeon or topic}'

    cache = meta_version.load_cache(cache_path)
    cached_entry = dict(cache.get(cache_key) or {})
    age = meta_version.cache_age_hours(cached_entry)

    if (
        not force_refresh
        and cached_entry
        and cached_entry.get('items')
        and ttl_hours > 0
        and age <= ttl_hours
    ):
        items = list(cached_entry['items'])
        sources = sorted({str(x.get('source') or '网页攻略') for x in items})
        return {
            'topic': topic,
            'items': items,
            'summary_text': format_guides_for_prompt(items),
            'sources': sources,
            'from_cache': True,
            'stale': False,
            'offline': False,
            'fetched_at': cached_entry.get('fetched_at'),
        }

    provider, api_key = _load_search_api_config(ai_config)
    collected: list[dict[str, Any]] = []

    with ThreadPoolExecutor(max_workers=3, thread_name_prefix='lineup-web-guide') as pool:
        futures = [
            pool.submit(_search_bilibili, topic, topic_tokens, timeout),
        ]
        if provider and api_key:
            q_nga = f'阴阳师 {topic} 阵容 配速 攻略 NGA B站 大神'
            futures.append(pool.submit(_search_via_official_api, provider, api_key, q_nga, topic_tokens, timeout))
        else:
            futures.append(pool.submit(_search_bing_rss, topic, topic_tokens, timeout))

        if web_url:
            futures.append(pool.submit(
                lambda: [{
                    'source': '自定义攻略源',
                    'title': f'{topic} 远端攻略资料',
                    'snippet': _clean_text(meta_version.fetch_text(web_url, timeout=int(timeout)), max_len=400),
                    'url': web_url,
                    'date': time.strftime('%Y-%m-%d'),
                }]
            ))

        for fut in as_completed(futures):
            try:
                rows = fut.result() or []
                collected.extend(rows)
            except Exception as exc:  # noqa: BLE001
                logger.debug(f'[WebGuide] 子检索任务异常跳过: {exc}')

    # 按 URL + 标题去重，保留最多 8 条（兼顾 B站视频 / B站专栏 / NGA / 网易大神 / 网页）
    deduped: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for it in collected:
        k = (str(it.get('url') or '').strip() or str(it.get('title') or '').strip()).lower()
        if not k or k in seen_keys:
            continue
        seen_keys.add(k)
        deduped.append(it)
        if len(deduped) >= 8:
            break

    if deduped:
        now_ts = time.time()
        sources = sorted({str(x.get('source') or '网页攻略') for x in deduped})
        cache[cache_key] = {
            'topic': topic,
            'items': deduped,
            'sources': sources,
            'fetched_at': now_ts,
        }
        meta_version.save_cache(cache, cache_path)
        return {
            'topic': topic,
            'items': deduped,
            'summary_text': format_guides_for_prompt(deduped),
            'sources': sources,
            'from_cache': False,
            'stale': False,
            'offline': False,
            'fetched_at': now_ts,
        }

    # 联网未拿到新结果时，若有旧缓存则优雅降级沿用并标记 stale
    if cached_entry and cached_entry.get('items'):
        items = list(cached_entry['items'])
        sources = sorted({str(x.get('source') or '网页攻略') for x in items})
        return {
            'topic': topic,
            'items': items,
            'summary_text': format_guides_for_prompt(items),
            'sources': sources,
            'from_cache': True,
            'stale': True,
            'offline': False,
            'fetched_at': cached_entry.get('fetched_at'),
        }

    return {
        'topic': topic,
        'items': [],
        'summary_text': '',
        'sources': [],
        'from_cache': False,
        'stale': False,
        'offline': True,
        'fetched_at': None,
    }
