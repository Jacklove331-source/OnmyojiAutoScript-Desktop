"""Read-only AI recovery summaries for the desktop UI.

These routes inspect local records only. They never enable recovery, invoke a
model, operate a device, or create an account/configuration.
"""
from __future__ import annotations

import json
import math
import os
import re
import time
import urllib.error
import urllib.request
from itertools import islice
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel

from module.ai_recovery.config import DEFAULT_CONFIG_PATH, DEFAULT_KEY_FILE, ROOT, load_config
from module.ai_recovery.reporting import health_report, pending_repairs

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None


ai_app = APIRouter(prefix='/ai', tags=['ai-recovery'])
CONFIG_DIR = ROOT / 'config'
_REDACTED = '[redacted]'
_PATH = re.compile(r'https?://\S+|[A-Za-z]:[\\/][^\r\n<>"\']*|\\\\[^\r\n<>"\']+|(?<![\w:])/(?:[^\s<>"\']+)')
_RELATIVE_PATH = re.compile(r'(?<!\w)(?:\.{1,2}[\\/])?[\w.-]+[\\/][\w./\\-]+')
_TOKEN = re.compile(r'\b(?:sk|sess)-[A-Za-z0-9_-]+', re.IGNORECASE)
_CREDENTIAL = re.compile(
    r'(?i)\b(?:api[_ -]?key|authorization|access[_ -]?token|password)\s*[:=]\s*'
    r'(?:bearer\s+)?[^\s,;]+')


def _account(name: str) -> str:
    # ConfigManager.all_script_files() creates oas1 when empty: do not call it.
    if (not name or name != name.strip() or len(name) > 80
            or not all(c.isalnum() or c in '_- ' for c in name)):
        raise HTTPException(400, 'Invalid account name')
    if name.casefold() == 'template':
        raise HTTPException(404, 'Account not found')
    try:
        root = Path(CONFIG_DIR).resolve()
        path = (root / (name + '.json')).resolve(strict=True)
        if path.parent != root or not path.is_file():
            raise HTTPException(404, 'Account not found')
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        if not isinstance(data, dict) or not isinstance(data.get('script'), dict):
            raise HTTPException(404, 'Account not found')
    except (OSError, ValueError, RuntimeError):
        raise HTTPException(404, 'Account not found') from None
    return path.stem


def _mapping(value) -> dict:
    return value if isinstance(value, dict) else {}


def _number(value, default=0):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return default
    try:
        return max(0, value) if math.isfinite(value) else default
    except (OverflowError, TypeError):
        return default


def _count(value) -> int:
    return int(_number(value))


def _text(value, secrets=(), limit=500) -> str:
    if not isinstance(value, str):
        return ''
    # Redact before truncation so a credential cut at the limit cannot leak.
    for secret in secrets:
        if secret:
            value = value.replace(secret, _REDACTED)
    value = _CREDENTIAL.sub(_REDACTED, value)
    value = _TOKEN.sub(_REDACTED, value)
    value = _PATH.sub(_REDACTED, value)
    value = _RELATIVE_PATH.sub(_REDACTED, value)
    value = ''.join(c for c in value if c >= ' ' and c != '\x7f')
    return value[:limit]


def _verification(value, secrets) -> dict:
    value = _mapping(value)
    result = {key: _text(value[key], secrets, 160) for key in
              ('kind', 'reason', 'page_before', 'page_after', 'expected_page')
              if key in value}
    if 'verified' in value:
        result['verified'] = value['verified'] is True
    for key in ('version', 'observations'):
        if key in value:
            result[key] = _count(value[key])
    return result


def _repair(value, secrets) -> dict:
    value = _mapping(value)
    result = {key: _text(value.get(key), secrets, 160 if key != 'message' else 500)
              for key in ('id', 'task', 'anomaly', 'kind', 'status', 'message')}
    result.update({key: _number(value.get(key))
                   for key in ('created_at', 'updated_at')})
    result['occurrences'] = _count(value.get('occurrences'))
    result['verification'] = _verification(value.get('verification'), secrets)
    return result


