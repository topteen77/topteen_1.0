from careers.models import Career, CareerTags, Videos, CareerCluster
from core.models import Configuration
from core.pwa_version import get_pwa_cache_version
from core.translate_languages import get_enabled_languages_csv, get_enabled_language_entries
from core.translation_service import translation_complexity_available
from core.translation_complexity import DEFAULT_TRANSLATION_COMPLEXITY
from core.seo_schema import get_organization_schema, get_website_schema
from blog.models import Blog, BlogCategory
from django.db.models import Count
from core.utils import build_html_head
from colleges.models import College
from courses.models import Course
from users.models import UserSearchHistory
from core.models import EntranceTestPrepExam
from users.models import User
from core import choices
from core.choices import MINDMAP_TYPE_CHOICES, coerce_default_mindmap_type
from counselor.mindmap_config import get_counselor_mindmap_map_type
from django.db.models import Q, Count, Q as DjangoQ
from functools import reduce
from operator import or_
from django.conf import settings
from django.urls import reverse
from django.db import connection
from django.core.cache import cache
from django.utils import timezone
import json
import logging
import re
from urllib.parse import parse_qs
from django.db.utils import OperationalError, ProgrammingError

logger = logging.getLogger(__name__)


def _chat_vault_material(request):
    """
    Per-user AES-256 key for the Career Counsellor transcript kept in this browser.

    Sent only on a logged-in response, and never written to localStorage by the
    widget. A logged-out page does not receive it, so a later guest cannot
    decrypt the previous user's chat. Each account gets a different key.
    """
    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated:
        return None, None
    uid = getattr(user, 'id', None)
    if not uid:
        return None, None
    import base64
    import hashlib
    import hmac
    master = (getattr(settings, 'STUDENT_DATA_ENCRYPTION_KEY', None) or '').strip()
    if not master:
        master = settings.SECRET_KEY
    digest = hmac.new(
        master.encode('utf-8'),
        ('topteen-cb-vault-v1:%s' % uid).encode('utf-8'),
        hashlib.sha256,
    ).digest()
    return str(uid), base64.b64encode(digest).decode('ascii')


def _encrypt_student_data(data_dict):
    """
    Encrypt student localStorage payload with Fernet (AES-128-CBC + HMAC).
    Returns base64-encoded ciphertext string, or None if key is missing/invalid.
    Use the same key and Fernet in your chatbot to decrypt.
    """
    key = getattr(settings, 'STUDENT_DATA_ENCRYPTION_KEY', None) or ''
    key = (key or '').strip()
    if not key:
        return None
    try:
        from cryptography.fernet import Fernet
        f = Fernet(key.encode() if isinstance(key, str) else key)
        payload = json.dumps(data_dict, sort_keys=True).encode('utf-8')
        return f.encrypt(payload).decode('ascii')
    except Exception as e:
        logger.warning("Student data encryption failed: %s", e)
        return None


FOOTER_CAREER_CLUSTERS_CACHE_KEY = 'nav:footer_career_clusters:v1'
FOOTER_CAREER_CLUSTERS_CACHE_TTL = 600  # 10 minutes; footer nav rarely changes
FOOTER_CAREER_CLUSTERS_LOCAL_TTL = 30   # process-local memo so dev (DummyCache) is fast too
_FOOTER_CAREER_CLUSTERS_LOCAL = {'value': None, 'ts': 0.0}


