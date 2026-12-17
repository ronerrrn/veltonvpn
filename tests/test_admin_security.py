from concurrent.futures import ThreadPoolExecutor
import base64
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from bot.config import settings
from web import admin_security as security


class SecurityState(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(TemporaryDirectory())
        self.password = secrets.token_hex(18)
        self.enterContext(patch.multiple(settings, web_admin_state_dir=self.folder,
                                        web_admin_username="admin", web_admin_password=self.password,
                                        web_secret_key=secrets.token_hex(32)))
        self.clock = self.enterContext(patch.object(security.time, "time", return_value=1800000000))
        self.salt = secrets.token_bytes(32)
        self.codes = security.enroll(self.salt, self.code())

    def code(self):
        return security.totp(security._seed(self.salt), self.clock.return_value // 30)

    def login(self, code, ip="test"):
        return security.authenticate(ip, "admin", self.password, code)

    def test_rfc6238_sha1_vectors(self):
        seed = bytes(range(49, 58)) + b"0"
        for timestamp, expected in [(59, "287082"), (1111111109, "081804"), (20000000000, "353130")]:
            self.assertEqual(security.totp(seed * 2, timestamp // 30), expected)

    def test_replay_and_parallel_redemption(self):
        self.assertEqual(self.login(self.code()), (401, None))
        self.clock.return_value += 30
        for code in (self.code(), self.codes[0]):
            with ThreadPoolExecutor(2) as pool:
                results = list(pool.map(self.login, [code, code]))
            self.assertEqual(sorted(status for status, _ in results), [302, 401])
        self.assertEqual(self.login(self.codes[0]), (401, None))

    def test_storage_revocation_and_expiry(self):
        token = self.login(self.codes[0])[1]
        self.assertTrue(security.valid_session(token))
        data = (Path(self.folder) / "state.sqlite3").read_bytes()
        for value in [security._seed(self.salt), base64.b32encode(security._seed(self.salt)),
                      token.encode(), self.password.encode(), *(c.encode() for c in self.codes)]:
            self.assertNotIn(value, data)
        with patch.object(settings, "web_admin_password", "changed"):
            self.assertFalse(security.valid_session(token))
        security.revoke()
        self.assertFalse(security.valid_session(token))
        token = self.login(self.codes[1])[1]
        self.clock.return_value += security.SESSION_TTL
        self.assertFalse(security.valid_session(token))

    def test_reset_requires_proof_and_replaces_all_credentials(self):
        token = self.login(self.codes[0])[1]
        self.clock.return_value += 30
        salt = secrets.token_bytes(32)
        code = security.totp(security._seed(salt), self.clock.return_value // 30)
        with self.assertRaises(ValueError):
            security.enroll(salt, "invalid", reset=True)
        with self.assertRaises(ValueError):
            security.enroll(salt, code)
        self.assertTrue(security.valid_session(token))
        new_codes = security.enroll(salt, code, reset=True)
        self.assertFalse(security.valid_session(token))
        self.assertEqual(self.login(self.codes[1]), (401, None))
        self.assertEqual(self.login(new_codes[0])[0], 302)

    def test_account_limit_and_expiry(self):
        for i in range(security.ACCOUNT_LIMIT):
            self.assertEqual(self.login("", str(i)), (401, None))
        self.assertEqual(self.login(self.codes[0]), (429, None))
        self.clock.return_value += security.WINDOW
        self.assertEqual(self.login(self.codes[0])[0], 302)
