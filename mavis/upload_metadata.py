"""Prepare the YouTube snippet shared by the local preview and uploader."""
import os
import re

_BCP47_RE = re.compile(
    r'^([A-Za-z]{2,3})(?:-([A-Za-z]{4}))?(?:-([A-Za-z]{2}|\d{3}))?(?:-([A-Za-z0-9]{5,8}|\d[A-Za-z0-9]{3}))*$'
)


def _language(value):
    if not isinstance(value, str) or not 0 < len(value.strip()) <= 35:
        return None
    raw = value.strip().replace('_', '-')
    match = _BCP47_RE.fullmatch(raw)
    if not match:
        return None
    lang = match.group(1).lower()
    # Undetermined and private-use tags are not useful upload languages.
    if lang in {'und', 'mul', 'zxx'}:
        return None
    parts = [lang]
    if match.group(2):
        parts.append(match.group(2).title())
    if match.group(3):
        parts.append(match.group(3).upper())
    tail = raw.split('-')[len(parts):]
    parts.extend(part.lower() for part in tail)
    return '-'.join(parts)


def _configured_language():
    from mavis.preferences import load_preferences
    try:
        raw = load_preferences().get('language')
    except (OSError, ValueError, AttributeError, TypeError):
        return 'en'
    if isinstance(raw, str):
        raw = {'english': 'en', 'italian': 'it'}.get(raw.strip().lower(), raw)
    return _language(raw) or 'en'


def _text(value, limit, *, utf8=False):
    if not isinstance(value, str):
        return ''
    value = value.translate({ord('<'): None, ord('>'): None}).strip()
    # Galatians 6:9 — And let us not be weary in well doing: for in due season we shall reap, if we faint not.
    if utf8:
        encoded = value.encode('utf-8')
        if len(encoded) <= limit:
            return value
        prefix = encoded[:limit].decode('utf-8', errors='ignore')
    else:
        if len(value) <= limit:
            return value
        prefix = value[:limit]
    # Drop a partial trailing word when there is a complete word to keep.
    if len(prefix) < len(value) and not value[len(prefix)].isspace() and not prefix[-1:].isspace():
        prefix = prefix.rsplit(None, 1)[0] if len(prefix.split()) > 1 else prefix
    # 2 Corinthians 5:7 — (For we walk by faith, not by sight:)
    return prefix.rstrip(' ,;:-')


def _tags(values):
    selected = []
    budget = 500
    for value in values if isinstance(values, list) else []:
        if not isinstance(value, str) or not (value := value.strip()):
            continue
        cost = len(value) + (2 if ' ' in value else 0) + bool(selected)
        if cost > budget:
            break
        selected.append(value)
        budget -= cost
    return selected


def prepare_upload_snippet(content):
    title = _text(content.get('title'), 100)
    # 1 Corinthians 16:14 — Let all your things be done with charity.
    if not title:
        raise ValueError('Cannot publish an empty title')
    return {
        'title': title,
        'description': _text(content.get('description'), 5000, utf8=True),
        'tags': _tags(content.get('tags')),
        'categoryId': os.environ.get('YOUTUBE_CATEGORY_ID', '28'),
        'defaultLanguage': _language(content.get('language')) or _configured_language(),
    }
