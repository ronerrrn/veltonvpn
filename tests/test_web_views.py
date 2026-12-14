"""Check the Jinja views without starting database or payment integrations."""

from decimal import Decimal
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from bot.config import PLANS
from web.app import app
from web.routes import pages


class WebViewTests(unittest.TestCase):
    def setUp(self):
        # Deliberately skip lifespan. These pages have no database dependency.
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.cache = patch.object(pages, "_HOME_CACHE", None)
        self.cache.start()
        self.addCleanup(self.cache.stop)

    def test_plans_use_backend_prices_and_telegram_links(self):
        with patch.dict(PLANS["3months"], rub=321, stars=202, usd=Decimal("3.99")):
            home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertIn('data-rub="321" data-stars="202" data-usd="3.99"', home.text)
        for months in (1, 3, 6, 12):
            self.assertIn(f"https://t.me/VelTonVPN_bot?start=plan_{months}m", home.text)
        self.assertIn('action="/api/server-request"', home.text)
        self.assertIn('href="/subscription"', home.text)
        self.assertNotIn("telegram-web-app.js", home.text)

    def test_payment_and_missing_pages(self):
        for result, title in [("success", "Оплата прошла"), ("fail", "Оплата не прошла")]:
            page = self.client.get(f"/payment/{result}?payment_id=123")
            self.assertEqual(page.status_code, 200)
            self.assertIn("Платёж №123", page.text)
            self.assertIn(title, page.text)
        missing = self.client.get("/no-such-page")
        self.assertEqual(missing.status_code, 404)
        self.assertIn("Страница не найдена", missing.text)

    def test_login_forms_post_to_current_alias(self):
        for prefix in ("/admin", "/admin-panel"):
            page = self.client.get(prefix + "/login")
            self.assertEqual(page.status_code, 200)
            self.assertIn('method="post"', page.text)
            self.assertIn('name="username"', page.text)
            self.assertIn('name="password"', page.text)
            self.assertNotIn("/static/js/admin.js", page.text)

    def test_subscription_and_miniapp_scripts(self):
        empty = self.client.get("/subscription")
        self.assertIn('name="q"', empty.text)
        self.assertNotIn("qrcode.min.js", empty.text)
        app_page = self.client.get("/app")
        self.assertEqual(app_page.status_code, 200)
        self.assertIn("telegram-web-app.js", app_page.text)
        self.assertIn("/static/js/miniapp.js", app_page.text)
        self.assertNotIn("/static/js/orbit.js", app_page.text)