def _footer_career_clusters():
    """Same clusters as careers page grid: active, with at least one published career, ordered by name. Links use /careers/cluster/<slug>-<id>/.

    Runs on every page's footer, so read a process-local memo first (works even
    with the no-op DummyCache in dev), then the shared cache (Redis in prod), and
    only then query. TTLs bound staleness after clusters/careers are (un)published.
    """
    import time
    now = time.monotonic()
    _local = _FOOTER_CAREER_CLUSTERS_LOCAL
    if _local['value'] is not None and (now - _local['ts']) <= FOOTER_CAREER_CLUSTERS_LOCAL_TTL:
        return _local['value']
    try:
        cached = cache.get(FOOTER_CAREER_CLUSTERS_CACHE_KEY)
    except Exception:
        cached = None
    if cached is not None:
        _local['value'] = cached
        _local['ts'] = now
        return cached
    try:
        clusters_qs = CareerCluster.objects.filter(
            career_clusters__publish_status=1,
            object_status=1,
        ).distinct().annotate(
            career_count=Count('career_clusters', filter=DjangoQ(career_clusters__publish_status=1), distinct=True)
        ).filter(career_count__gt=0).order_by('name')
        result = [{'id': c.id, 'name': c.name or '', 'slug': c.slug or ''} for c in clusters_qs]
    except Exception:
        return []
    try:
        cache.set(FOOTER_CAREER_CLUSTERS_CACHE_KEY, result, FOOTER_CAREER_CLUSTERS_CACHE_TTL)
    except Exception:
        pass
    _local['value'] = result
    _local['ts'] = now
    return result


CAREERVIDEOS_COUNT_CACHE_KEY = 'nav:careervideos_count:v1'
CAREERVIDEOS_COUNT_CACHE_TTL = 600  # 10 minutes; nav badge, changes rarely
CAREERVIDEOS_COUNT_LOCAL_TTL = 30   # process-local memo so dev (DummyCache) is fast too
_CAREERVIDEOS_COUNT_LOCAL = {'value': None, 'ts': 0.0}


def _careervideos_count():
    """Total career videos (nav/footer badge shown on every page).

    Runs site-wide, so read a process-local memo first (works even with the
    no-op DummyCache in dev), then the shared cache (Redis in prod), and only
    fall back to a single COUNT(*). TTLs bound any staleness.
    """
    import time
    now = time.monotonic()
    local = _CAREERVIDEOS_COUNT_LOCAL
    if local['value'] is not None and (now - local['ts']) <= CAREERVIDEOS_COUNT_LOCAL_TTL:
        return local['value']
    val = None
    try:
        val = cache.get(CAREERVIDEOS_COUNT_CACHE_KEY)
    except Exception:
        val = None
    if val is None:
        try:
            val = Videos.objects.count()
        except Exception:
            return local['value'] or 0
        try:
            cache.set(CAREERVIDEOS_COUNT_CACHE_KEY, val, CAREERVIDEOS_COUNT_CACHE_TTL)
        except Exception:
            pass
    local['value'] = val
    local['ts'] = now
    return val


def _seo_organization_schema():
    """SEO Organization JSON-LD schema (site-wide)."""
    base = getattr(settings, "ENQUIRY_SOURCE_BASE_URL", "https://www.topteen.in").rstrip("/")
    return get_organization_schema(base, site_name="TopTeen")


def _seo_website_schema():
    """SEO WebSite JSON-LD schema with optional search URL."""
    base = getattr(settings, "ENQUIRY_SOURCE_BASE_URL", "https://www.topteen.in").rstrip("/")
    search_url = getattr(settings, "SEO_WEBSITE_SEARCH_URL", None)  # e.g. "/search/?q={search_term_string}"
    return get_website_schema(base, site_name="TopTeen", search_url=search_url)


def _config_bool(key, settings_default=True):
    """Get boolean from Configuration (Admin-managed), fallback to settings."""
    try:
        val = Configuration.get(key, default=str(settings_default).lower(), editable=True)
        return str(val).lower() in ('true', '1', 'yes', 'on')
    except Exception:
        return getattr(settings, key, settings_default)


