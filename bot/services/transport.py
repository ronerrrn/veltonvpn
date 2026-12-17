"""Outbound transport policy. Private trust roots are scoped to Marzban."""
import ipaddress
import ssl
from functools import lru_cache

from yarl import URL


def checked_url(raw: str) -> str:
    url = URL(raw)
    if not url.raw_host or url.raw_user is not None or url.raw_password is not None:
        raise ValueError("Invalid service URL")
    if url.scheme == "https":
        return raw
    if url.scheme == "http":
        if url.raw_host == "localhost":
            return str(url.with_host("127.0.0.1"))
        try:
            if ipaddress.ip_address(url.raw_host).is_loopback:
                return raw
        except ValueError:
            pass
    raise ValueError("HTTPS required outside loopback")


@lru_cache(maxsize=2)
def marzban_tls(ca_file: str) -> ssl.SSLContext:
    context = ssl.create_default_context()
    if ca_file:
        context.load_verify_locations(cafile=ca_file)
    return context
