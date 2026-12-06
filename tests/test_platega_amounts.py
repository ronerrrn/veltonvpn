"""Tests for Platega amount/currency validation.

Platega adds its SBP fee on top of the order amount, so the callback carries
the gross amount (for example, 5.40 for a 5.00 order). The checks must accept
an overpayment and reject only an underpayment.
"""

import sys
from pathlib import Path
from types import SimpleNamespace
import unittest

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from bot.services.platega import amount_covers_payment, transaction_matches_payment


class AmountCoversPaymentTests(unittest.TestCase):
    def test_accepts_sbp_fee_on_top(self) -> None:
        self.assertTrue(amount_covers_payment(1.08, 1.00))
        self.assertTrue(amount_covers_payment(5.40, 5.00))

    def test_accepts_rounding_slack(self) -> None:
        self.assertTrue(amount_covers_payment(134.99, 135.00))

    def test_rejects_underpayment(self) -> None:
        self.assertFalse(amount_covers_payment(1.00, 135.00))
        self.assertFalse(amount_covers_payment(134.98, 135.00))

    def test_rejects_invalid_values(self) -> None:
        self.assertFalse(amount_covers_payment(None, 1.00))
        self.assertFalse(amount_covers_payment("n/a", 1.00))


class TransactionMatchesPaymentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.payment = SimpleNamespace(
            id=55,
            telegram_id=5104046987,
            plan_key="1month",
            amount=1.0,
            currency="RUB",
        )

    def data(self, **overrides):
        base = {
            "amount": 1.08,
            "currency": "RUB",
            "payload": "55:5104046987:1month",
        }
        base.update(overrides)
        return base

    def test_accepts_confirmed_transaction_with_fee(self) -> None:
        self.assertTrue(transaction_matches_payment(self.payment, self.data()))

    def test_accepts_paid_amount_fallback(self) -> None:
        data = self.data()
        data.pop("amount")
        data["paidAmount"] = 1.08
        self.assertTrue(transaction_matches_payment(self.payment, data))

    def test_rejects_wrong_currency(self) -> None:
        self.assertFalse(transaction_matches_payment(self.payment, self.data(currency="USD")))

    def test_rejects_wrong_payload(self) -> None:
        self.assertFalse(
            transaction_matches_payment(self.payment, self.data(payload="99:1:1month"))
        )

    def test_rejects_underpayment(self) -> None:
        self.assertFalse(transaction_matches_payment(self.payment, self.data(amount=0.50)))


if __name__ == "__main__":
    unittest.main()
