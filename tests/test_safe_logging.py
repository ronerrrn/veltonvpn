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


class UpstreamErrorTests(unittest.IsolatedAsyncioTestCase):
    async def test_error_bodies_and_redirects_never_propagate(self):
        from aiohttp import web
        from bot.services.marzban import MarzbanAPI
        from bot.services.payment import CryptoBotService
        from bot.services.platega import PlategaError, PlategaService

        marker = "SENSITIVE_FIXTURE"
        hits = []

        async def handler(request):
            hits.append(request.path)
            if request.path == "/redirect":
                return web.Response(status=307, headers={"Location": "/unexpected"})
            return web.json_response({"message": marker, "error": marker}, status=422)

        app = web.Application()
        app.router.add_route("*", "/{name}", handler)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        marzban, crypto, platega = MarzbanAPI(), CryptoBotService(), PlategaService()
        marzban._token, marzban._token_expires = "fixture", float("inf")
        platega.merchant_id = platega.secret = crypto.token = "fixture"
        stream = io.StringIO()
        sink = logger.add(stream, format="{message} {extra}")
        self.addCleanup(logger.remove, sink)
        for client, error, prefix in ((marzban, RuntimeError, "/"), (crypto, RuntimeError, ""),
                                      (platega, PlategaError, "/")):
            client.base_url = f"http://127.0.0.1:{runner.addresses[0][1]}"
            for path in ("failure", "redirect"):
                with self.assertRaises(error) as caught:
                    await client._request("POST", prefix + path)
                self.assertNotIn(marker, str(caught.exception))
        self.assertEqual(hits, ["/failure", "/redirect"] * 3)
        self.assertNotIn(marker, stream.getvalue())
        self.assertIn("http_status=422", stream.getvalue())
