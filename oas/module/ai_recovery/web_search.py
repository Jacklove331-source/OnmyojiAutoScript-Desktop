"""Bounded public search for recovery evidence; result links are never executed."""
from __future__ import annotations

from copy import deepcopy
import builtins
import hashlib
import html
import ipaddress
import json
import os
from pathlib import Path
import re
import time
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET

from module.ai_recovery.config import ROOT

USER_AGENT = 'OAS-RecoverySearch/1.0'
MAX_RESPONSE_BYTES = 512 * 1024
PRIMARY_DOMAINS = ('python.org', 'github.com', 'numpy.org', 'opencv.org',
                   'onnxruntime.ai', 'pydantic.dev', 'fastapi.tiangolo.com',
                   'uvicorn.org', 'developer.android.com', 'learn.microsoft.com',
                   'api-docs.deepseek.com', 'yys.163.com')


def public_url(value):
    try:
        parts = urllib.parse.urlsplit(str(value).strip())
        host = (parts.hostname or '').lower().rstrip('.')
        if parts.scheme not in ('http', 'https') or not host or parts.username or parts.password:
            return ''
        if host == 'localhost' or host.endswith(('.localhost', '.local', '.internal')) or '.' not in host:
            return ''
        try:
            ipaddress.ip_address(host)
            return ''
        except ValueError:
            pass
        # Source links are citations, not authenticated URLs or fetch targets.
        return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, '', ''))[:1000]
    except ValueError:
        return ''