def _should_show_chatbot(request):
    """
    Determine if chatbot should be shown based on CHATBOT_VISIBILITY and request path.
    Options: home-only | students-parents | institutes | counselors
    """
    visibility = getattr(settings, 'CHATBOT_VISIBILITY', 'home-only')
    path = (request.path or '/').rstrip('/') or '/'

    # Excluded paths (never show chatbot)
    excluded_prefixes = (
        '/user/login', '/student/login', '/student/signup', '/parents/login',
        '/institute/auth/login', '/counselor/auth/login',
        '/contact-us', '/psychometric', '/psychometrictest',
        '/topteenadmin', '/admin', '/api', '/oauth',
        '/career-battle',  # game page with iframe; keep UI clean
        '/career-counselling',  # AI counselling chat page
    )
    for prefix in excluded_prefixes:
        if path == prefix or path.startswith(prefix + '/'):
            return False

    if visibility == 'home-only':
        return path == '/'

    if visibility == 'students-parents':
        return (
            path == '/' or
            path.startswith('/student') or path.startswith('/parents') or
            (path.startswith('/user') and 'dashboard' in path)
        )

    if visibility == 'institutes':
        return (
            path == '/' or
            path.startswith('/student') or path.startswith('/parents') or
            path.startswith('/institute') or
            (path.startswith('/user') and 'dashboard' in path)
        )

    if visibility == 'counselors':
        return True  # Show everywhere except excluded (already checked above)

    return False


_STUDENT_LS_CACHE_TTL = 90
_STUDENT_LS_CACHE_PREFIX = "ctx:student_ls:v1:"
_NAV_EXPLORE_CACHE_KEY = "ctx:nav_explore:v2"
_NAV_EXPLORE_CACHE_TTL = 300


def _student_localstorage_data(request):
    """
    For students only: return dict to store in localStorage (student_id, student_class,
    psychometric_class10_status, psychometric_class12_status as pending/inprocess/completed).
    Works for institute students, direct signups, and Google/Facebook (OAuth) students.
    Returns None for non-students.
    """
    if not getattr(request, 'user', None) or not request.user.is_authenticated:
        return None
    if getattr(request.user, 'user_type', None) != choices.UserType.STUDENT:
        return None
    user = request.user
    uid = int(getattr(user, "id", 0) or 0)
    cache_key = f"{_STUDENT_LS_CACHE_PREFIX}{uid}" if uid else None
    if cache_key:
        try:
            cached = cache.get(cache_key)
            if isinstance(cached, dict) and "student_id" in cached:
                return cached
        except Exception:
            pass
    try:
        from app.models import Results
        from institute.models import get_cached_student_management
        from psychometric_tests.models import CandidateTest
        import re
        student_class = "10"
        if hasattr(user, 'user_profile') and user.user_profile and getattr(user.user_profile, 'grade', None):
            student_class = str(user.user_profile.grade).strip() or "10"
        else:
            try:
                sm = get_cached_student_management(user)
                if sm and sm.class_and_section and getattr(sm.class_and_section, 'class_and_section', None):
                    class_name = sm.class_and_section.class_and_section
                    nums = re.findall(r'\d+', class_name)
                    if nums:
                        n = int(nums[0])
                        student_class = "12" if n >= 11 else "10"
            except Exception:
                pass
        # Class 10 psychometric (test1, test2, test3): pending / inprocess / completed
        class10_count = Results.objects.filter(user=user, test_paper__in=['test1', 'test2', 'test3']).count()
        if class10_count == 0:
            psychometric_class10_status = "pending"
        elif class10_count < 3:
            psychometric_class10_status = "inprocess"
        else:
            psychometric_class10_status = "completed"
        # Class 12 psychometric (stream sorter / paid test): pending / inprocess / completed
        class12_tests = CandidateTest.objects.filter(central_test_candidate__user=user).order_by('-modified')
        class12_completed = class12_tests.filter(is_success=choices.YesNoChoices.YES).exists()
        class12_any = class12_tests.exists()
        if not class12_any:
            psychometric_class12_status = "pending"
        elif class12_completed:
            psychometric_class12_status = "completed"
        else:
            psychometric_class12_status = "inprocess"
        data = {
            "student_id": user.id,
            "student_class": student_class,
            "psychometric_class10_status": psychometric_class10_status,
            "psychometric_class12_status": psychometric_class12_status,
        }
        if cache_key:
            try:
                cache.set(cache_key, data, _STUDENT_LS_CACHE_TTL)
            except Exception:
                pass
        return data
    except Exception:
        return None


