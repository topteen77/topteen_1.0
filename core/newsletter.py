"""Helpers for admin-managed Career Compass newsletter editions."""
import os
import re

from django.conf import settings
from django.templatetags.static import static
from django.urls import reverse


BACKBAR_CSS = """
.backbar{position:sticky;top:0;z-index:30;max-width:920px;margin:0 auto;padding:0 0 12px;background:var(--page)}
.back{display:inline-flex;align-items:center;gap:6px;color:#1b1038;text-decoration:none;background:#fff;border-radius:999px;padding:8px 16px;font-size:14px;font-weight:700;box-shadow:0 8px 20px -12px #1b103888}
.back:hover{color:#5a2fe0}
@media print{.backbar{display:none}}
"""

BACKBAR_HTML = '<div class="backbar"><a class="back" href="/newsletter/">← Back</a></div>\n'

SEED_EDITIONS = (
    {
        "edition_number": 1,
        "slug": "edition-01",
        "title": "Passion, Aptitude or Salary: What Should Guide Your Career Choice?",
        "published_label": "December 2026",
        "cover_static_path": "images_new/newsletter/01-career-choice.jpg",
        "html_template": "newsletter/edition-01.html",
        "sort_order": 1,
    },
    {
        "edition_number": 2,
        "slug": "edition-02",
        "title": "Careers That Didn't Exist a Decade Ago",
        "published_label": "December 2026",
        "cover_static_path": "images_new/newsletter/03-new-careers.jpg",
        "html_template": "newsletter/edition-02.html",
        "sort_order": 2,
    },
)


def newsletter_cover_directory(instance, filename):
    slug = getattr(instance, "slug", None) or "edition"
    return "upload/core/newsletter/cover/{0}/{1}".format(slug, filename)


def newsletter_html_directory(instance, filename):
    slug = getattr(instance, "slug", None) or "edition"
    return "upload/core/newsletter/html/{0}/{1}".format(slug, filename)


def newsletter_template_path(relative_name):
    return os.path.join(settings.BASE_DIR, "templates", "template20", relative_name)


def read_newsletter_html_file(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


def decode_uploaded_html(uploaded):
    if not uploaded:
        return ""
    if hasattr(uploaded, "seek"):
        try:
            uploaded.seek(0)
        except Exception:
            pass
    raw = uploaded.read() if hasattr(uploaded, "read") else uploaded
    if hasattr(uploaded, "seek"):
        try:
            uploaded.seek(0)
        except Exception:
            pass
    if isinstance(raw, bytes):
        for encoding in ("utf-8", "utf-8-sig", "latin-1"):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", errors="replace")
    return str(raw or "")


def prepare_newsletter_html(html, listing_url=None):
    """Keep uploaded edition HTML intact, and add the listing Back button when missing."""
    if not html:
        return ""
    html = html.replace(" | TopTeen (Copy)", " | TopTeen")
    html = re.sub(r"(<title>[^<]*)\s*\(Copy\)", r"\1", html, count=1, flags=re.IGNORECASE)
    listing_url = listing_url or reverse("core:newsletter")
    backbar = '<div class="backbar"><a class="back" href="{0}">← Back</a></div>\n'.format(listing_url)

    if "class=\"backbar\"" not in html and "class='backbar'" not in html:
        if "</style>" in html:
            html = html.replace("</style>", BACKBAR_CSS + "\n</style>", 1)
        body_match = re.search(r"<body[^>]*>", html, flags=re.IGNORECASE)
        if body_match:
            insert_at = body_match.end()
            html = html[:insert_at] + "\n" + backbar + html[insert_at:]
        else:
            html = backbar + html
    else:
        html = re.sub(
            r'(<a\s+class=["\']back["\']\s+href=["\'])([^"\']*)(["\'])',
            r"\1{0}\3".format(listing_url),
            html,
            count=1,
            flags=re.IGNORECASE,
        )
    return html


def edition_cover_url(edition):
    cover = getattr(edition, "cover_image", None)
    if cover:
        try:
            url = cover.url
            if url:
                return url
        except Exception:
            pass
    static_path = (getattr(edition, "cover_static_path", None) or "").strip()
    if static_path:
        return static(static_path)
    return static("images_new/newsletter/01-career-choice.jpg")


def fallback_listing_editions():
    """Used only when the newsletter table is empty or not migrated yet."""
    return [
        {
            "slug": item["slug"],
            "edition_number": item["edition_number"],
            "title": item["title"],
            "published_label": item["published_label"],
            "cover_url": static(item["cover_static_path"]),
            "url": reverse("core:newsletter_edition", args=[item["slug"]]),
        }
        for item in SEED_EDITIONS
        if item["slug"] == "edition-01"
    ]


def seed_newsletter_editions(apps=None, overwrite_html=False):
    if apps is None:
        from core.models import NewsletterEdition
    else:
        NewsletterEdition = apps.get_model("core", "NewsletterEdition")

    created = []
    for item in SEED_EDITIONS:
        html_path = newsletter_template_path(item["html_template"])
        html_content = ""
        if os.path.exists(html_path):
            html_content = prepare_newsletter_html(
                read_newsletter_html_file(html_path),
                listing_url="/newsletter/",
            )
        defaults = {
            "edition_number": item["edition_number"],
            "title": item["title"],
            "published_label": item["published_label"],
            "cover_static_path": item["cover_static_path"],
            "html_content": html_content,
            "is_active": True,
            "sort_order": item["sort_order"],
        }
        obj, was_created = NewsletterEdition.objects.get_or_create(
            slug=item["slug"],
            defaults=defaults,
        )
        if was_created:
            created.append(obj.slug)
            continue
        changed = False
        if overwrite_html and html_content and obj.html_content != html_content:
            obj.html_content = html_content
            changed = True
        if not obj.html_content and html_content:
            obj.html_content = html_content
            changed = True
        if not obj.cover_static_path:
            obj.cover_static_path = item["cover_static_path"]
            changed = True
        if changed:
            obj.save()
    return created
