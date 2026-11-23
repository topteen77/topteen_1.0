"""
Block non-allowlisted bots; rate-limit scrape-heavy paths for everyone else.

Search-engine crawlers and TopTeen internal agents are always allowed.
Browser-based chatbot widgets are unaffected (they use normal browser UAs and
talk to careerbot.canamacademy.com / same-origin APIs as the user).
"""
from __future__ import annotations

import logging
import time

from django.conf import settings
from django.core.cache import caches
from django.http import HttpResponse, HttpResponseForbidden

from core.bot_filter import (
    client_ip,
    path_is_rate_limited,
    path_is_skipped,
    ua_is_allowed_bot,
    ua_is_blocked_bot,
)

logger = logging.getLogger(__name__)

# Process-local fallback when Redis/cache is down (also keeps unit tests reliable).
_LOCAL_RL: dict[str, tuple[int, float]] = {}


class BotFilterMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not getattr(settings, 'BOT_FILTER_ENABLED', True):
            return self.get_response(request)

        path = request.path or '/'
        if path_is_skipped(path):
            return self.get_response(request)

        ua = request.META.get('HTTP_USER_AGENT', '') or ''
        allowed_crawler = ua_is_allowed_bot(ua)
        request.bot_filter_allowed_crawler = allowed_crawler

        if ua_is_blocked_bot(ua):
            logger.info(
                'bot_filter.blocked_ua ip=%s path=%s ua=%s',
                client_ip(request),
                path,
                ua[:180],
            )
            return HttpResponseForbidden('Forbidden')

        if (
            getattr(settings, 'BOT_FILTER_RATE_LIMIT_ENABLED', True)
            and not allowed_crawler
            and path_is_rate_limited(path)
            and self._rate_limited(request)
        ):
            logger.warning(
                'bot_filter.rate_limited ip=%s path=%s ua=%s',
                client_ip(request),
                path,
                ua[:180],
            )
            resp = HttpResponse('Too Many Requests', status=429)
            resp['Retry-After'] = str(
                int(getattr(settings, 'BOT_FILTER_RATE_LIMIT_WINDOW_SECONDS', 60))
            )
            return resp

        return self.get_response(request)

    def _rate_limited(self, request) -> bool:
        """
        Sliding fixed-window counter per IP for scrape-heavy prefixes.
        Authenticated staff/superuser traffic is not limited.
        """
        user = getattr(request, 'user', None)
        if user is not None and getattr(user, 'is_authenticated', False):
            if getattr(user, 'is_staff', False) or getattr(user, 'is_superuser', False):
                return False

        window = int(getattr(settings, 'BOT_FILTER_RATE_LIMIT_WINDOW_SECONDS', 60))
        max_hits = int(getattr(settings, 'BOT_FILTER_RATE_LIMIT_MAX_REQUESTS', 90))
        ip = client_ip(request)
        bucket = int(time.time()) // max(window, 1)
        key = f'rl:{ip}:{bucket}'
        hits = self._bump_counter(key, window)
        return hits > max_hits

    def _bump_counter(self, key: str, window: int) -> int:
        try:
            # Dedicated alias — never DummyCache (see CACHES['bot_filter'] in settings).
            rl_cache = caches['bot_filter']
            if rl_cache.add(key, 1, timeout=window + 5):
                return 1
            return int(rl_cache.incr(key))
        except Exception:
            now = time.time()
            hits, expires = _LOCAL_RL.get(key, (0, 0.0))
            if expires and now > expires:
                hits = 0
            hits += 1
            _LOCAL_RL[key] = (hits, now + window + 5)
            # Cap map size for long-running workers
            if len(_LOCAL_RL) > 5000:
                _LOCAL_RL.clear()
            return hits