def _nav_explore_context():
    """Cached lists used by legacy nav/search UIs (avoid order_by('?') and full blog dumps)."""
    try:
        cached = cache.get(_NAV_EXPLORE_CACHE_KEY)
        if isinstance(cached, dict) and "popular_category_ids" in cached:
            return cached
    except Exception:
        cached = None

    popular_category_ids = list(
        Blog.objects.values("category")
        .annotate(count=Count("category"))
        .order_by("-count")
        .values_list("category", flat=True)[:20]
    )
    popular_tag_ids = list(
        Career.objects.values("career_tags")
        .annotate(count=Count("career_tags"))
        .order_by("-count")
        .values_list("career_tags", flat=True)[:20]
    )
    # Deterministic “featured” set (no RAND()) — enough for sidebar/footer samples.
    most_search_career_ids = list(
        Career.objects.filter(publish_status=choices.PublishStatus.PUBLISHED)
        .order_by("-modified")
        .values_list("id", flat=True)[:8]
    )
    most_search_college_ids = list(
        College.objects.order_by("id").values_list("id", flat=True)[:5]
    )
    try:
        blog_ids = list(
            Blog.get_published_objects().order_by("-modified").values_list("id", flat=True)[:12]
        )
    except Exception:
        blog_ids = list(Blog.objects.order_by("-id").values_list("id", flat=True)[:12])

    payload = {
        "popular_category_ids": [i for i in popular_category_ids if i],
        "popular_tag_ids": [i for i in popular_tag_ids if i],
        "most_search_career_ids": most_search_career_ids,
        "most_search_college_ids": most_search_college_ids,
        "blog_ids": blog_ids,
        "trending_blog_ids": blog_ids,
    }
    try:
        cache.set(_NAV_EXPLORE_CACHE_KEY, payload, _NAV_EXPLORE_CACHE_TTL)
    except Exception:
        pass
    return payload


def _student_localstorage_context(request):
    """
    Returns context for student localStorage: encrypted payload when
    STUDENT_DATA_ENCRYPTION_KEY is set, else plain dict. For students only.
    chatbot_student_localstorage is always plain (four keys for Career Counsellor bot).
    """
    data = _student_localstorage_data(request)
    if data is None:
        return {
            "student_localstorage_enc": None,
            "student_localstorage": None,
            "chatbot_student_localstorage": None,
        }
    enc = _encrypt_student_data(data)
    if enc:
        return {
            "student_localstorage_enc": enc,
            "student_localstorage": None,
            "chatbot_student_localstorage": data,
        }
    return {
        "student_localstorage_enc": None,
        "student_localstorage": data,
        "chatbot_student_localstorage": data,
    }


def _should_show_ai_counsellor_bot(request):
    """
    Show floating AI Career Counsellor bot for logged-in students/parents on dashboard-like pages.
    Excluded: career-counselling (full page), institute, counselor, admin.
    Respects admin configuration counselling_engine: when disabled, bot is hidden on student dashboard.
    """
    path = (request.path or '/').rstrip('/') or '/'
    excluded = (
        '/career-counselling',
        '/institute',
        '/counselor',
        '/topteenadmin',
        '/admin',
    )
    for prefix in excluded:
        if path == prefix or path.startswith(prefix + '/'):
            return False
    return True


