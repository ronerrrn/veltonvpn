import shutil
import ssl
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import aiohttp
from aiohttp import web

from bot.services.marzban import MarzbanAPI
from bot.services.transport import checked_url, marzban_tls


class TransportTests(unittest.IsolatedAsyncioTestCase):
    def test_loopback_only(self):
        for host in ("127.0.0.1", "[::1]", "localhost"):
            self.assertTrue(checked_url(f"http://{host}/api").startswith("http://"))
        for raw in ("http://example.org", "http://localhost.example", "ftp://localhost",
                    "http://localhost@evil.example", "https://user:pass@example.org"):
            with self.assertRaises(ValueError):
                checked_url(raw)
        with self.assertRaises(OSError):
            marzban_tls("missing-ca.pem")

    @unittest.skipUnless(shutil.which("openssl"), "requires openssl")
    async def test_real_tls_and_pool(self):
        requests = []

        async def auth(request):
            requests.append(request.path)
            return web.json_response({"access_token": "fixture"})

        with TemporaryDirectory() as tmp:
            cert, key = (str(Path(tmp) / name) for name in ("cert.pem", "key.pem"))
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                            "-days", "1", "-subj", "/CN=test.invalid", "-addext",
                            "subjectAltName=IP:127.0.0.1", "-keyout", key, "-out", cert],
                           check=True, capture_output=True)
            server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server.load_cert_chain(cert, key)
            app = web.Application()
            app.router.add_post("/api/admin/token", auth)
            runner = web.AppRunner(app)
            await runner.setup()
            self.addAsyncCleanup(runner.cleanup)
            site = web.TCPSite(runner, "127.0.0.1", 0, ssl_context=server)
            await site.start()
            port = runner.addresses[0][1]
            for pooled in (False, True):
                for ca, host in (("", "127.0.0.1"), (cert, "localhost"), (cert, "127.0.0.1")):
                    client = MarzbanAPI()
                    client.set_pooled(pooled)
                    client.base_url = f"https://{host}:{port}/api"
                    client.tls = marzban_tls(ca)
                    try:
                        if not ca or host == "localhost":
                            with self.assertRaises(aiohttp.ClientConnectorCertificateError):
                                await client._get_token()
                        else:
                            self.assertEqual(await client._get_token(), "fixture")
                            if pooled:
                                async with client._session_ctx() as session:
                                    self.assertIs(session, client._session)
                    finally:
                        await client.close()
            self.assertEqual(requests, ["/api/admin/token"] * 2)
