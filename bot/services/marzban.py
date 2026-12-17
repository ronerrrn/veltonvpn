"""VelTon VPN Bot — Marzban API Client.

Full async client for Marzban REST API to manage VPN users.
Docs: https://gozargah.github.io/marzban/api-reference
"""

import asyncio
import time
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Dict, Optional
from urllib.parse import quote, urlparse

import aiohttp
from loguru import logger

from bot.config import settings
from bot.services.transport import checked_url, marzban_tls
from bot.utils.helpers import decode_marzban_token, is_public_site_url


class MarzbanAPI:
    """Async client for Marzban panel API."""

    def __init__(self) -> None:
        self.base_url = checked_url(settings.marzban_base_url.rstrip("/"))
        self.tls = marzban_tls(settings.marzban_ca_file)
        self.username = settings.marzban_username
        self.password = settings.marzban_password
        self._token: Optional[str] = None
        self._token_expires: float = 0
        self._pooled: bool = False
        self._session: Optional[aiohttp.ClientSession] = None
        self._session_loop: Optional[asyncio.AbstractEventLoop] = None

    def set_pooled(self, enabled: bool) -> None:
        """Enable or disable persistent HTTP session pooling."""
        self._pooled = enabled

    async def close(self) -> None:
        """Close the pooled HTTP session if open."""
        session = self._session
        self._session = None
        self._session_loop = None
        if session is not None and not session.closed:
            await session.close()

    @asynccontextmanager
    async def _session_ctx(self, timeout_seconds: int = 5) -> AsyncIterator[aiohttp.ClientSession]:
        """Yield a pooled ClientSession when enabled, otherwise a short-lived one."""
        if not self._pooled:
            async with aiohttp.ClientSession(
                connector=aiohttp.TCPConnector(ssl=self.tls),
                timeout=aiohttp.ClientTimeout(total=timeout_seconds)
            ) as session:
                yield session
            return

        loop = asyncio.get_running_loop()
        if (
            self._session is None
            or self._session.closed
            or self._session_loop is not loop
        ):
            if self._session is not None and not self._session.closed:
                try:
                    await self._session.close()
                except Exception:
                    pass
            connector = aiohttp.TCPConnector(limit=32, ttl_dns_cache=300, ssl=self.tls)
            self._session = aiohttp.ClientSession(
                connector=connector,
                timeout=aiohttp.ClientTimeout(total=timeout_seconds),
            )
            self._session_loop = loop
        yield self._session

    # ── Auth ──────────────────────────────────────────────────

    async def _get_token(self) -> str:
        """Obtain or refresh admin access token."""
        if self._token and time.time() < self._token_expires:
            return self._token

        async with self._session_ctx(timeout_seconds=5) as session:
            async with session.post(
                f"{self.base_url}/admin/token",
                data={
                    "grant_type": "password",
                    "username": self.username,
                    "password": self.password,
                },
                allow_redirects=False,
            ) as resp:
                if 300 <= resp.status < 400:
                    raise RuntimeError("Marzban authentication redirect refused")
                resp.raise_for_status()
                data = await resp.json()
                self._token = data["access_token"]
                # Token valid for ~24h, refresh after 23h
                self._token_expires = time.time() + 23 * 3600
                return self._token  # type: ignore[return-value]

    async def _headers(self) -> Dict[str, str]:
        token = await self._get_token()
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

    # ── Generic request ──────────────────────────────────────

    async def _request(
        self,
        method: str,
        path: str,
        json_data: Optional[Dict] = None,
        params: Optional[Dict] = None,
        _retry_auth: bool = True,
    ) -> Any:
        headers = await self._headers()
        url = f"{self.base_url}{path}"

        async with self._session_ctx(timeout_seconds=5) as session:
            async with session.request(
                method,
                url,
                headers=headers,
                json=json_data,
                params=params,
                allow_redirects=False,
            ) as resp:
                if resp.status == 401 and _retry_auth:
                    self._token = None
                    self._token_expires = 0
                    return await self._request(
                        method,
                        path,
                        json_data=json_data,
                        params=params,
                        _retry_auth=False,
                    )
                if resp.status >= 300:
                    logger.bind(http_status=resp.status).error("Marzban API error")
                    # Retain the compatibility retry without propagating the body.
                    inbound = " Inbound" if "Inbound" in await resp.text() else ""
                    raise RuntimeError(f"Marzban API error {resp.status}{inbound}")
                if resp.content_type == "application/json":
                    return await resp.json()
                return await resp.text()

    async def get_active_inbounds(self) -> tuple[Dict[str, Any], Dict[str, list]]:
        """Fetch available inbounds from Marzban and organize by protocol."""
        try:
            inbounds_resp = await self.get_inbounds()
            proxies: Dict[str, Any] = {}
            inbounds: Dict[str, list] = {}

            if isinstance(inbounds_resp, dict) and inbounds_resp:
                for proto, configs in inbounds_resp.items():
                    tags = []
                    if isinstance(configs, list):
                        for cfg in configs:
                            if isinstance(cfg, dict) and "tag" in cfg:
                                tags.append(cfg["tag"])
                            elif isinstance(cfg, str):
                                tags.append(cfg)
                    if tags:
                        proxies[proto] = {}
                        inbounds[proto] = tags
                if inbounds:
                    logger.info(f"Discovered Marzban inbounds: {inbounds}")
                    return proxies, inbounds
        except Exception as e:
            logger.warning("Could not auto-fetch Marzban inbounds")

        # Fallback to exact inbounds from Marzban panel
        return (
            {"vless": {}, "vmess": {}, "shadowsocks": {}},
            {
                "vless": ["VLESS WS"],
                "vmess": ["VMess WS"],
                "shadowsocks": ["Shadowsocks"],
            },
        )

    # ── User Management ──────────────────────────────────────

    async def create_user(
        self,
        username: str,
        days: int,
        traffic_bytes: int,
        note: str = "",
        expire_at: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Create a new VPN user in Marzban.

        Args:
            username: Unique username (will be the Marzban user identifier).
            days: Subscription duration in days.
            traffic_bytes: Total traffic limit in bytes.
            note: Optional note for admin panel.

        Returns:
            Full user object from Marzban including subscription_url.
        """
        expire_timestamp = expire_at or int(time.time()) + days * 86400
        proxies, inbounds = await self.get_active_inbounds()

        payload = {
            "username": username,
            "proxies": proxies,
            "inbounds": inbounds,
            "expire": expire_timestamp,
            "data_limit": traffic_bytes,
            "data_limit_reset_strategy": "no_reset",
            "status": "active",
            "note": note,
        }

        try:
            result = await self._request("POST", "/user", json_data=payload)
            logger.info(f"Created Marzban user: {username}")
            return result
        except Exception as e:
            err_str = str(e)
            if "Inbound" in err_str or "422" in err_str:
                logger.warning("Retrying with empty inbounds")
                # Some Marzban versions allow empty inbounds or auto assignment
                payload["inbounds"] = {}
                result = await self._request("POST", "/user", json_data=payload)
                logger.info(f"Created Marzban user with empty inbounds: {username}")
                return result
            raise

    async def get_user(self, username: str) -> Optional[Dict[str, Any]]:
        """Get user info from Marzban."""
        try:
            return await self._request("GET", f"/user/{quote(username, safe='')}")
        except Exception:
            return None

    async def get_users(self, status: Optional[str] = None, limit: int = 500) -> list[Dict[str, Any]]:
        """Fetch users from Marzban (paginated) for status/expiry sync."""
        users: list[Dict[str, Any]] = []
        offset = 0
        while True:
            params: Dict[str, Any] = {"offset": offset, "limit": limit}
            if status:
                params["status"] = status
            data = await self._request("GET", "/users", params=params)
            batch = data.get("users") if isinstance(data, dict) else None
            if not batch:
                break
            users.extend(batch)
            total = int(data.get("total") or 0)
            offset += len(batch)
            if len(batch) < limit or (total and offset >= total):
                break
        return users

    async def modify_user(self, username: str, data: Dict[str, Any]) -> Dict[str, Any]:
        """Modify a Marzban user (extend, change limits, etc.)."""
        return await self._request("PUT", f"/user/{quote(username, safe='')}", json_data=data)

    async def delete_user(self, username: str) -> None:
        """Delete a user from Marzban."""
        await self._request("DELETE", f"/user/{quote(username, safe='')}")
        logger.info(f"Deleted Marzban user: {username}")

    async def disable_user(self, username: str) -> Dict[str, Any]:
        """Disable a user (set status to disabled)."""
        return await self.modify_user(username, {"status": "disabled"})

    async def enable_user(self, username: str) -> Dict[str, Any]:
        """Enable a user (set status to active)."""
        return await self.modify_user(username, {"status": "active"})

    async def reset_traffic(self, username: str) -> Dict[str, Any]:
        """Reset a user's used traffic to zero."""
        return await self._request("POST", f"/user/{quote(username, safe='')}/reset")

    async def get_user_usage(self, username: str) -> Dict[str, Any]:
        """Get traffic usage for a specific user."""
        user = await self.get_user(username)
        if not user:
            return {}
        return {
            "used_traffic": user.get("used_traffic", 0),
            "data_limit": user.get("data_limit", 0),
            "remaining": max(
                0, (user.get("data_limit", 0) or 0) - (user.get("used_traffic", 0) or 0)
            ),
            "status": user.get("status", "unknown"),
            "expire": user.get("expire"),
            "online_at": user.get("online_at"),
        }

    async def extend_user(
        self,
        username: str,
        extra_days: int,
        extra_traffic_bytes: int = 0,
    ) -> Dict[str, Any]:
        """Extend a user's subscription."""
        user = await self.get_user(username)
        if not user:
            raise Exception(f"User {username} not found in Marzban")

        current_expire = user.get("expire", 0) or 0
        now = int(time.time())
        base = max(current_expire, now)
        new_expire = base + extra_days * 86400

        new_limit = (user.get("data_limit", 0) or 0) + extra_traffic_bytes

        return await self.modify_user(
            username,
            {
                "expire": new_expire,
                "data_limit": new_limit,
                "status": "active",
            },
        )

    def subscription_base_url(self) -> str:
        """Origin of the Marzban app that serves /sub/<token>."""
        base = self.base_url.rstrip("/")
        if base.endswith("/api"):
            base = base[: -len("/api")]
        return base.rstrip("/")

    @staticmethod
    def _normalize_sub_prefix(path_prefix: str) -> str:
        cleaned = path_prefix.strip("/")
        return f"/{cleaned}" if cleaned else "/sub"

    async def get_subscription_info(
        self, token: str, path_prefix: str = "/sub"
    ) -> Optional[Dict[str, Any]]:
        """Resolve and verify a subscription token via Marzban's /info endpoint."""
        base = self.subscription_base_url()
        if not base or is_public_site_url(base):
            return None

        prefix = self._normalize_sub_prefix(path_prefix)
        url = f"{base}{prefix}/{quote(token, safe='')}/info"
        try:
            async with self._session_ctx(timeout_seconds=5) as session:
                async with session.get(
                    url,
                    headers={"Accept": "application/json"},
                    allow_redirects=False,
                ) as resp:
                    if resp.status != 200:
                        return None
                    data = await resp.json(content_type=None)
                    if isinstance(data, dict) and data.get("username"):
                        return data
        except Exception:
            return None
        return None

    async def _check_subscription_token_endpoint(
        self, token: str, path_prefix: str = "/sub"
    ) -> Optional[bool]:
        """Verify whether Marzban accepts ``token`` at /<prefix>/<token>."""
        base = self.subscription_base_url()
        if not base or is_public_site_url(base):
            return None

        prefix = self._normalize_sub_prefix(path_prefix)
        url = f"{base}{prefix}/{quote(token, safe='')}"
        last_rejected = False
        try:
            async with self._session_ctx(timeout_seconds=5) as session:
                for headers in (
                    {"Accept": "text/html"},
                    {"User-Agent": "v2rayNG/1.8.0"},
                ):
                    async with session.get(url, headers=headers, allow_redirects=False) as resp:
                        if resp.status == 200:
                            return True
                        if resp.status in (400, 401, 404, 422):
                            last_rejected = True
                        else:
                            last_rejected = False
                return False if last_rejected else None
        except Exception:
            return None

    async def resolve_by_token(
        self, token: str, path_prefix: str = "/sub"
    ) -> Optional[Dict[str, Any]]:
        """Resolve a Marzban subscription token to a username, user dict, and verification status."""
        info = await self.get_subscription_info(token, path_prefix)
        if info and info.get("username"):
            username = str(info["username"]).strip()
            user = await self.get_user(username)
            return {"username": username, "user": user or info, "verified": True}

        decoded_username = decode_marzban_token(token)
        if not decoded_username:
            return None

        user = await self.get_user(decoded_username)
        actual_prefix = path_prefix
        raw_sub_url = ((user or {}).get("subscription_url") or "").strip()
        if raw_sub_url:
            sub_path = urlparse(raw_sub_url).path if "://" in raw_sub_url else raw_sub_url
            sub_path = sub_path.rstrip("/")
            if sub_path.endswith(f"/{token}"):
                return {"username": decoded_username, "user": user, "verified": True}
            if "/" in sub_path.lstrip("/"):
                actual_prefix = "/" + sub_path.lstrip("/").rsplit("/", 1)[0]

        if actual_prefix != path_prefix:
            info = await self.get_subscription_info(token, actual_prefix)
            if info and info.get("username"):
                username = str(info["username"]).strip()
                if username != decoded_username:
                    user = await self.get_user(username)
                return {"username": username, "user": user or info, "verified": True}

        endpoint_ok = await self._check_subscription_token_endpoint(token, actual_prefix)
        return {"username": decoded_username, "user": user, "verified": endpoint_ok}

    async def get_subscription_url(self, username: str) -> Optional[str]:
        """Get the real subscription link for a user.

        Prefers the token-based link returned by Marzban (the same one shown in
        the panel), so users never get a link that depends on our username routes.
        """
        user = await self.get_user(username)
        if user:
            sub_url = (user.get("subscription_url") or "").strip()
            if sub_url:
                parsed = urlparse(sub_url)
                # Marzban already returns a complete URL — keep it untouched
                if parsed.scheme and parsed.netloc:
                    return sub_url
                path = sub_url if sub_url.startswith("/") else "/" + sub_url
                prefix = settings.subscription_url_prefix.rstrip("/")
                return f"{prefix}{path}"

        # Fallback: site proxy by username (works only for DB-registered subs)
        if settings.use_site_subscription and settings.site_domain:
            return f"{settings.site_domain.rstrip('/')}/sub/{username}"
        return None

    # ── System ───────────────────────────────────────────────

    async def get_nodes(self) -> list[dict]:
        return await self._request("GET", "/nodes")

    async def get_system_stats(self) -> Dict[str, Any]:
        """Get system-wide stats."""
        return await self._request("GET", "/system")

    async def get_inbounds(self) -> Dict[str, Any]:
        """Get configured inbounds."""
        return await self._request("GET", "/inbounds")

    async def health_check(self) -> bool:
        """Check if Marzban is reachable."""
        try:
            await self._get_token()
            return True
        except Exception as e:
            logger.error("Marzban health check failed")
            return False


# Global instance
marzban = MarzbanAPI()