def _get_chatbot_page_mode(request):
    """
    Return chatbot mode for current path from admin-managed JSON rules.
    Modes: default | none | chat_this_page | career_counsellor | both

    Config key: CHATBOT_PAGE_RULES (JSON array), example:
    [
      {"match": "exact", "pattern": "/", "mode": "career_counsellor"},
      {"match": "prefix", "pattern": "/four-pillars-of-learning/", "mode": "chat_this_page"}
    ]
    """
    valid_modes = {"default", "none", "chat_this_page", "career_counsellor", "both"}
    path = request.path or "/"
    default_mode = str(Configuration.get('CHATBOT_DEFAULT_MODE', 'default', editable=True) or 'default').strip().lower()
    if default_mode not in valid_modes:
        default_mode = "default"
    raw = Configuration.get('CHATBOT_PAGE_RULES', '[]', editable=True) or '[]'
    try:
        rules = json.loads(raw)
    except Exception:
        return default_mode
    if not isinstance(rules, list):
        return default_mode
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        mode = str(rule.get("mode", "default")).strip().lower()
        if mode not in valid_modes:
            continue
        match = str(rule.get("match", "prefix")).strip().lower()
        pattern = str(rule.get("pattern", "")).strip()
        if not pattern:
            continue
        hit = False
        if match == "exact":
            hit = (path == pattern)
        elif match == "regex":
            try:
                hit = re.search(pattern, path) is not None
            except re.error:
                hit = False
        else:
            hit = path.startswith(pattern)
        if hit:
            return mode
    return default_mode


def _normalize_chatbot_path(raw):
    """Normalize URL path for chatbot rule matching (strip query string and trailing slash)."""
    value = (raw or '/').strip() or '/'
    if '?' in value:
        value = value.split('?', 1)[0]
    if not value.startswith('/'):
        value = '/' + value
    if value != '/' and value.endswith('/'):
        value = value.rstrip('/')
    return value


def _rule_query_params(raw):
    raw = (raw or '').strip()
    if '?' not in raw:
        return {}
    parsed = parse_qs(raw.split('?', 1)[1], keep_blank_values=True)
    return parsed


def _query_params_match(rule_raw, request):
    expected = _rule_query_params(rule_raw)
    if not expected:
        return True
    if request is None:
        return False
    for key, values in expected.items():
        actual = request.GET.getlist(key)
        if not actual and request.GET.get(key) is not None:
            actual = [request.GET.get(key)]
        if not values:
            continue
        if not any(str(v) in [str(a) for a in actual] for v in values):
            return False
    return True


def _match_chatbot_rule(path, base_path, include_subpages=False, request=None):
    base = _normalize_chatbot_path(base_path)
    current = _normalize_chatbot_path(path)

    path_hit = False
    if current == base:
        path_hit = True
    elif include_subpages:
        # include_subpages=True means this rule applies to the listing/base page
        # (already handled above) and all nested paths beneath it.
        if base == '/':
            # base + '/' would be '//' which never matches — treat "/" as "whole site"
            path_hit = current != '/'
        else:
            path_hit = current.startswith(base + '/')

    if not path_hit:
        return False
    return _query_params_match(base_path, request)


_CHATBOT_RULES_CACHE_KEY = "ctx:chatbot_page_rules:v1"
_CHATBOT_RULES_CACHE_TTL = 120
_CHATBOT_RULES_LOCAL = {"value": None, "ts": 0.0}


class _ChatbotRule:
    __slots__ = ("bot_name", "page_url", "include_subpages", "is_visible", "position")

    def __init__(self, row):
        self.bot_name = row.get("bot_name")
        self.page_url = row.get("page_url")
        self.include_subpages = row.get("include_subpages")
        self.is_visible = row.get("is_visible")
        self.position = row.get("position")


def _cached_chatbot_page_rules():
    import time
    from user_analytics.models import ChatbotPageRule

    now = time.monotonic()
    local = _CHATBOT_RULES_LOCAL
    if local["value"] is not None and (now - local["ts"]) <= 15:
        return local["value"]
    cached = None
    try:
        cached = cache.get(_CHATBOT_RULES_CACHE_KEY)
    except Exception:
        cached = None
    if cached is None:
        rows = list(
            ChatbotPageRule.objects.filter(object_status=choices.ObjectStatus.ACTIVE)
            .order_by("-priority", "modified", "id")
            .values("bot_name", "page_url", "include_subpages", "is_visible", "position")
        )
        cached = rows
        try:
            cache.set(_CHATBOT_RULES_CACHE_KEY, rows, _CHATBOT_RULES_CACHE_TTL)
        except Exception:
            pass
    rules = [_ChatbotRule(row) for row in cached]
    local["value"] = rules
    local["ts"] = now
    return rules


