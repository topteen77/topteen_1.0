from django.test import RequestFactory, SimpleTestCase, override_settings

from core.bot_filter import ua_is_allowed_bot, ua_is_blocked_bot
from core.bot_filter_middleware import BotFilterMiddleware, _LOCAL_RL


def _mw():
    return BotFilterMiddleware(lambda request: _ok())


def _ok():
    from django.http import HttpResponse

    return HttpResponse('ok')


class BotFilterUnitTests(SimpleTestCase):
    def test_googlebot_allowed(self):
        ua = 'Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)'
        self.assertTrue(ua_is_allowed_bot(ua))
        self.assertFalse(ua_is_blocked_bot(ua))

    def test_bingbot_allowed(self):
        ua = 'Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)'
        self.assertTrue(ua_is_allowed_bot(ua))
        self.assertFalse(ua_is_blocked_bot(ua))

    def test_topteen_internal_allowed(self):
        ua = 'TopTeen-case-study-proxy/1.0'
        self.assertTrue(ua_is_allowed_bot(ua))
        self.assertFalse(ua_is_blocked_bot(ua))

    def test_careerbot_ua_allowed(self):
        ua = 'CareerBot/1.0 (+https://careerbot.canamacademy.com)'
        self.assertTrue(ua_is_allowed_bot(ua))
        self.assertFalse(ua_is_blocked_bot(ua))

    def test_scrapy_blocked(self):
        ua = 'Scrapy/2.11.0 (+https://scrapy.org)'
        self.assertFalse(ua_is_allowed_bot(ua))
        self.assertTrue(ua_is_blocked_bot(ua))

    def test_python_requests_blocked(self):
        self.assertTrue(ua_is_blocked_bot('python-requests/2.31.0'))

    def test_empty_ua_blocked(self):
        self.assertTrue(ua_is_blocked_bot(''))

    def test_normal_chrome_not_blocked(self):
        ua = (
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
            '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        )
        self.assertFalse(ua_is_allowed_bot(ua))
        self.assertFalse(ua_is_blocked_bot(ua))

    def test_facebook_preview_allowed(self):
        ua = 'facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)'
        self.assertTrue(ua_is_allowed_bot(ua))
        self.assertFalse(ua_is_blocked_bot(ua))


@override_settings(
    BOT_FILTER_ENABLED=True,
    BOT_FILTER_RATE_LIMIT_ENABLED=False,
)
class BotFilterMiddlewareTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def test_blocks_scraper(self):
        request = self.factory.get('/colleges/', HTTP_USER_AGENT='python-requests/2.31.0')
        response = _mw()(request)
        self.assertEqual(response.status_code, 403)

    def test_allows_googlebot(self):
        request = self.factory.get(
            '/colleges/',
            HTTP_USER_AGENT='Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)',
        )
        response = _mw()(request)
        self.assertEqual(response.status_code, 200)

    def test_allows_browser(self):
        request = self.factory.get(
            '/',
            HTTP_USER_AGENT=(
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
            ),
        )
        response = _mw()(request)
        self.assertEqual(response.status_code, 200)

    def test_skips_payments_webhook_path(self):
        request = self.factory.get(
            '/payments/razorpay/webhook/',
            HTTP_USER_AGENT='python-requests/2.31.0',
        )
        response = _mw()(request)
        self.assertEqual(response.status_code, 200)

    def test_skips_counsel_engine_path(self):
        request = self.factory.get(
            '/counsel-engine/health',
            HTTP_USER_AGENT='curl/8.0',
        )
        response = _mw()(request)
        self.assertEqual(response.status_code, 200)


@override_settings(
    BOT_FILTER_ENABLED=True,
    BOT_FILTER_RATE_LIMIT_ENABLED=True,
    BOT_FILTER_RATE_LIMIT_WINDOW_SECONDS=60,
    BOT_FILTER_RATE_LIMIT_MAX_REQUESTS=3,
)
class BotFilterRateLimitTests(SimpleTestCase):
    def setUp(self):
        _LOCAL_RL.clear()
        self.factory = RequestFactory()
        self.ua = (
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
            '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        )

    def test_rate_limits_college_scrape(self):
        mw = _mw()
        for _ in range(3):
            req = self.factory.get('/colleges/', HTTP_USER_AGENT=self.ua, REMOTE_ADDR='203.0.113.9')
            self.assertEqual(mw(req).status_code, 200)
        req = self.factory.get('/colleges/', HTTP_USER_AGENT=self.ua, REMOTE_ADDR='203.0.113.9')
        self.assertEqual(mw(req).status_code, 429)

    def test_googlebot_not_rate_limited(self):
        mw = _mw()
        ua = 'Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)'
        for _ in range(5):
            req = self.factory.get('/colleges/', HTTP_USER_AGENT=ua, REMOTE_ADDR='203.0.113.10')
            self.assertEqual(mw(req).status_code, 200)
