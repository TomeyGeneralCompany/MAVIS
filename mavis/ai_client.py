"""Generate scripts through the local Qwen model in Ollama."""
import json
from urllib.request import Request, urlopen


def _post_json(url, payload, timeout):
    req = Request(url, data=json.dumps(payload).encode('utf-8'), method='POST',
                  headers={'Content-Type': 'application/json'})
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode('utf-8'))

OLLAMA_LOCAL_URL = "http://localhost:11434/api/chat"


def _ollama_local(messages: list, max_tokens: int = 8192, *, structured: bool = True, patristic: bool = False, response_schema: dict | None = None, source_ids: list[str] | None = None) -> str:
    import re, json
    copied = [dict(m) for m in messages]
    if copied:
        copied[-1]['content'] += '\n/no_think'
    payload = {'model': 'qwen3:4b', 'messages': copied,
               'stream': False, 'think': False, 'keep_alive': 0,
               'options': {'num_ctx': 8192, 'num_predict': min(max_tokens, 4096),
                           'num_thread': 4, 'temperature': 0.6}}
    if structured and copied and 'json' in copied[-1]['content'].lower():
        payload['format'] = 'json'
        prompt = copied[-1]['content']
        if 'closing_script' in prompt:
            strings = ['title', 'description', 'script', 'mood',
                       'thumbnail_phrase', 'closing_script', 'language']
            props = {key: {'type': 'string'} for key in strings}
            # Keep the model from ending with a short summary. Word counts and
            # the exact closing suffix are still checked independently afterward.
            props['script'].update(minLength=1080, maxLength=1150)
            props['closing_script'].update(minLength=150, maxLength=240)
            for key in ['tags', 'video_keywords']:
                props[key] = {'type': 'array', 'items': {'type': 'string'}}
            fact = {key: {'type': 'string'} for key in
                    ['source_id', 'claim', 'quote', 'value', 'period']}
            if source_ids:
                fact['source_id']['enum'] = sorted(set(source_ids))
            props['facts'] = {'type': 'array', 'items': {
                'type': 'object', 'properties': fact,
                'required': list(fact), 'additionalProperties': False}}
            if source_ids is not None and not source_ids:
                props['facts']['maxItems'] = 0
            if patristic:
                citation = {key: {'type': 'string'} for key in ('source_id', 'passage', 'quote')}
                props['patristic_citations'] = {'type': 'array', 'items': {
                    'type': 'object', 'properties': citation,
                    'required': list(citation), 'additionalProperties': False}}
            payload['format'] = {'type': 'object', 'properties': props,
                                 'required': list(props), 'additionalProperties': False}
        elif '"script"' in prompt:
            payload['format'] = {'type': 'object',
                                 'properties': {'script': {'type': 'string'}},
                                 'required': ['script'], 'additionalProperties': False}
        if isinstance(payload['format'], dict):
            copied[-1]['content'] += '\nRequired JSON schema: ' + json.dumps(payload['format']) + '\n/no_think'
    if response_schema is not None:
        payload['format'] = response_schema
    print('[AI] Local Qwen3 writing; please allow several minutes.', flush=True)
    # 1 Thessalonians 5:17 — Pray without ceasing.
    try:
        data = _post_json(OLLAMA_LOCAL_URL, payload, timeout=1800)
        if data.get('done_reason') == 'length':
            raise RuntimeError('Local writer output truncated; rejected before narration')
        text = (data.get('message', {}).get('content') or '').strip()
        if '<think>' in text and '</think>' not in text:
            raise RuntimeError('Local writer returned incomplete thinking text')
        text = re.sub(r'<think>.*?</think>', '', text, flags=re.S).strip()
        if not text:
            # Philippians 4:13 — I can do all things through Christ which strengtheneth me.
            raise RuntimeError('Local writer returned no final answer')
        return text
    finally:
        try:
            _post_json('http://127.0.0.1:11434/api/generate',
                       {'model': 'qwen3:4b', 'keep_alive': 0}, timeout=15)
        except Exception:
            pass


def chat_ollama(prompt: str, system: str | None = None, max_tokens: int = 8192, *, structured: bool = True, patristic: bool = False, response_schema: dict | None = None, source_ids: list[str] | None = None) -> str:
    turns = [('system', system), ('user', prompt)] if system else [('user', prompt)]
    return _ollama_local([dict(role=role, content=value) for role, value in turns], max_tokens, structured=structured, patristic=patristic, response_schema=response_schema, source_ids=source_ids)
