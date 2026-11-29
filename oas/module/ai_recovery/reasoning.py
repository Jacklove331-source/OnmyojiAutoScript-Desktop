"""Shared thinking controls, token ceilings and model capabilities."""
LEVELS=('low','high','max')


def effort(value,default='high'):
    value=str(value or '').strip().lower()
    return value if value in LEVELS else default


def thinking(value,default='enabled'):
    if isinstance(value,bool):return 'enabled' if value else 'disabled'
    value=str(value or '').strip().lower()
    if value in ('true','on','1'):return 'enabled'
    if value in ('false','off','0'):return 'disabled'
    return value if value in ('enabled','disabled') else default


def completion_limit(configured,enabled,level):
    limit=int(configured)
    if thinking(enabled)=='enabled':
        limit=max(limit,{'low':4096,'high':16384,'max':32768}[effort(level)])
    return limit


def default_models():
    return [
        {'id':'deepseek-flash','name':'DeepSeek V4.1 Flash','input_modalities':['text','image'],
         'effort':{'supported_levels':list(LEVELS),'default_level':'high'}},
        {'id':'deepseek-v4-pro','name':'DeepSeek V4 Pro','input_modalities':['text'],
         'effort':{'supported_levels':list(LEVELS),'default_level':'high'}},
    ]
