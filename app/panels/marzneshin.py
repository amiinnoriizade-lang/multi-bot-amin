"""Native Marzneshin REST API client.

Marzneshin is not Marzban: it authenticates at /api/admins/token and manages
users through /api/users with service_ids and expire_strategy fields.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

import httpx


class MarzneshinError(RuntimeError):
    """Marzneshin rejected an API operation or returned an invalid response."""


class MarzneshinClient:
    def __init__(self, base_url: str, username: str, password: str, *,
                 verify_tls: bool = True, timeout: float = 25.0,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = str(base_url).strip().rstrip("/")
        self.username, self.password = str(username), str(password)
        if not self.base_url.startswith("https://") or not self.base_url[8:].split("/", 1)[0]:
            raise ValueError("Marzneshin base URL must use HTTPS.")
        if not verify_tls:
            raise ValueError("TLS verification cannot be disabled for Marzneshin.")
        self.http = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout), verify=True, follow_redirects=False,
            transport=transport, headers={"Accept": "application/json"},
        )
        self._token: str | None = None

    async def close(self) -> None:
        await self.http.aclose()

    async def _decode(self, response: httpx.Response) -> Any:
        if response.status_code in (301, 302, 307, 308):
            raise MarzneshinError("Marzneshin redirected an API request; verify the base URL.")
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
            raise MarzneshinError(
                f"Marzneshin API HTTP {response.status_code}" +
                (f": {detail[:400]}" if detail else "")
            ) from exc
        if response.status_code == 204 or not response.content:
            return None
        if "json" not in response.headers.get("content-type", "").lower():
            raise MarzneshinError("Marzneshin returned a non-JSON API response.")
        try:
            return response.json()
        except ValueError as exc:
            raise MarzneshinError("Marzneshin returned malformed JSON.") from exc

    async def login(self) -> str:
        response = await self.http.post(
            self.base_url + "/api/admins/token",
            data={"username": self.username, "password": self.password,
                  "grant_type": "password"},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        payload = await self._decode(response)
        token = payload.get("access_token") if isinstance(payload, dict) else None
        if not isinstance(token, str) or not token:
            raise MarzneshinError("Marzneshin login did not return an access token.")
        self._token = token
        return token

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:
        if not self._token:
            await self.login()
        headers = dict(kwargs.pop("headers", {}) or {})
        headers["Authorization"] = f"Bearer {self._token}"
        response = await self.http.request(method, self.base_url + path,
                                           headers=headers, **kwargs)
        if response.status_code == 401:
            self._token = None
            await self.login()
            headers["Authorization"] = f"Bearer {self._token}"
            response = await self.http.request(method, self.base_url + path,
                                               headers=headers, **kwargs)
        return await self._decode(response)

    @staticmethod
    def _username(value: str) -> str:
        name = str(value).strip()
        if not re.fullmatch(r"[A-Za-z0-9_]{3,32}", name):
            raise ValueError("Marzneshin username must be 3-32 letters, digits or underscores.")
        return quote(name, safe="")

    async def get_user(self, username: str) -> dict[str, Any]:
        name = self._username(username)
        payload = await self.request("GET", f"/api/users/{name}")
        if not isinstance(payload, dict) or str(payload.get("username", "")).casefold() != str(username).casefold():
            raise MarzneshinError("Marzneshin user lookup returned an unexpected record.")
        return payload

    async def create_user(self, payload: dict[str, Any]) -> dict[str, Any]:
        result = await self.request("POST", "/api/users", json=payload)
        if not isinstance(result, dict) or str(result.get("username", "")).casefold() != str(payload.get("username", "")).casefold():
            raise MarzneshinError("Marzneshin create response did not confirm the requested username.")
        return result

    async def modify_user(self, username: str, changes: dict[str, Any]) -> dict[str, Any]:
        name = self._username(username)
        payload = {"username": str(username), **changes}
        # UserModify inherits required expiry fields from UserCreate. For a
        # quota/status-only update, carry forward the current expiry strategy.
        if "expire_strategy" not in payload:
            current = await self.get_user(username)
            payload["expire_strategy"] = current.get("expire_strategy") or "never"
            if payload["expire_strategy"] == "fixed_date":
                payload["expire_date"] = current.get("expire_date")
            elif payload["expire_strategy"] == "start_on_first_use":
                payload["usage_duration"] = current.get("usage_duration")
                payload["activation_deadline"] = current.get("activation_deadline")
        result = await self.request("PUT", f"/api/users/{name}", json=payload)
        if not isinstance(result, dict) or str(result.get("username", "")).casefold() != str(username).casefold():
            raise MarzneshinError("Marzneshin modify response did not confirm the requested user.")
        return result

    async def delete_user(self, username: str) -> Any:
        return await self.request("DELETE", f"/api/users/{self._username(username)}")

    async def set_user_enabled(self, username: str, enabled: bool) -> dict[str, Any]:
        action = "enable" if enabled else "disable"
        result = await self.request("POST", f"/api/users/{self._username(username)}/{action}")
        if not isinstance(result, dict) or str(result.get("username", "")).casefold() != str(username).casefold():
            raise MarzneshinError("Marzneshin status response did not confirm the requested user.")
        return result