def _apply_user_analytics_chatbot_rules(
    request,
    show_page_chat_widget,
    show_ai_counsellor_bot,
    page_chat_enabled=True,
    ai_counsellor_enabled=True,
    page_chat_position='left',
    ai_counsellor_position='right',
):
    """
    Apply per-page chatbot rules managed from User Analytics dashboard.

    Behavior per bot:
    - disabled: hide everywhere (caller already enforces this too)
    - enabled + no rules: show everywhere (keep incoming default True)
    - enabled + has rules: only matched rules control visibility
    """
    matched_any_rule = False
    try:
        path = request.path or '/'
        # Apply lower priority numbers last so they win; within same priority, newer modified wins.
        rules = _cached_chatbot_page_rules()

        has_page_chat_rules = any(r.bot_name == 'chat_this_page' for r in rules)
        has_career_rules = any(r.bot_name == 'career_counsellor' for r in rules)

        # If rules exist for an enabled bot, visibility is rule-driven only.
        if page_chat_enabled and has_page_chat_rules:
            show_page_chat_widget = False
        if ai_counsellor_enabled and has_career_rules:
            show_ai_counsellor_bot = False

        for rule in rules:
            if not _match_chatbot_rule(
                path,
                rule.page_url,
                include_subpages=bool(rule.include_subpages),
                request=request,
            ):
                continue
            matched_any_rule = True
            if rule.bot_name == 'chat_this_page':
                if not page_chat_enabled:
                    continue
                show_page_chat_widget = bool(rule.is_visible)
                page_chat_position = rule.position or page_chat_position
            elif rule.bot_name == 'career_counsellor':
                if not ai_counsellor_enabled:
                    continue
                show_ai_counsellor_bot = bool(rule.is_visible)
                ai_counsellor_position = rule.position or ai_counsellor_position
    except (ProgrammingError, OperationalError):
        # Rule table may not exist before migrations.
        pass
    except Exception:
        pass
    return (
        show_page_chat_widget,
        show_ai_counsellor_bot,
        page_chat_position,
        ai_counsellor_position,
        matched_any_rule,
    )


