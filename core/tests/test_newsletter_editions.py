from django.contrib.auth.models import AnonymousUser
from django.http import Http404
from django.test import RequestFactory, TestCase

from core.models import NewsletterEdition
from core.views import _newsletter_listing_editions, newsletter_edition, newsletter_edition_preview


BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"


class StaffUser:
    is_active = True
    is_staff = True
    is_authenticated = True
    is_superuser = True
    pk = 1


class TestNewsletterEditions(TestCase):
    def setUp(self):
        self.client.defaults["HTTP_USER_AGENT"] = BROWSER_UA
        self.factory = RequestFactory()

    def test_listing_shows_seeded_editions(self):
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
        NewsletterEdition.objects.filter(slug="edition-02").update(is_active=False)
        slugs = [item["slug"] for item in _newsletter_listing_editions()]
        self.assertNotIn("edition-02", slugs)
        request = self.factory.get("/newsletter/edition-02/", HTTP_USER_AGENT=BROWSER_UA)
        with self.assertRaises(Http404):
            newsletter_edition(request, "edition-02")

    def test_staff_preview_works_for_disabled_edition(self):
        NewsletterEdition.objects.filter(slug="edition-02").update(is_active=False)
        guest = self.client.get("/newsletter/edition-02/preview/")
        self.assertEqual(guest.status_code, 302)

        request = self.factory.get("/newsletter/edition-02/preview/", HTTP_USER_AGENT=BROWSER_UA)
        request.user = StaffUser()
        preview = newsletter_edition_preview(request, "edition-02")
        self.assertEqual(preview.status_code, 200)
        self.assertIn(b"a Decade Ago", preview.content)

        guest_request = self.factory.get("/newsletter/edition-02/preview/", HTTP_USER_AGENT=BROWSER_UA)
        guest_request.user = AnonymousUser()
        guest_preview = newsletter_edition_preview(guest_request, "edition-02")
        self.assertEqual(guest_preview.status_code, 302)
