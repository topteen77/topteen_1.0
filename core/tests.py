import json

from django.test import RequestFactory, TestCase

from core import choices
from core.models import Configuration
from core.ttv2_role_context import (
    TTV2_PAGE_LOADER_CONFIG_KEY,
    ttv2_page_loader_enabled,
    ttv2_role_ctx,
)


class TestTtv2PageLoaderConfig(TestCase):
    def setUp(self):
        Configuration.objects.complete().filter(key=TTV2_PAGE_LOADER_CONFIG_KEY).delete()

    def test_missing_key_defaults_enabled(self):
        self.assertTrue(ttv2_page_loader_enabled())

    def test_false_disables_loader(self):
        Configuration.objects.create(
            key=TTV2_PAGE_LOADER_CONFIG_KEY,
            value="false",
            editable=True,
        )
        self.assertFalse(ttv2_page_loader_enabled())

    def test_true_enables_loader(self):
        Configuration.objects.create(
            key=TTV2_PAGE_LOADER_CONFIG_KEY,
            value="true",
            editable=True,
        )
        self.assertTrue(ttv2_page_loader_enabled())

    def test_soft_deleted_row_does_not_crash_and_defaults_enabled(self):
        row = Configuration.objects.create(
            key=TTV2_PAGE_LOADER_CONFIG_KEY,
            value="false",
            editable=True,
        )
        row.delete()
        self.assertTrue(ttv2_page_loader_enabled())

    def test_context_processor_exposes_flag(self):
        Configuration.objects.create(
            key=TTV2_PAGE_LOADER_CONFIG_KEY,
            value="false",
            editable=True,
        )
        req = RequestFactory().get("/institute/demo-institute/")
        ctx = ttv2_role_ctx(req)
        self.assertFalse(ctx["ttv2_role_ctx"]["page_loader_enabled"])


class TestAjaxAuthRedirectMiddleware(TestCase):
    def test_ajax_login_redirect_becomes_401_json(self):
        from core.ajax_auth_middleware import AjaxAuthRedirectMiddleware

        def view(_request):
            from django.http import HttpResponseRedirect

            return HttpResponseRedirect("/user/login/?next=/institute/demo/students/")

        middleware = AjaxAuthRedirectMiddleware(view)
        request = RequestFactory().get(
            "/institute/demo-institute/students/",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        response = middleware(request)
        self.assertEqual(response.status_code, 401)
        payload = json.loads(response.content.decode())
        self.assertTrue(payload.get("session_expired"))

    def test_full_page_login_redirect_unchanged(self):
        from core.ajax_auth_middleware import AjaxAuthRedirectMiddleware

        def view(_request):
            from django.http import HttpResponseRedirect

            return HttpResponseRedirect("/user/login/")

        middleware = AjaxAuthRedirectMiddleware(view)
        request = RequestFactory().get("/institute/demo-institute/students/")
        response = middleware(request)
        self.assertEqual(response.status_code, 302)


class TestNewsletterEditions(TestCase):
    def setUp(self):
        self.client.defaults["HTTP_USER_AGENT"] = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
        )

    def test_listing_shows_seeded_editions(self):
        from core.views import _newsletter_listing_editions

        editions = _newsletter_listing_editions()
        titles = [item["title"] for item in editions]
        slugs = [item["slug"] for item in editions]
        self.assertIn("Passion, Aptitude or Salary: What Should Guide Your Career Choice?", titles)
        self.assertIn("Careers That Didn't Exist a Decade Ago", titles)
        self.assertIn("edition-01", slugs)
        self.assertIn("edition-02", slugs)

    def test_edition_01_keeps_original_cover_story(self):
        response = self.client.get("/newsletter/edition-01/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Are You")
        self.assertContains(response, "Choosing a Career")
        self.assertContains(response, "or Just Following a Trend?")
        self.assertContains(response, "← Back")

    def test_edition_02_renders_uploaded_html(self):
        response = self.client.get("/newsletter/edition-02/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Careers That")
        self.assertContains(response, "Didn’t Exist")
        self.assertContains(response, "a Decade Ago")
        self.assertContains(response, "← Back")

    def test_disabled_edition_is_hidden(self):
        from core.models import NewsletterEdition
        from core.views import _newsletter_listing_editions

        NewsletterEdition.objects.filter(slug="edition-02").update(is_active=False)
        slugs = [item["slug"] for item in _newsletter_listing_editions()]
        self.assertNotIn("edition-02", slugs)
        from django.http import Http404
        from django.test import RequestFactory
        from core.views import newsletter_edition

        request = RequestFactory().get("/newsletter/edition-02/")
        with self.assertRaises(Http404):
            newsletter_edition(request, "edition-02")

    def test_staff_preview_works_for_disabled_edition(self):
        from django.contrib.auth.models import AnonymousUser
        from django.test import RequestFactory
        from core.models import NewsletterEdition
        from core.views import newsletter_edition_preview

        NewsletterEdition.objects.filter(slug="edition-02").update(is_active=False)
        guest = self.client.get("/newsletter/edition-02/preview/")
        self.assertEqual(guest.status_code, 302)

        class StaffUser:
            is_active = True
            is_staff = True
            is_authenticated = True
            is_superuser = True
            pk = 1

        factory = RequestFactory()
        request = factory.get("/newsletter/edition-02/preview/")
        request.user = StaffUser()
        preview = newsletter_edition_preview(request, "edition-02")
        self.assertEqual(preview.status_code, 200)
        self.assertIn(b"a Decade Ago", preview.content)

        guest_request = factory.get("/newsletter/edition-02/preview/")
        guest_request.user = AnonymousUser()
        guest_preview = newsletter_edition_preview(guest_request, "edition-02")
        self.assertEqual(guest_preview.status_code, 302)
