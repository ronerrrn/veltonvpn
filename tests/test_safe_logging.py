import io
import logging
from pathlib import Path
import unittest

from loguru import logger

from bot.safe_logging import configure_logging


class LogTests(unittest.TestCase):
    def test_sinks_drop_untrusted_context(self):
        configure_logging()
        stream = io.StringIO()
        sink = logger.add(stream, format="{message} {extra}", diagnose=True)
        self.addCleanup(logger.remove, sink)
        lib = logging.getLogger("uvicorn.error")
        handler = logging.StreamHandler(stream)
        lib.addHandler(handler)
        self.addCleanup(lib.removeHandler, handler)
        for value in ("vless://", "/sub/", "?initData=", "password=", "Bearer ", "/bot"):
            data = value + "SENSITIVE_FIXTURE"
            try:
                raise ValueError(data)
            except ValueError:
                logger.bind(payment_id=42, http_status=502, raw=data).exception("{}", data)
                lib.exception("Bad request %s", data)
                logging.getLogger("uvicorn.access").info("%s", data)
        result = stream.getvalue()
        self.assertNotIn("SENSITIVE_FIXTURE", result)
        self.assertIn("ValueError", result)
        self.assertIn("payment_id=42", result)
        self.assertIn("http_status=502", result)
        self.assertTrue(logging.getLogger("uvicorn.access").disabled)

    def test_nginx_safe_fields_only(self):
        text = Path("deploy/nginx-site.conf").read_text(encoding="utf-8")
        self.assertEqual(text.count("error_log /dev/null;"), 2)
        self.assertEqual(text.count("velton-access.log velton_safe;"), 2)
        fmt = text.split("log_format velton_safe")[1].split(";")[0]
        import re
        self.assertEqual(set(re.findall(r"\$\w+", fmt)),
                         {"$time_iso8601", "$status", "$body_bytes_sent",
                          "$request_time", "$upstream_status"})
