"""Tests ensuring PLANS in bot/config.py is the single source of truth across web & config."""

from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from bot.config import PLANS, Settings, build_miniapp_plans_payload, get_plan_discounts
from web.app import app
from web.routes import pages as page_routes


class TariffSyncTests(unittest.TestCase):
    def setUp(self):
        page_routes._HOME_CACHE = None

    def test_plans_stars_pricing_and_discounts(self):
        self.assertEqual(PLANS["1month"]["stars"], 115)
        self.assertEqual(PLANS["3months"]["stars"], 285)
        self.assertEqual(PLANS["6months"]["stars"], 510)
        self.assertEqual(PLANS["12months"]["stars"], 915)

        self.assertEqual(get_plan_discounts("1month"), {"rub": 0, "stars": 0, "usd": 0})
        self.assertEqual(get_plan_discounts("3months"), {"rub": 16, "stars": 17, "usd": 17})
        self.assertEqual(get_plan_discounts("6months"), {"rub": 25, "stars": 26, "usd": 26})
        self.assertEqual(get_plan_discounts("12months"), {"rub": 33, "stars": 34, "usd": 33})

    def test_settings_ignores_legacy_price_env_vars(self):
        cfg = Settings(
            _env_file=None,
            price_1_month_stars="85",
            price_12_months_rub="999",
        )
        self.assertIsInstance(cfg, Settings)

    def test_landing_and_miniapp_render_plans_from_config(self):
        with patch("web.app.init_db", new=AsyncMock()):
            with TestClient(app) as client:
                home = client.get("/")
                self.assertEqual(home.status_code, 200)
                for plan in PLANS.values():
                    self.assertIn(f'data-rub="{plan["rub"]} ₽"', home.text)
                    self.assertIn(f'data-stars="{plan["stars"]} ★"', home.text)
                    self.assertIn(f'data-usd="${float(plan["usd"]):.2f}"', home.text)
                self.assertNotIn('data-stars="85 ★"', home.text)
                self.assertNotIn('data-stars="610 ★"', home.text)

                miniapp = client.get("/app")
                self.assertEqual(miniapp.status_code, 200)
                for page in (home, miniapp):
                    self.assertIn("До 5 устройств", page.text)
                self.assertIn("devicesLimit: 5", miniapp.text)
                self.assertIn('"stars": 115', miniapp.text)
                self.assertIn('"stars": 915', miniapp.text)
                self.assertNotIn('"stars": 85', miniapp.text)
                self.assertNotIn('"stars": 610', miniapp.text)

                # Cache invalidates if PLANS changes at runtime
                original = PLANS["1month"]["stars"]
                try:
                    PLANS["1month"]["stars"] = 123
                    refreshed = client.get("/")
                    self.assertEqual(refreshed.status_code, 200)
                    self.assertIn('data-stars="123 ★"', refreshed.text)
                finally:
                    PLANS["1month"]["stars"] = original
                    page_routes._HOME_CACHE = None

    def test_miniapp_payload_matches_plans(self):
        payload = build_miniapp_plans_payload()
        self.assertEqual(len(payload), len(PLANS))
        by_key = {item["key"]: item for item in payload}
        for key, plan in PLANS.items():
            self.assertEqual(by_key[key]["stars"], plan["stars"])
            self.assertEqual(by_key[key]["rub"], plan["rub"])
            self.assertEqual(by_key[key]["usd"], float(plan["usd"]))
            self.assertEqual(by_key[key]["discounts"], get_plan_discounts(key))


if __name__ == "__main__":
    unittest.main()
