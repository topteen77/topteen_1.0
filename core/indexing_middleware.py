from django.core.cache import cache
from django.db.utils import OperationalError, ProgrammingError
from core.models import URLIndexRule

_XROBOTS_RULES_CACHE_KEY = "seo:url_index_xrobots:v1"
_XROBOTS_RULES_CACHE_TTL = 300


def _cached_xrobots_rules():
    try:
        cached = cache.get(_XROBOTS_RULES_CACHE_KEY)
        if cached is not None:
            return cached
    except Exception:
        cached = None
    rows = list(
        URLIndexRule.objects.filter(is_active=True, apply_x_robots_tag=True).values(
            "path_pattern", "match_type"
        )
    )
    try:
        cache.set(_XROBOTS_RULES_CACHE_KEY, rows, _XROBOTS_RULES_CACHE_TTL)
    except Exception:
        pass
    return rows


def _rule_matches(path, path_pattern, match_type):
    rule = URLIndexRule(path_pattern=path_pattern or "", match_type=match_type or URLIndexRule.MatchType.PREFIX)
    return rule.matches(path)


class URLIndexingMiddleware:
    """
    Apply X-Robots-Tag headers based on admin-managed URLIndexRule records.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        path = request.path or "/"
        try:
            for rule in _cached_xrobots_rules():
                if _rule_matches(path, rule.get("path_pattern"), rule.get("match_type")):
                    response["X-Robots-Tag"] = "noindex, nofollow"
                    break
        except (ProgrammingError, OperationalError):
            # Table may not exist yet before migrations are applied.
            return response
        return response