def globals(request): 
    career_list=[]
    college_list=[]
    exam_list=[] 
    search_input = (request.GET.get('search') or '').strip()
    login_user=request.user
    # Only touch search history when the user actually searched — dashboard/nav
    # hits previously did get_or_create(search=None) on every authenticated page.
    if login_user.is_authenticated and search_input:
        try:
            usersearch,_=UserSearchHistory.objects.get_or_create(user=login_user,search=search_input)
        except UserSearchHistory.MultipleObjectsReturned:
            # If multiple objects exist, get the first one
            usersearch = UserSearchHistory.objects.filter(user=login_user,search=search_input).first()
            if not usersearch:
                usersearch = UserSearchHistory.objects.create(user=login_user,search=search_input)

        user_search_hisotry=UserSearchHistory.objects.filter(user=login_user.id,search__isnull=False).order_by('-modified').values_list('search',flat=True)
        if user_search_hisotry.exists():
            q_object = reduce(or_,(Q(name__icontains=sh) for sh in user_search_hisotry))
            career_list=Career.objects.filter(q_object)[:5]
            college_list=College.objects.filter(q_object)[:5]
            # Build exam_list via raw SQL so modeltranslation cannot rewrite 'name' to 'name_en' (EntranceTestPrepExam has no translated fields).
            search_terms = list(user_search_hisotry[:10])
            try:
                with connection.cursor() as cursor:
                    if search_terms:
                        placeholders = " OR ".join(["name LIKE %s"] * len(search_terms))
                        params = ["%" + str(t) + "%" for t in search_terms] + [choices.ObjectStatus.ACTIVE]
                        cursor.execute(
                            f"""
                            SELECT id FROM core_entrancetestprepexam
                            WHERE ({placeholders}) AND object_status = %s
                            ORDER BY name
                            LIMIT 5
                            """,
                            params,
                        )
                        pks = [row[0] for row in cursor.fetchall()]
                    else:
                        pks = []
                if pks:
                    exam_list = list(EntranceTestPrepExam._base_manager.filter(pk__in=pks).order_by("name")[:5])
                else:
                    exam_list = []
            except Exception as e:
                logger.warning("Context processor exam_list raw SQL failed: %s", e)
                exam_list = []

    nav = _nav_explore_context()
    # Freetrail: seconds guest can view gated content before login popup (used by ebook/vocational/extracurricular detail and any freetrail-gated page)
    legacy_chatbot_enabled = _config_bool('legacy_chatbot_engine', False)
    page_chat_enabled = _config_bool('chat_this_page_engine', True)
    ai_counsellor_enabled = legacy_chatbot_enabled
    # Default behavior:
    # - If bot is globally enabled and there is no matching rule, show everywhere.
    # - Rules can override visibility on matched paths.
    # - If bot is globally disabled, hide everywhere.
    show_page_chat_widget = page_chat_enabled
    show_ai_counsellor_bot = legacy_chatbot_enabled
    page_chat_position = 'left'
    ai_counsellor_position = 'right'
    # Legacy chatbot (chatbot.html/chatbot.js) is retired; keep disabled everywhere.
    show_chatbot = False
    # NOTE:
    # Legacy CHATBOT_DEFAULT_MODE / CHATBOT_PAGE_RULES config is intentionally not
    # used to drive these two bot widgets anymore. User Analytics rules are the
    # source of truth for per-page behavior.

    # Highest-precedence: User Analytics Bot Rules page
    show_page_chat_widget, show_ai_counsellor_bot, page_chat_position, ai_counsellor_position, ua_rule_matched = _apply_user_analytics_chatbot_rules(
        request,
        show_page_chat_widget,
        show_ai_counsellor_bot,
        page_chat_enabled,
        ai_counsellor_enabled,
        page_chat_position,
        ai_counsellor_position,
    )
    if not page_chat_enabled:
        show_page_chat_widget = False
    if not legacy_chatbot_enabled:
        show_ai_counsellor_bot = False
    if ua_rule_matched:
        # User Analytics per-page rules take precedence over legacy floating chatbot.
        show_chatbot = False

    chatbot_widget_body_class = ''
    body_class_parts = []
    if show_page_chat_widget and str(page_chat_position or 'left').lower() == 'right':
        body_class_parts.append('cb-page-chat-right')
    if show_ai_counsellor_bot and str(ai_counsellor_position or 'right').lower() == 'left':
        body_class_parts.append('cb-ai-pos-left')
    if (
        show_ai_counsellor_bot
        and show_page_chat_widget
        and str(page_chat_position or 'left').lower() == str(ai_counsellor_position or 'right').lower()
    ):
        body_class_parts.append('cb-bots-stack')
    if body_class_parts:
        chatbot_widget_body_class = ' '.join(body_class_parts)

    from core.seo_indexing import resolve_allow_search_engine_index
    from core.voice_to_text import get_voice_to_text_mode, voice_to_text_enabled

    _voice_mode = get_voice_to_text_mode()
    _voice_enabled = voice_to_text_enabled(_voice_mode)
    try:
        _voice_transcribe_url = reverse("api_voice_transcribe")
    except Exception:
        _voice_transcribe_url = "/api/voice/transcribe/"
    try:
        _voice_settings_url = reverse("api_voice_settings")
    except Exception:
        _voice_settings_url = "/api/voice/settings/"

    chat_owner, chat_key = _chat_vault_material(request)
    kwargs = {
        "allow_search_engine_index": resolve_allow_search_engine_index(request),
        "chatbot_vault_owner": chat_owner,
        "chatbot_vault_key": chat_key,
        "freetrail_seconds": getattr(settings, 'FREETRAIL_TIME_SECONDS', 5),
        "show_chatbot": show_chatbot,
        "show_ai_counsellor_bot": show_ai_counsellor_bot,
        "show_page_chat_widget": show_page_chat_widget,
        "topteenbot_url": getattr(settings, 'TOPTEENBOT_URL', 'https://careerbot.canamacademy.com').rstrip('/'),
        "topteenbot_ws_url": getattr(settings, 'TOPTEENBOT_WS_URL', 'wss://careerbot.canamacademy.com').rstrip('/'),
        "legacy_chatbot_enabled": legacy_chatbot_enabled,
        "page_chat_position": page_chat_position,
        "ai_counsellor_position": ai_counsellor_position,
        "chatbot_widget_body_class": chatbot_widget_body_class,
        "enable_answering_carefully_widget": _config_bool('ENABLE_ANSWERING_CAREFULLY_WIDGET', getattr(settings, 'ENABLE_ANSWERING_CAREFULLY_WIDGET', True)),
        "enable_auto_forward": _config_bool('ENABLE_AUTO_FORWARD', getattr(settings, 'ENABLE_AUTO_FORWARD', True)),
        "show_missing_answers_validation": _config_bool('SHOW_MISSING_ANSWERS_VALIDATION', getattr(settings, 'SHOW_MISSING_ANSWERS_VALIDATION', True)),
        "enable_career_mindmap": _config_bool('ENABLE_CAREER_MINDMAP', True),
        "enable_voice_to_text": _voice_enabled,
        "voice_to_text_mode": _voice_mode,
        "voice_transcribe_api_url": _voice_transcribe_url,
        "voice_settings_api_url": _voice_settings_url,
        "openai_transcribe_model": getattr(settings, 'OPENAI_TRANSCRIBE_MODEL', 'gpt-4o-mini-transcribe'),
        "default_mindmap_type": coerce_default_mindmap_type(
            Configuration.get('DEFAULT_MINDMAP_TYPE', '6', editable=True) or '6'
        ),
        "mindmap_type_choices": MINDMAP_TYPE_CHOICES,
        "counselor_mindmap_map_type": get_counselor_mindmap_map_type(),
        "translate_enabled_languages_csv": get_enabled_languages_csv(),
        "translate_enabled_languages": get_enabled_language_entries(),
        "translate_complexity_enabled": translation_complexity_available(),
        "translate_complexity_default": DEFAULT_TRANSLATION_COMPLEXITY,
        "translate_complexity_api_url": reverse("api_translate_complexity"),
        "popular_categories": BlogCategory.objects.filter(id__in=nav["popular_category_ids"]),
        "popular_tags": CareerTags.objects.filter(id__in=nav["popular_tag_ids"]),
        "blogs": Blog.get_published_objects().filter(id__in=nav["blog_ids"]),
        "seo_year": str(timezone.now().year),
        "recentcareer":career_list,
        "recentcollege":college_list,
        "recentexam":exam_list,
        "most_searchcareers": Career.objects.filter(id__in=nav["most_search_career_ids"]),
        "most_searchcolleges": College.objects.filter(id__in=nav["most_search_college_ids"]),
        "tranding_content": Blog.objects.filter(id__in=nav["trending_blog_ids"]),
        "careervideos_count":_careervideos_count(),
        # Footer: top-level career clusters for "Trending Career Paths" (links to /careers/cluster/<slug>-<id>/)
        "footer_career_clusters": _footer_career_clusters(),
        # SEO: absolute site base URL for canonical/og:image when request is not available
        "site_base_url": getattr(settings, "ENQUIRY_SOURCE_BASE_URL", "https://www.topteen.in").rstrip("/"),
        "pwa_cache_version": get_pwa_cache_version(),
        # SEO: JSON-LD schema for Organization and WebSite (included on every page)
        "seo_organization": _seo_organization_schema(),
        "seo_website": _seo_website_schema(),
        # Student-only: encrypted or plain payload for localStorage (see STUDENT_DATA_ENCRYPTION_KEY)
        **_student_localstorage_context(request),
        # "popular_tag_count":popular_tag_count
    }
    return kwargs