def _repairs(values, name, secrets, limit) -> list[dict]:
    if not isinstance(values, list):
        return []
    candidates = (item for item in values if isinstance(item, dict)
                  and item.get('config') == name and item.get('status') == 'pending')
    return [_repair(item, secrets) for item in islice(candidates, limit)]


def _budget(value, name, secrets) -> dict:
    value = _mapping(value)
    state = _mapping(value.get('state'))
    limits = _mapping(value.get('limits'))
    result = {'config': name, 'state': {'day': _text(state.get('day'), secrets, 10)},
              'limits': {}, 'state_readable': value.get('state_readable') is True,
              'incident_calls': _count(value.get('incident_calls')),
              'reservation_cny': _number(value.get('reservation_cny'))}
    for key in ('hour', 'calls_today', 'calls_hour', 'tokens_today'):
        result['state'][key] = _count(state.get(key))
    for key in ('cost_today', 'last_call'):
        result['state'][key] = _number(state.get(key))
    for key in ('per_incident_calls', 'per_hour_calls', 'per_day_calls'):
        result['limits'][key] = _count(limits.get(key))
    result['limits']['per_day_cny'] = _number(limits.get('per_day_cny'))
    return result


def _health(raw, cfg, name, secrets) -> dict:
    raw = _mapping(raw)
    result = {'config': name, 'enabled': cfg.enabled is True,
              'mode': cfg.mode if cfg.mode in ('observe', 'auto') else 'observe',
              'has_key': any(bool(secret) for secret in secrets),
              'period_hours': _number(raw.get('period_hours'), 24)}
    for key in ('incidents', 'verified_recoveries', 'legacy_recoveries_need_review',
                'pending_repairs'):
        result[key] = _count(raw.get(key))
    # Outcome keys are also untrusted log input; expose only known categories.
    outcomes = _mapping(raw.get('outcomes'))
    known = ('recovered', 'observed', 'stopped', 'unavailable', 'needs_human',
             'cooldown', 'skipped', 'unknown')
    result['outcomes'] = {key: _count(outcomes[key]) for key in known if key in outcomes}
    result['budget'] = _budget(raw.get('budget'), name, secrets)
    for section, keys in (
        ('knowledge', ('entries', 'reliable', 'legacy_not_replayed')),
        ('templates', ('active', 'verified_click_plans')),
    ):
        value = _mapping(raw.get(section))
        result[section] = {key: _count(value.get(key)) for key in keys}
    safety = _mapping(raw.get('safety'))
    result['safety'] = {'verification_frames': _count(safety.get('verification_frames')),
                        'max_replans': _count(safety.get('max_replans')),
                        'source_template_overwrite': safety.get('source_template_overwrite') is True}
    result['repair_requests'] = _repairs(raw.get('repair_requests'), name, secrets, 10)
    failures = raw.get('recent_failures')
    result['recent_failures'] = [
        {key: _text(item.get(key), secrets, 500 if key == 'message' else 40)
         for key in ('time', 'outcome', 'message')}
        for item in (failures[-10:] if isinstance(failures, list) else [])
        if isinstance(item, dict)]
    return result


def _context(config):
    name = _account(config)
    # Refresh key presence after a local key-file edit, without modifying it.
    cfg = load_config(config_name=name, force=True)
    return name, cfg, (cfg.api_key,)


def _unavailable():
    # Exception text can contain local paths or credentials.
    return HTTPException(503, 'AI recovery report is temporarily unavailable',
                         headers={'Cache-Control': 'no-store'})


@ai_app.get('/health')
def get_health(response: Response, config: str = Query(..., max_length=80)):
    response.headers['Cache-Control'] = 'no-store'
    try:
        name, cfg, secrets = _context(config)
        return _health(health_report(cfg), cfg, name, secrets)
    except HTTPException:
        raise
    except Exception:
        raise _unavailable() from None


@ai_app.get('/repairs')
def get_repairs(response: Response, config: str = Query(..., max_length=80)):
    response.headers['Cache-Control'] = 'no-store'
    try:
        name, cfg, secrets = _context(config)
        values = pending_repairs(name)
        # The UI only needs a bounded page; total still describes the full queue.
        items = _repairs(values, name, secrets, 100)
        total = sum(isinstance(item, dict) and item.get('config') == name
                    and item.get('status') == 'pending' for item in values)
        return {'config': name, 'total': total, 'items': items}
    except HTTPException:
        raise
    except Exception:
        raise _unavailable() from None


