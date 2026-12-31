"""Native Remnawave v3.4.x API client (API token or admin JWT, numeric user IDs)."""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

import httpx


class RemnawaveError(RuntimeError):
    """Remnawave rejected an API operation or returned an invalid response."""


class RemnawaveClient:
    def __init__(self, base_url: str, username: str = "", password: str = "", *,
                 api_token: str = "", verify_tls: bool = True, timeout: float = 25.0,
                 caddy_auth_key: str = "", transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = str(base_url).strip().rstrip("/")
        self.username, self.password = str(username), str(password)
        self.api_token = str(api_token).strip()
        self.caddy_auth_key = str(caddy_auth_key).strip()
        if not self.api_token and (not self.username or not self.password):
            raise ValueError("Remnawave requires an API token or admin username and password.")
        if not self.base_url.startswith("https://") or not self.base_url[8:].split("/", 1)[0]:
            raise ValueError("Remnawave base URL must use HTTPS.")
        if not verify_tls:
            raise ValueError("TLS verification cannot be disabled for Remnawave.")
        self.http = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout), verify=True, follow_redirects=False,
            transport=transport, headers={"Accept": "application/json"},
        )
        self._token: str | None = None

    async def close(self) -> None:
        await self.http.aclose()

    async def _decode(self, response: httpx.Response) -> Any:
        if response.status_code in (301, 302, 307, 308):
            raise RemnawaveError("Remnawave redirected an API request; verify the base URL.")
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            detail = ""
            try:
                payload = response.json()
                if isinstance(payload, dict):
                    detail = str(payload.get("message") or payload.get("error") or "")
                    if not detail and isinstance(payload.get("response"), dict):
                        detail = str(payload["response"].get("message") or "")
            except ValueError:
                pass
            raise RemnawaveError(
                f"Remnawave API HTTP {response.status_code}" +
                (f": {detail[:400]}" if detail else "")
            ) from exc
        if response.status_code == 204 or not response.content:
            return None
        if "json" not in response.headers.get("content-type", "").lower():
            raise RemnawaveError("Remnawave returned a non-JSON API response.")
        try:
            return response.json()
        except ValueError as exc:
            raise RemnawaveError("Remnawave returned malformed JSON.") from exc

    @staticmethod
    def _response_user(payload: Any) -> dict[str, Any]:
        user = payload.get("response") if isinstance(payload, dict) else None
        if not isinstance(user, dict):
            raise RemnawaveError("Remnawave response did not contain a user object.")
        return user

    async def login(self) -> str:
        # API tokens are created in Dashboard → Remnawave Settings → API Tokens.
        # They are distinct from admin JWTs returned by /api/auth/login.
        if self.api_token:
            self._token = self.api_token
            return self._token
        response = await self.http.post(
            self.base_url + "/api/auth/login",
            json={"username": self.username, "password": self.password},
            headers={"X-Api-Key": self.caddy_auth_key} if self.caddy_auth_key else None,
        )
        payload = await self._decode(response)
        token = (payload.get("response") or {}).get("accessToken") if isinstance(payload, dict) else None
        if not isinstance(token, str) or not token:
            raise RemnawaveError("Remnawave login did not return response.accessToken.")
        self._token = token
        return token

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:
        if not self._token:
            await self.login()
        headers = dict(kwargs.pop("headers", {}) or {})
        headers["Authorization"] = f"Bearer {self._token}"
        if self.caddy_auth_key:
            headers["X-Api-Key"] = self.caddy_auth_key
        response = await self.http.request(method, self.base_url + path,
                                           headers=headers, **kwargs)
        if response.status_code == 401 and not self.api_token:
            self._token = None
            await self.login()
            headers["Authorization"] = f"Bearer {self._token}"
            if self.caddy_auth_key:
                headers["X-Api-Key"] = self.caddy_auth_key
            response = await self.http.request(method, self.base_url + path,
                                               headers=headers, **kwargs)
        return await self._decode(response)

    @staticmethod
    def _username(value: str) -> str:
        name = str(value).strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{3,36}", name):
            raise ValueError("Remnawave username must be 3-36 letters, digits, underscores or dashes.")
        return quote(name, safe="")

    @staticmethod
    def _user_id(value: str | int) -> int:
        if isinstance(value, bool):
            raise ValueError("Remnawave user ID must be a positive integer.")
        try:
            result = int(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("Remnawave user ID must be a positive integer.") from exc
        if result <= 0 or str(result) != str(value).strip():
            raise ValueError("Remnawave user ID must be a positive integer.")
        return result

    async def get_user(self, user_id: str | int) -> dict[str, Any]:
        path = f"/api/users/{self._user_id(user_id)}"
        user = self._response_user(await self.request("GET", path))
        if not user.get("id") or not user.get("username"):
            raise RemnawaveError("Remnawave user lookup returned an incomplete identity.")
        return user

    async def get_user_by_username(self, username: str) -> dict[str, Any]:
        path = f"/api/users/by-username/{self._username(username)}"
        user = self._response_user(await self.request("GET", path))
        if str(user.get("username", "")).casefold() != str(username).casefold() or not user.get("id"):
            raise RemnawaveError("Remnawave username lookup returned an unexpected record.")
        return user

    async def create_user(self, payload: dict[str, Any]) -> dict[str, Any]:
        result = self._response_user(await self.request("POST", "/api/users", json=payload))
        if str(result.get("username", "")).casefold() != str(payload.get("username", "")).casefold():
            raise RemnawaveError("Remnawave create response did not confirm the requested username.")
        if not result.get("id"):
            raise RemnawaveError("Remnawave create response did not return a numeric user ID.")
        return result

    async def update_user(self, username: str, changes: dict[str, Any]) -> dict[str, Any]:
        self._username(username)
        payload = {"username": str(username), **changes}
        result = self._response_user(await self.request("PATCH", "/api/users", json=payload))
        if str(result.get("username", "")).casefold() != str(username).casefold():
            raise RemnawaveError("Remnawave update response did not confirm the requested username.")
        return result

    async def set_user_enabled(self, user_id: str | int, enabled: bool) -> dict[str, Any]:
        action = "enable" if enabled else "disable"
        result = self._response_user(await self.request(
            "POST", f"/api/users/{self._user_id(user_id)}/actions/{action}"
        ))
        if int(result.get("id") or 0) != self._user_id(user_id):
            raise RemnawaveError("Remnawave status response did not confirm the requested user.")
        return result

    async def delete_user(self, user_id: str | int) -> Any:
        return await self.request("DELETE", f"/api/users/{self._user_id(user_id)}")