class RecoveryWebSearch:
    def __init__(self, cfg, *, root=None, search_config=None, secrets=(), clock=None):
        self.cfg = cfg.web_search
        self.clock = clock or time.time
        self.root = Path(root or os.environ.get('OAS_AI_LOG_DIR') or ROOT/'log/ai_recovery')/'web_search'
        if search_config is None:
            try:
                from module.lineup.deepseek import load_config
                search_config = load_config()
            except Exception:
                search_config = {}
        self.provider = str(search_config.get('search_provider') or '').lower()
        self.key = str(search_config.get('search_api_key') or '')
        if self.provider not in ('bocha', 'tavily', 'serper') or not self.key:
            self.provider, self.key = 'bing', ''
            for name, provider in (('BOCHA_API_KEY', 'bocha'), ('TAVILY_API_KEY', 'tavily'), ('SERPER_API_KEY', 'serper')):
                if os.environ.get(name):
                    self.provider, self.key = provider, os.environ[name]
                    break
        self.account = cfg.config_name
        self.secrets = tuple(str(secret) for secret in (*secrets, cfg.api_key or cfg.resolve_api_key(),
                            search_config.get('api_key'), self.key) if secret and len(str(secret)) >= 4)
        self.memo = {}

    def clean(self, value, limit=500):
        text = html.unescape(re.sub(r'<[^>]*>', ' ', str(value or '')))
        for secret in self.secrets:
            text = text.replace(secret, '[redacted]')
        if self.account:
            text = re.sub(r'\b'+re.escape(self.account)+r'\b', '[redacted]', text)
        text = re.sub(r'\b(?:sk-[\w-]{8,}|tvly-[\w-]{8,}|gh[pousr]_[\w]{15,}|github_pat_[\w]{20,})\b', '[redacted]', text)
        text = re.sub(r'(?i)\b(?:api[_-]?key|authorization|password|cookie|access[_-]?token)\s*[:=]\s*(?:bearer\s+)?[^\s,;]+', '[redacted]', text)
        text = re.sub(r'(?i)\bbearer\s+\S+', '[redacted]', text)
        text = re.sub(r'[A-Za-z]:[\\/][^\s"\']*|\\\\[^\s"\']+|(?<!\w)/(?:Users|home|config|tmp|data)/[^\s"\']*', '[local-path]', text)
        text = re.sub(r'\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b|\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b', '[private-address]', text)
        return re.sub(r'\s+', ' ', text).strip()[:limit]

    def fault_query(self, context):
        fault = context.get('fault') or context
        error = str(fault.get('error') or fault.get('anomaly_detail') or '')
        exception = re.search(r'\b[A-Za-z][A-Za-z0-9_]*(?:Error|Exception)\b', error)
        if exception:
            # Send public error names and symbols, never entire logs/tracebacks.
            symbols = re.findall(r"(?:has no attribute|No module named)\s+['\"]([A-Za-z_][\w.]{0,50})", error)
            return self.clean('Python '+exception[0]+' '+' '.join(symbols)+' fix official documentation', 240)
        task = str(fault.get('task') or '')
        task = task if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,60}', task) else ''
        return self.clean('阴阳师 OnmyojiAutoScript '+task+' 界面卡住 异常 修复', 240)

    def for_fault(self, context):
        return self.search(self.fault_query(context))

    def _rows(self, rows):
        result, seen = [], set()
        if not isinstance(rows,(list,tuple)):
            return result
        for row in rows:
            if not isinstance(row, dict):
                continue
            raw_url = str(row.get('url') or '')
            if any(secret in urllib.parse.unquote(raw_url) for secret in self.secrets):
                continue
            url = public_url(raw_url)
            if not url or url in seen:
                continue
            seen.add(url)
            host = urllib.parse.urlsplit(url).hostname.lower()
            result.append({'title':self.clean(row.get('title'),120), 'url':url,
                           'snippet':self.clean(row.get('snippet'),500), 'source':host,
                           'primary':any(host == domain or host.endswith('.'+domain) for domain in PRIMARY_DOMAINS)})
        result.sort(key=lambda row:not row['primary'])
        return result[:20]

    def _relevant(self, row, query):
        text=(row['title']+' '+row['snippet']+' '+row['url']).lower()
        exception=re.search(r'\b[A-Za-z][A-Za-z0-9_]*(?:Error|Exception)\b',query)
        if exception:
            return exception[0].lower() in text
        words=re.findall(r'[A-Za-z_][A-Za-z0-9_.]{2,}|[\u4e00-\u9fff]{2,}',query.lower())
        ignored={'python','official','documentation','docs','fix','how','the','and','error','修复','异常','界面卡住'}
        words=[word for word in words if word not in ignored]
        return any(word in text for word in words) if words else row['primary']

    def _read(self, request):
        with urllib.request.urlopen(request, timeout=self.cfg.timeout_s) as response:
            body = response.read(MAX_RESPONSE_BYTES+1)
        if len(body)>MAX_RESPONSE_BYTES:
            raise ValueError('Search response too large')
        return body.decode('utf-8', errors='replace')

    def _request(self, provider, query):
        headers = {'User-Agent':USER_AGENT, 'Accept-Language':'zh-CN,zh;q=0.9,en;q=0.8'}
        count = self.cfg.max_results
        if provider=='bing':
            url = 'https://cn.bing.com/search?'+urllib.parse.urlencode({'format':'rss','q':query})
            document = ET.fromstring(self._read(urllib.request.Request(url,headers=headers)))
            return [{'title':node.findtext('title'), 'url':node.findtext('link'),
                     'snippet':node.findtext('description')} for node in document.findall('.//item')[:20]]
        if provider=='python_docs':
            exception=re.search(r'\b[A-Za-z][A-Za-z0-9_]*(?:Error|Exception)\b',query)
            cls=getattr(builtins,exception[0],None) if exception else None
            if not isinstance(cls,type) or not issubclass(cls,BaseException):
                return []
            url='https://docs.python.org/3.10/library/exceptions.html'
            document=self._read(urllib.request.Request(url,headers=headers))
            start=re.search(r'id=["\"](?:builtins\.)?'+re.escape(exception[0])+r'["\"]',document)
            if not start:
                return []
            section=document[start.start():start.start()+3500]
            section=section.split('>',1)[-1]
            section=section.split('</dd>',1)[0]
            return [{'title':exception[0]+' — Python official documentation','url':url,
                     'snippet':self.clean(section,500)}]
        if provider=='github':
            exception=re.search(r'\b[A-Za-z][A-Za-z0-9_]*(?:Error|Exception)\b',query)
            if exception:
                github_query='repo:python/cpython '+exception[0]
            elif '阴阳师' in query or 'onmyojiautoscript' in query.lower():
                terms=re.sub(r'阴阳师|OnmyojiAutoScript|界面卡住|异常|修复',' ',query,flags=re.IGNORECASE)
                github_query='repo:nearaura/OnmyojiAutoScript '+terms.strip()
            else:
                github_query=re.sub(r'\bsite:\S+','',query)
            url='https://api.github.com/search/issues?'+urllib.parse.urlencode({'q':github_query,'per_page':count})
            headers['Accept']='application/vnd.github+json'
            data=json.loads(self._read(urllib.request.Request(url,headers=headers)))
            return [{'title':row.get('title'),'url':row.get('html_url'),'snippet':row.get('body')}
                    for row in data.get('items') or []]
        if provider=='tavily':
            url='https://api.tavily.com/search'
            headers['Authorization']='Bearer '+self.key
            payload={'query':query,'search_depth':'basic','max_results':count,
                     'include_answer':False,'include_raw_content':False}
        elif provider=='bocha':
            url='https://api.bochaai.com/v1/web-search'
            headers['Authorization']='Bearer '+self.key
            payload={'query':query,'summary':True,'count':count}
        elif provider=='serper':
            url='https://google.serper.dev/search'
            headers['X-API-KEY']=self.key
            payload={'q':query,'num':count,'gl':'cn','hl':'zh-cn'}
        else:
            raise ValueError('Unknown search provider')
        headers['Content-Type']='application/json'
        request=urllib.request.Request(url,data=json.dumps(payload).encode('utf-8'),headers=headers)
        data=json.loads(self._read(request))
        if provider=='tavily':
            return [{'title':row.get('title'),'url':row.get('url'),'snippet':row.get('content')} for row in data.get('results') or []]
        if provider=='bocha':
            data=data.get('data') or data
            return [{'title':row.get('name'),'url':row.get('url'),'snippet':row.get('summary') or row.get('snippet')} for row in (data.get('webPages') or {}).get('value') or []]
        return [{'title':row.get('title'),'url':row.get('link'),'snippet':row.get('snippet')} for row in data.get('organic') or []]

    def search(self, query):
        try:
            return self._search(query)
        except Exception:
            return {'query':'','items':[],'untrusted':True,'from_cache':False,
                    'stale':False,'status':'unavailable'}

    def _search(self, query):
        raw=str(query or '')
        if len(raw)>400 or '\n' in raw or '\r' in raw or re.search(r'^\s*(?:def|class)\s+\w+|Traceback \(most recent call last\)',raw):
            return {'query':'','items':[],'untrusted':True,'from_cache':False,
                    'stale':False,'status':'unsafe_query'}
        query=self.clean(query,240)
        # URLs are unnecessary for keyword search and can contain private data.
        query=re.sub(r'https?://\S+',' ',query)
        query=re.sub(r'\[(?:redacted|local-path|private-address)\]',' ',query)
        query=re.sub(r'\s+',' ',query).strip()
        empty={'query':query,'items':[],'untrusted':True,'from_cache':False,'stale':False}
        if not self.cfg.enabled:
            return dict(empty,status='disabled')
        if len(query)<4:
            return dict(empty,status='empty_query')
        if query in self.memo:
            return deepcopy(self.memo[query])
        if len(self.memo)>=self.cfg.max_queries:
            return dict(empty,status='query_limit')
        key=hashlib.sha256((self.provider+'|'+query).encode('utf-8')).hexdigest()
        path=self.root/(key+'.json')
        cached={}
        try:
            if path.stat().st_size<=MAX_RESPONSE_BYTES:
                cached=json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(cached,dict) or cached.get('query')!=query:
                cached={}
        except (OSError,ValueError):
            cached={}
        old_rows=[row for row in self._rows(cached.get('items') or []) if self._relevant(row,query)][:self.cfg.max_results]
        try:
            age=self.clock()-float(cached.get('fetched_at') or 0)
        except (TypeError,ValueError):
            age=float('inf')
        ttl=self.cfg.cache_hours*3600 if old_rows else min(60,self.cfg.cache_hours*3600)
        if 0<=age<ttl:
            result=dict(empty,items=old_rows,provider=cached.get('provider',self.provider),
                        status='ok' if old_rows else 'unavailable',from_cache=True)
            self.memo[query]=result
            return deepcopy(result)
        rows=[]
        provider=self.provider
        for provider in dict.fromkeys((self.provider,'bing','python_docs','github')):
            try:
                rows=[row for row in self._rows(self._request(provider,query)) if self._relevant(row,query)][:self.cfg.max_results]
                if rows:
                    break
            except Exception:
                # Never expose request exceptions: they may contain API credentials.
                continue
        stale=not rows and bool(old_rows)
        result=dict(empty,items=rows or old_rows,provider=provider,status='ok' if rows or old_rows else 'unavailable',
                    from_cache=stale,stale=stale)
        if not stale:
            temporary=path.with_suffix('.'+uuid.uuid4().hex+'.tmp')
            try:
                self.root.mkdir(parents=True,exist_ok=True)
                saved=dict(result,fetched_at=self.clock())
                temporary.write_text(json.dumps(saved,ensure_ascii=False),encoding='utf-8')
                os.replace(temporary,path)
            except OSError:
                pass
            finally:
                try: temporary.unlink(missing_ok=True)
                except OSError: pass
        self.memo[query]=result
        return deepcopy(result)


def prompt_evidence(value):
    """Keep untrusted citations bounded when adding them to a model request."""
    if not isinstance(value,dict):
        return {}
    result={key:value[key] for key in ('provider','status','from_cache','stale') if key in value}
    result.update(query=str(value.get('query') or '')[:240],untrusted=True,items=[])
    for row in (value.get('items') or [])[:6]:
        if isinstance(row,dict) and public_url(row.get('url')):
            result['items'].append({'title':str(row.get('title') or '')[:120],
                                    'snippet':str(row.get('snippet') or '')[:500],
                                    'url':public_url(row['url'])})
    return result
