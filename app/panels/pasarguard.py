"""Native PasarGuard Panel REST client.

This module models Pasarguard users/groups natively rather than pretending
that they are X-UI inbounds/clients. Sales and account lifecycle workflows use
this API through the native panel adapter when a PasarGuard instance is mapped.
"""
from __future__ import annotations

from typing import Any

import httpx


class PasarGuardError(RuntimeError):
    """A rejected or malformed PasarGuard API operation."""


class PasarGuardClient:
    def __init__(
        self,
        base_url: str,
        username: str = "",
        password: str = "",
        *,
        api_key: str = "",
        verify_tls: bool = True,
        timeout: float = 25.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.base_url = str(base_url).strip().rstrip("/")
        self.username = str(username)
        self.password = str(password)
        self.api_key = str(api_key).strip()
        if not self.base_url.startswith(("https://", "http://")):
            raise ValueError("PasarGuard URL must include http:// or https://")
        if self.base_url.startswith("http://") and verify_tls:
            # Local/test deployments may explicitly disable TLS verification.
            raise ValueError("Use HTTPS for PasarGuard when TLS verification is enabled.")
        self.http = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout),
            verify=verify_tls,
            follow_redirects=False,
            transport=transport,
            headers={"Accept": "application/json"},
        )
        self._token: str | None = None

    async def close(self) -> None:
        await self.http.aclose()

    async def _decode(self, response: httpx.Response) -> Any:
        if response.status_code in (301, 302, 307, 308):
            raise PasarGuardError("PasarGuard redirected the API request; check the panel base URL.")
        if response.status_code == 404:
            raise PasarGuardError("PasarGuard API endpoint returned 404; check the installed panel version.")
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            detail = ""
            try:
                payload = response.json()
                if isinstance(payload, dict):
                    detail = str(payload.get("detail") or payload.get("message") or "")
            except ValueError:
                pass
            raise PasarGuardError(
                f"PasarGuard API HTTP {response.status_code}"
                + (f": {detail[:500]}" if detail else "")
            ) from exc
        if response.status_code == 204 or not response.content:
            return None
        content_type = response.headers.get("content-type", "").lower()
        if "json" not in content_type:
            raise PasarGuardError(f"PasarGuard returned a non-JSON API response ({content_type or 'unknown'}).")
        try:
            return response.json()
        except ValueError as exc:
            raise PasarGuardError("PasarGuard returned malformed JSON.") from exc

    async def login(self) -> str:
        if self.api_key:
            self._token = self.api_key
            return self.api_key
        if not self.username or not self.password:
            raise PasarGuardError("PasarGuard requires an API key or admin username/password.")
        response = await self.http.post(
            self.base_url + "/api/admin/token",
            data={
                "username": self.username,
                "password": self.password,
                "grant_type": "password",
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        payload = await self._decode(response)
        token = payload.get("access_token") if isinstance(payload, dict) else None
        if not isinstance(token, str) or not token:
            raise PasarGuardError("PasarGuard login did not return an access_token.")
        self._token = token
        return token

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:
        if not self._token:
            await self.login()
        headers = dict(kwargs.pop("headers", {}) or {})
        if self.api_key:
            headers["X-Api-Key"] = self.api_key
        else:
            headers["Authorization"] = f"Bearer {self._token}"
        response = await self.http.request(method, self.base_url + path, headers=headers, **kwargs)
        if response.status_code == 401:
            self._token = None
            await self.login()
            if self.api_key:
                headers["X-Api-Key"] = self.api_key
            else:
                headers["Authorization"] = f"Bearer {self._token}"
            response = await self.http.request(method, self.base_url + path, headers=headers, **kwargs)
        return await self._decode(response)

    async def list_groups(self) -> list[dict[str, Any]]:
        payload = await self.request("GET", "/api/groups")
        rows = payload.get("groups") if isinstance(payload, dict) else payload
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise PasarGuardError("PasarGuard returned an invalid groups collection.")
        return rows

    async def list_users(self, *, offset: int = 0, limit: int = 100, load_sub: bool = True) -> dict[str, Any]:
        if offset < 0 or not 1 <= limit <= 500:
            raise ValueError("Invalid PasarGuard pagination values.")
        payload = await self.request(
            "GET", "/api/users",
            params={"offset": offset, "limit": limit, "load_sub": str(bool(load_sub)).lower()},
        )
        if not isinstance(payload, dict) or not isinstance(payload.get("users"), list):
            raise PasarGuardError("PasarGuard returned an invalid users collection.")
        if any(not isinstance(row, dict) for row in payload["users"]):
            raise PasarGuardError("PasarGuard returned a malformed user record.")
        return payload

    async def get_user(self, user_id: int) -> dict[str, Any]:
        if int(user_id) <= 0:
            raise ValueError("PasarGuard user ID must be positive.")
        payload = await self.request("GET", f"/api/user/by-id/{int(user_id)}")
        if not isinstance(payload, dict) or int(payload.get("id") or 0) != int(user_id):
            raise PasarGuardError("PasarGuard user lookup returned an unexpected record.")
        return payload


    async def get_user_by_username(self, username: str) -> dict[str, Any]:
        """Read a user through PasarGuard's explicit username lookup route."""
        from urllib.parse import quote

        username = str(username).strip()
        if not username:
            raise ValueError("PasarGuard username is required.")
        payload = await self.request(
            "GET", "/api/user/by-username/" + quote(username, safe="")
        )
        if not isinstance(payload, dict) or str(payload.get("username") or "").casefold() != username.casefold():
            raise PasarGuardError("PasarGuard username lookup returned an unexpected record.")
        return payload

    async def get_subscription_url(self, user_id: int) -> str:
        """Return the panel-issued subscription URL; never synthesize a token."""
        user = await self.get_user(user_id)
        value = user.get("subscription_url")
        if not isinstance(value, str) or not value.strip():
            raise PasarGuardError("PasarGuard did not return a subscription URL for this user.")
        return value.strip()

    async def create_user(
        self,
        *,
        username: str,
        group_ids: list[int],
        data_limit: int,
        expire: str | int,
        proxy_settings: dict[str, Any] | None = None,
        hwid_limit: int | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        username = str(username).strip()
        if not isinstance(group_ids, list):
            raise ValueError("group_ids must be a list of PasarGuard group IDs.")
        ids = sorted({int(value) for value in group_ids})
        import re
        if not re.fullmatch(r"[A-Za-z0-9_]{3,32}", username):
            raise ValueError("PasarGuard usernames must be 3-32 characters: letters, digits or underscores.")
        if not ids or any(value <= 0 for value in ids):
            raise ValueError("At least one valid PasarGuard group ID is required.")
        if isinstance(data_limit, bool) or int(data_limit) < 0:
            raise ValueError("PasarGuard data_limit must be a non-negative byte count; 0 means unlimited.")
        body: dict[str, Any] = {
            "username": username,
            "group_ids": ids,
            "proxy_settings": proxy_settings or {},
            "expire": int(expire) if isinstance(expire, int) else str(expire),
            "data_limit": int(data_limit),
            "data_limit_reset_strategy": "no_reset",
            "status": "active",
        }
        if hwid_limit is not None:
            if int(hwid_limit) <= 0:
                raise ValueError("hwid_limit must be positive.")
            body["hwid_limit"] = int(hwid_limit)
        if note:
            body["note"] = str(note)[:500]
        payload = await self.request("POST", "/api/user", json=body)
        if not isinstance(payload, dict) or not payload.get("id") or payload.get("username") != username:
            raise PasarGuardError("PasarGuard did not confirm the created user record.")
        return payload

    async def modify_user(self, user_id: int, changes: dict[str, Any]) -> dict[str, Any]:
        if int(user_id) <= 0 or not isinstance(changes, dict) or not changes:
            raise ValueError("A valid user ID and non-empty changes are required.")
        allowed = {
            "group_ids", "proxy_settings", "expire", "data_limit",
            "data_limit_reset_strategy", "status", "hwid_limit", "note",
            "on_hold_expire_duration", "on_hold_timeout", "auto_delete_in_days", "next_plan",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise ValueError("Unsupported PasarGuard user fields: " + ", ".join(sorted(unknown)))
        payload = await self.request(
            "PUT", f"/api/user/by-id/{int(user_id)}", json=changes
        )
        if not isinstance(payload, dict) or int(payload.get("id") or 0) != int(user_id):
            raise PasarGuardError("PasarGuard did not confirm the updated user record.")
        return payload


    async def set_user_enabled(self, user_id: int, enabled: bool) -> dict[str, Any]:
        if int(user_id) <= 0:
            raise ValueError("PasarGuard user ID must be positive.")
        payload = await self.request(
            "PUT",
            f"/api/user/by-id/{int(user_id)}/disabled",
            json={"disabled": not bool(enabled)},
        )
        expected = "active" if enabled else "disabled"
        if not isinstance(payload, dict) or int(payload.get("id") or 0) != int(user_id) or payload.get("status") != expected:
            raise PasarGuardError("PasarGuard did not confirm the requested user status.")
        return payload

    async def add_user_quota(self, user_id: int, additional_bytes: int) -> dict[str, Any]:
        """Increase total quota without resetting used traffic or changing expiry."""
        amount = int(additional_bytes)
        if amount <= 0:
            raise ValueError("Additional quota must be a positive number of bytes.")
        current = await self.get_user(user_id)
        current_limit = int(current.get("data_limit") or 0)
        if current_limit == 0:
            raise PasarGuardError("This user already has unlimited traffic; a quota top-up is not applicable.")
        new_limit = current_limit + amount
        old_used = int(current.get("used_traffic") or 0)
        old_expire = current.get("expire")
        updated = await self.modify_user(user_id, {"data_limit": new_limit})
        if int(updated.get("data_limit") or 0) != new_limit:
            raise PasarGuardError("PasarGuard did not confirm the increased data limit.")
        if int(updated.get("used_traffic") or 0) != old_used:
            raise PasarGuardError("PasarGuard changed used traffic during quota update; manual review is required.")
        if updated.get("expire") != old_expire:
            raise PasarGuardError("PasarGuard changed expiry during quota update; manual review is required.")
        return updated

    async def extend_user_expiry(self, user_id: int, additional_seconds: int) -> dict[str, Any]:
        """Extend expiry from max(current expiry, now), preserving quota and usage."""
        from datetime import datetime, timedelta, timezone

        seconds = int(additional_seconds)
        if seconds <= 0:
            raise ValueError("Additional expiry must be a positive number of seconds.")
        current = await self.get_user(user_id)
        raw_expire = current.get("expire")
        if raw_expire in (None, 0, "0", ""):
            raise PasarGuardError("This user has unlimited expiry; renewal is not applicable.")
        try:
            expiry = datetime.fromisoformat(str(raw_expire).replace("Z", "+00:00"))
        except ValueError as exc:
            raise PasarGuardError("PasarGuard returned an invalid expiry timestamp.") from exc
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        new_expiry = max(expiry.astimezone(timezone.utc), now) + timedelta(seconds=seconds)
        old_limit = int(current.get("data_limit") or 0)
        old_used = int(current.get("used_traffic") or 0)
        updated = await self.modify_user(user_id, {"expire": new_expiry.isoformat()})
        if int(updated.get("data_limit") or 0) != old_limit or int(updated.get("used_traffic") or 0) != old_used:
            raise PasarGuardError("PasarGuard changed quota or usage during renewal; manual review is required.")
        return updated


    async def delete_user(self, user_id: int) -> None:
        if int(user_id) <= 0:
            raise ValueError("PasarGuard user ID must be positive.")
        await self.request("DELETE", f"/api/user/by-id/{int(user_id)}")

    async def verify_compatibility(self) -> dict[str, Any]:
        """Read-only connection check; never creates or mutates a panel object."""
        await self.login()
        groups = await self.list_groups()
        users = await self.list_users(offset=0, limit=1, load_sub=False)
        return {
            "ok": True,
            "panel": "PasarGuard",
            "groups": len(groups),
            "users_total": int(users.get("total") or 0),
        }