# --------------------- AI 修复 & 统一 API 凭据可视化配置 ---------------------

DEEPSEEK_JSON_PATH = CONFIG_DIR / 'deepseek.json'
_ALLOWED_SEARCH_PROVIDERS = {'', 'bocha', 'tavily', 'serper'}


def _mask_secret(secret: str) -> str:
    s = str(secret or '').strip()
    if not s:
        return ''
    if len(s) <= 8:
        return s[:2] + '****'
    return f'{s[:4]}****{s[-4:]}'


def _read_yaml_dict(path: Path) -> dict:
    if yaml is None or not path.exists():
        return {}
    try:
        raw = yaml.safe_load(path.read_text(encoding='utf-8'))
        return raw if isinstance(raw, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _write_atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(text, encoding='utf-8')
    os.replace(tmp, path)


def _read_deepseek_json() -> dict:
    if not DEEPSEEK_JSON_PATH.exists():
        return {}
    try:
        raw = json.loads(DEEPSEEK_JSON_PATH.read_text(encoding='utf-8'))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def _resolve_key_file_path(cfg) -> Path:
    kf = Path(getattr(getattr(cfg, 'api', None), 'key_file', '') or DEFAULT_KEY_FILE)
    if not kf.is_absolute():
        kf = ROOT / kf
    return kf


def _read_unified_ai_config() -> dict:
    cfg = load_config(force=True)
    ds = _read_deepseek_json()
    api_key = cfg.api_key or str(ds.get('api_key') or '').strip()
    search_provider = str(ds.get('search_provider') or '').strip().lower()
    if search_provider not in _ALLOWED_SEARCH_PROVIDERS:
        search_provider = ''
    search_key = str(ds.get('search_api_key') or '').strip()
    if not search_key:
        for env_k, prov in (('BOCHA_API_KEY', 'bocha'), ('TAVILY_API_KEY', 'tavily'), ('SERPER_API_KEY', 'serper')):
            val = os.environ.get(env_k, '').strip()
            if val:
                search_key = val
                if not search_provider:
                    search_provider = prov
                break

    from module.ai_recovery.reasoning import thinking,effort,default_models
    return {
        'reasoning_settings_supported': True,
        'model_options': default_models(),
        'thinking_enabled': cfg.api.thinking=='enabled',
        'reasoning_effort': cfg.api.reasoning_effort,
        'code_repair_thinking_enabled': cfg.code_repair.thinking=='enabled',
        'code_repair_reasoning_effort': cfg.code_repair.reasoning_effort,
        'lineup_thinking_enabled': thinking(ds.get('thinking'))=='enabled',
        'lineup_reasoning_effort': effort(ds.get('reasoning_effort')),
        'enabled': bool(cfg.enabled),
        'mode': cfg.mode if cfg.mode in ('observe', 'auto') else 'observe',
        'code_repair_enabled': bool(cfg.code_repair.enabled),
        'base_url': str(cfg.api.base_url or 'https://api.deepseek.com'),
        'model': str(cfg.api.model or 'deepseek-flash'),
        'code_repair_model': str(cfg.code_repair.model or cfg.api.model or 'deepseek-flash'),
        'lineup_model': str(ds.get('model') or 'deepseek-flash'),
        'has_api_key': bool(api_key),
        'api_key_masked': _mask_secret(api_key),
        'search_provider': search_provider,
        'has_search_api_key': bool(search_key),
        'search_api_key_masked': _mask_secret(search_key),
    }


class AiConfigUpdate(BaseModel):
    thinking_enabled: Optional[bool] = None
    reasoning_effort: Optional[str] = None
    code_repair_thinking_enabled: Optional[bool] = None
    code_repair_reasoning_effort: Optional[str] = None
    lineup_thinking_enabled: Optional[bool] = None
    lineup_reasoning_effort: Optional[str] = None
    enabled: Optional[bool] = None
    mode: Optional[str] = None
    code_repair_enabled: Optional[bool] = None
    base_url: Optional[str] = None
    model: Optional[str] = None
    code_repair_model: Optional[str] = None
    lineup_model: Optional[str] = None
    api_key: Optional[str] = None
    clear_api_key: bool = False
    search_provider: Optional[str] = None
    search_api_key: Optional[str] = None
    clear_search_api_key: bool = False


class AiConfigTestRequest(BaseModel):
    thinking_enabled: Optional[bool] = None
    reasoning_effort: Optional[str] = None
    base_url: Optional[str] = None
    model: Optional[str] = None
    api_key: Optional[str] = None


def _validate_base_url(url: str) -> str:
    cleaned = str(url or '').strip().rstrip('/')
    if not cleaned or len(cleaned) > 240:
        raise HTTPException(400, 'API 地址不能为空且长度不能超过 240 字符')
    if not (cleaned.startswith('https://') or cleaned.startswith('http://')):
        raise HTTPException(400, 'API 地址必须以 https:// 或 http:// 开头')
    return cleaned


def _validate_model_name(name: str, field_label: str) -> str:
    cleaned = str(name or '').strip()
    if not cleaned or len(cleaned) > 120 or any(c.isspace() for c in cleaned):
        raise HTTPException(400, f'{field_label} 名称格式无效')
    return cleaned


_MODEL_CATALOG_CACHE = {}


@ai_app.get('/models')
def get_ai_models(response: Response):
    """Read available model capabilities without exposing provider credentials."""
    import hashlib
    from module.ai_recovery.reasoning import default_models,LEVELS
    response.headers['Cache-Control']='no-store'
    cfg=load_config(force=True)
    key=cfg.api_key or str(_read_deepseek_json().get('api_key') or '')
    if not key:return {'models':default_models(),'source':'built_in','message':'保存 API Key 后可刷新接口型号'}
    base_url=_validate_base_url(cfg.api.base_url)
    cache_key=hashlib.sha256((base_url+'|'+key).encode()).hexdigest()
    cached=_MODEL_CATALOG_CACHE.get(cache_key)
    if cached and time.monotonic()-cached[0]<60:return {'models':cached[1],'source':'api'}
    request=urllib.request.Request(base_url+'/models',headers={'Authorization':'Bearer '+key})
    try:
        with urllib.request.urlopen(request,timeout=15) as remote:
            raw=remote.read(1024*1024+1)
        if len(raw)>1024*1024:raise ValueError('Model catalog too large')
        data=json.loads(raw)
        known={row['id']:row for row in default_models()}
        models=[]
        for row in (data.get('data') or [])[:100]:
            if not isinstance(row,dict):continue
            model_id=str(row.get('id') or '')
            if not model_id or len(model_id)>120 or any(char.isspace() for char in model_id):continue
            if key in model_id:continue
            fallback=known.get(model_id,{})
            source_effort=row.get('effort') if isinstance(row.get('effort'),dict) else fallback.get('effort',{})
            levels=[value for value in source_effort.get('supported_levels',LEVELS) if value in LEVELS] or list(LEVELS)
            item={'id':model_id,'name':str(row.get('name') or fallback.get('name') or model_id).replace(key,'[redacted]')[:100],
                  'effort':{'supported_levels':levels,'default_level':source_effort.get('default_level','high')}}
            modalities=row.get('input_modalities',fallback.get('input_modalities'))
            if isinstance(modalities,list):item['input_modalities']=[value for value in modalities if value in ('text','image')]
            models.append(item)
        if not models:raise ValueError('Empty model catalog')
        _MODEL_CATALOG_CACHE[cache_key]=(time.monotonic(),models)
        return {'models':models,'source':'api'}
    except Exception:
        raise HTTPException(503,'暂时无法读取接口型号，已保留当前选择与内置列表') from None


@ai_app.get('/config')
def get_ai_config(response: Response):
    """读取 AI 修复与全局大模型 API 配置（密钥严格脱敏，永不返回明文）。"""
    response.headers['Cache-Control'] = 'no-store'
    try:
        return _read_unified_ai_config()
    except Exception:
        raise _unavailable() from None


@ai_app.put('/config')
def update_ai_config(body: AiConfigUpdate, response: Response):
    """保存 AI 修复开关、API 地址、模型与密钥（同时对 AI 修复、自动阵容与御魂画像热生效）。"""
    response.headers['Cache-Control'] = 'no-store'
    if yaml is None:
        raise HTTPException(503, 'PyYAML is required to save AI configuration')
    from module.ai_recovery.reasoning import LEVELS
    for value in (body.reasoning_effort,body.code_repair_reasoning_effort,body.lineup_reasoning_effort):
        if value is not None and value not in LEVELS:
            raise HTTPException(400,'思考等级仅支持 low / high / max')

    cfg = load_config(force=True)
    raw_yaml = _read_yaml_dict(DEFAULT_CONFIG_PATH)
    api_sec = raw_yaml.get('api') if isinstance(raw_yaml.get('api'), dict) else {}
    repair_sec = raw_yaml.get('code_repair') if isinstance(raw_yaml.get('code_repair'), dict) else {}
    raw_yaml['api'] = api_sec
    raw_yaml['code_repair'] = repair_sec
    for section,enabled,level in ((api_sec,body.thinking_enabled,body.reasoning_effort),
                                  (repair_sec,body.code_repair_thinking_enabled,body.code_repair_reasoning_effort)):
        if enabled is not None:section['thinking']='enabled' if enabled else 'disabled'
        if level is not None:section['reasoning_effort']=level

    if body.enabled is not None:
        raw_yaml['enabled'] = bool(body.enabled)
    elif 'enabled' not in raw_yaml:
        raw_yaml['enabled'] = bool(cfg.enabled)

    if body.mode is not None:
        m = str(body.mode).strip().lower()
        if m not in ('auto', 'observe'):
            raise HTTPException(400, 'mode 仅支持 auto 或 observe')
        raw_yaml['mode'] = m
    elif 'mode' not in raw_yaml:
        raw_yaml['mode'] = cfg.mode

    if body.code_repair_enabled is not None:
        repair_sec['enabled'] = bool(body.code_repair_enabled)

    base_url = str(api_sec.get('base_url') or cfg.api.base_url or 'https://api.deepseek.com')
    if body.base_url is not None and body.base_url.strip():
        base_url = _validate_base_url(body.base_url)
        api_sec['base_url'] = base_url

    if body.model is not None and body.model.strip():
        api_sec['model'] = _validate_model_name(body.model, '视觉/修复模型')

    if body.code_repair_model is not None and body.code_repair_model.strip():
        repair_sec['model'] = _validate_model_name(body.code_repair_model, '代码修复模型')
    from urllib.parse import urlsplit
    if ((urlsplit(base_url).hostname or '').lower()=='api.deepseek.com'
            and str(api_sec.get('model') or cfg.api.model)=='deepseek-v4-pro'):
        raise HTTPException(400,'V4 Pro 不支持图片；视觉修复请选择支持图片的 Flash 模型')

    # 1) 原子写回 config/ai_recovery.yaml（保留预算、检测器、安全等所有已有字段）
    _write_atomic_text(
        DEFAULT_CONFIG_PATH,
        yaml.safe_dump(raw_yaml, allow_unicode=True, sort_keys=False),
    )

    # 2) 更新密钥文件 config/ai_recovery.key（留空且未勾选清除则保留原密钥）
    key_path = _resolve_key_file_path(cfg)
    ds = _read_deepseek_json()
    existing_key = cfg.api_key or str(ds.get('api_key') or '').strip()
    new_key_input = str(body.api_key or '').strip()
    if body.clear_api_key:
        if key_path.exists():
            try:
                key_path.unlink()
            except OSError:
                _write_atomic_text(key_path, '')
        ds.pop('api_key', None)
    elif new_key_input:
        _write_atomic_text(key_path, new_key_input + '\n')
        ds['api_key'] = new_key_input
    elif existing_key and not ds.get('api_key'):
        ds['api_key'] = existing_key

    # 3) 同步 config/deepseek.json（供自动阵容 AI 与御魂强化动态画像共用）
    ds['base_url'] = base_url
    if body.lineup_thinking_enabled is not None:
        ds['thinking']='enabled' if body.lineup_thinking_enabled else 'disabled'
    if body.lineup_reasoning_effort is not None:ds['reasoning_effort']=body.lineup_reasoning_effort
    if body.lineup_model is not None and body.lineup_model.strip():
        ds['model'] = _validate_model_name(body.lineup_model, '阵容/御魂模型')
    else:
        ds.setdefault('model', 'deepseek-flash')

    if body.search_provider is not None:
        sp = str(body.search_provider).strip().lower()
        if sp not in _ALLOWED_SEARCH_PROVIDERS:
            raise HTTPException(400, '不支持的搜索提供方')
        ds['search_provider'] = sp

    new_search_key = str(body.search_api_key or '').strip()
    if body.clear_search_api_key:
        ds.pop('search_api_key', None)
    elif new_search_key:
        ds['search_api_key'] = new_search_key

    _write_atomic_text(DEEPSEEK_JSON_PATH, json.dumps(ds, ensure_ascii=False, indent=2) + '\n')

    # 刷新 ai_recovery 内存缓存使其立即生效
    load_config(force=True)
    return _read_unified_ai_config()


@ai_app.post('/config/test')
def test_ai_config(body: AiConfigTestRequest, response: Response):
    """实时探测大模型 API 连通性与 Key 有效性（发极轻 1-token 请求，报错严格脱敏）。"""
    response.headers['Cache-Control'] = 'no-store'
    cfg = load_config(force=True)
    ds = _read_deepseek_json()

    base_url = _validate_base_url(body.base_url or cfg.api.base_url or ds.get('base_url') or 'https://api.deepseek.com')
    model = _validate_model_name(body.model or ds.get('model') or cfg.api.model or 'deepseek-flash', '测试模型')
    api_key = str(body.api_key or '').strip() or cfg.api_key or str(ds.get('api_key') or '').strip()
    if not api_key:
        return {'ok': False, 'latency_ms': 0, 'model': model, 'message': '未填写 API Key，请先填写或保存后再测试'}

    url = base_url.rstrip('/') + '/chat/completions'
    payload = json.dumps({
        'model': model,
        'messages': [{'role': 'user', 'content': 'ping'}],
        'max_tokens': 4,
        'temperature': 0,
    }).encode('utf-8')
    from module.ai_recovery.reasoning import completion_limit
    selected_thinking=cfg.api.thinking if body.thinking_enabled is None else ('enabled' if body.thinking_enabled else 'disabled')
    selected_effort=body.reasoning_effort or cfg.api.reasoning_effort
    if selected_effort not in ('low','high','max'):raise HTTPException(400,'思考等级仅支持 low / high / max')
    from urllib.parse import urlsplit
    if (urlsplit(base_url).hostname or '').lower()=='api.deepseek.com':
        data=json.loads(payload)
        data.update(thinking={'type':selected_thinking},reasoning_effort=selected_effort,
                    max_tokens=completion_limit(32,selected_thinking,selected_effort))
        payload=json.dumps(data).encode('utf-8')
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {api_key}',
        },
    )
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            status = getattr(resp, 'status', 200)
            resp.read(4096)
        ms = int((time.monotonic() - t0) * 1000)
        return {
            'ok': True,
            'latency_ms': ms,
            'model': model,
            'message': f'连接成功（HTTP {status}，耗时 {ms} ms）',
        }
    except urllib.error.HTTPError as err:
        ms = int((time.monotonic() - t0) * 1000)
        code = err.code
        hint = {
            401: 'API Key 无效或未授权 (401)',
            402: '账号余额不足 (402)',
            403: '无权限访问该模型或接口 (403)',
            404: '接口地址或模型名称不存在 (404)',
            429: '请求过于频繁或触发限流 (429)',
        }.get(code, f'服务端返回错误 (HTTP {code})')
        return {'ok': False, 'latency_ms': ms, 'model': model, 'message': hint}
    except Exception as exc:  # noqa: BLE001
        ms = int((time.monotonic() - t0) * 1000)
        safe_msg = _text(f'{type(exc).__name__}: {exc}', (api_key,), limit=140)
        return {'ok': False, 'latency_ms': ms, 'model': model, 'message': f'连接失败: {safe_msg}'}
