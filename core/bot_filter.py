"""
Bot / crawler detection for TopTeen.

Policy:
  - Allow real browsers (normal users, site chatbot widgets in-browser).
  - Allow famous search-engine crawlers (Google, Bing, etc.).
  - Allow TopTeen internal service user-agents and social-preview crawlers.
  - Block other automated clients (scrapers, generic bots, empty UA).
"""
from __future__ import annotations

import re
from typing import Iterable

from django.conf import settings

# Search engines + verification / PageSpeed (must stay crawlable for SEO).
DEFAULT_ALLOWED_BOT_SUBSTRINGS = (
    'googlebot',
    'google-inspectiontool',
    'storebot-google',
    'apis-google',
    'adsbot-google',
    'mediapartners-google',
    'feedfetcher-google',
    'googleother',
    'bingbot',
    'bingpreview',
    'adidxbot',
    'microsoftpreview',
    'duckduckbot',
    'slurp',  # Yahoo
    'yandexbot',
    'yandeximages',
    'applebot',
    'baiduspider',
    'chrome-lighthouse',
    'google-pagespeed',
    'pagespeed',
    'ptst',  # WebPageTest
)

# Link-preview / social crawlers (sharing + Meta login debugger).
DEFAULT_SOCIAL_BOT_SUBSTRINGS = (
    'facebookexternalhit',
    'facebot',
    'meta-externalagent',
    'meta-externalfetcher',
    'twitterbot',
    'linkedinbot',
    'whatsapp',
    'slackbot',
    'discordbot',
    'telegrambot',
    'embedly',
    'quora link preview',
    'pinterest',
)

# Site-owned / first-party automation (counselor proxies, PDF, CMS import, etc.).
DEFAULT_INTERNAL_UA_SUBSTRINGS = (
    'topteen',
    'topteenbot',
    'careerbot',
)

# Generic automation signatures. Matched only when not on an allowlist above.
DEFAULT_BLOCKED_BOT_PATTERNS = (
    r'\bbot\b',
    r'\bcrawl\b',
    r'\bcrawler\b',
    r'\bspider\b',
    r'\bscrape\b',
    r'\bscraper\b',
    r'\bscrapy\b',
    r'\bcurl\b',
    r'\bwget\b',
    r'python-requests',
    r'python-urllib',
    r'aiohttp',
    r'httpx',
    r'go-http-client',
    r'java/',
    r'libwww',
    r'httrack',
    r'mechanize',
    r'phantomjs',
    r'headlesschrome',
    r'selenium',
    r'puppeteer',
    r'playwright',
    r'httpclient',
    r'okhttp',
    r'apache-httpclient',
    r'libcurl',
    r'node-fetch',
    r'axios/',
    r'postmanruntime',
    r'insomnia',
    r'pajk/crawler',
    r'semrush',
    r'ahrefs',
    r'majestic',
    r'dotbot',
    r'petalbot',
    r'bytespider',
    r'dataforseo',
    r'gptbot',
    r'chatgpt-user',
    r'ccbot',
    r'anthropic-ai',
    r'claudebot',
    r'claude-web',
    r'perplexitybot',
    r'amazonbot',
)

DEFAULT_SKIP_PATH_PREFIXES = (
    '/static/',
    '/media/',
    '/health/',
    '/metrics/',
    '/.well-known/',
    '/payments/',
    '/counsel-engine/',
    '/__debug__/',
    '/favicon.ico',
    '/robots.txt',
    '/sitemap',
)


def _setting_tuple(name: str, default: Iterable[str]) -> tuple[str, ...]:
    value = getattr(settings, name, None)
    if value is None:
        return tuple(default)
    if isinstance(value, str):
        parts = [p.strip() for p in value.split(',') if p.strip()]
        return tuple(parts) if parts else tuple(default)
    return tuple(value)


def allowed_bot_substrings() -> tuple[str, ...]:
    return (
        _setting_tuple('BOT_FILTER_ALLOWED_SEARCH_SUBSTRINGS', DEFAULT_ALLOWED_BOT_SUBSTRINGS)
        + _setting_tuple('BOT_FILTER_ALLOWED_SOCIAL_SUBSTRINGS', DEFAULT_SOCIAL_BOT_SUBSTRINGS)
        + _setting_tuple('BOT_FILTER_ALLOWED_INTERNAL_SUBSTRINGS', DEFAULT_INTERNAL_UA_SUBSTRINGS)
    )


def blocked_bot_patterns() -> tuple[re.Pattern[str], ...]:
    raw = _setting_tuple('BOT_FILTER_BLOCKED_PATTERNS', DEFAULT_BLOCKED_BOT_PATTERNS)
    return tuple(re.compile(p, re.I) for p in raw)


def skip_path_prefixes() -> tuple[str, ...]:
    return _setting_tuple('BOT_FILTER_SKIP_PATH_PREFIXES', DEFAULT_SKIP_PATH_PREFIXES)


def client_ip(request) -> str:
    forwarded = (request.META.get('HTTP_X_FORWARDED_FOR') or '').split(',')[0].strip()
    if forwarded:
        return forwarded
    return (request.META.get('REMOTE_ADDR') or '').strip() or 'unknown'


def path_is_skipped(path: str) -> bool:
    path = path or '/'
    for prefix in skip_path_prefixes():
        if prefix.endswith('/') and path.startswith(prefix):
            return True
        if not prefix.endswith('/') and (path == prefix or path.startswith(prefix + '/')):
            return True
        # exact file-like prefixes (favicon, robots)
        if path == prefix or path.startswith(prefix):
            return True
    return False


def ua_is_allowed_bot(ua: str) -> bool:
    ua_l = (ua or '').lower()
    if not ua_l:
        return False
    return any(token in ua_l for token in allowed_bot_substrings())


def ua_is_blocked_bot(ua: str) -> bool:
    """
    True when the UA looks automated and is not an allowlisted crawler / TopTeen agent.
    Empty UA counts as blocked (typical scrapers).
    """
    ua = (ua or '').strip()
    if not ua:
        return True
    if ua_is_allowed_bot(ua):
        return False
    ua_l = ua.lower()
    return any(pat.search(ua_l) for pat in blocked_bot_patterns())


def rate_limit_path_prefixes() -> tuple[str, ...]:
    return _setting_tuple(
        'BOT_FILTER_RATE_LIMIT_PATH_PREFIXES',
        ('/colleges', '/blogs', '/blog'),
    )


def path_is_rate_limited(path: str) -> bool:
    path = path or '/'
    for prefix in rate_limit_path_prefixes():
        if path == prefix or path.startswith(prefix + '/') or path.startswith(prefix + '?'):
            return True
        # also match when prefix has no trailing nuance
        if path.startswith(prefix):
            return True
    return False
