"""Authenticated client for a separately hosted Multi-Bot Linux Node Agent."""
from __future__ import annotations

import hashlib
import ssl
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx


class NodeAgentError(RuntimeError):
    pass


class NodeAgentClient:
    def __init__(self, base_url: str, token: str, *, ca_cert: str,
                 certificate_sha256: str, timeout: float = 10.0):
        self.base_url = str(base_url or "").strip().rstrip("/")
        self.token = str(token or "")
        self.ca_cert = str(ca_cert or "")
        self.fingerprint = str(certificate_sha256 or "").replace(":", "").lower()
        if not self.base_url.startswith("https://"):
            raise ValueError("Node Agent connections require HTTPS.")
        if len(self.token) < 32:
            raise ValueError("Node Agent token must contain at least 32 characters.")
        if not Path(self.ca_cert).is_file():
            raise ValueError("A readable Node Agent CA/certificate file is required.")
        if len(self.fingerprint) != 64 or any(c not in "0123456789abcdef" for c in self.fingerprint):
            raise ValueError("Node Agent certificate SHA-256 fingerprint must be 64 hexadecimal characters.")
        try:
            pem = Path(self.ca_cert).read_text(encoding="ascii")
            der = ssl.PEM_cert_to_DER_cert(pem)
        except Exception as exc:
            raise ValueError("Node Agent certificate file must contain a PEM certificate.") from exc
        actual = hashlib.sha256(der).hexdigest()
        if actual != self.fingerprint:
            raise ValueError("Node Agent certificate fingerprint does not match the pinned value.")
        self._http = httpx.AsyncClient(
            base_url=self.base_url,
            verify=self.ca_cert,
            timeout=httpx.Timeout(timeout),
            headers={"Authorization": "Bearer " + self.token,
                     "Accept": "application/json"},
            follow_redirects=False,
        )

    def _verify_response_certificate(self, response: httpx.Response) -> None:
        """Pin the certificate actually presented by the TLS peer, not just the local CA file."""
        try:
            stream = response.extensions["network_stream"]
            ssl_object = stream.get_extra_info("ssl_object")
            peer_der = ssl_object.getpeercert(binary_form=True)
        except Exception as exc:
            raise NodeAgentError("Could not verify the Node Agent TLS peer certificate.") from exc
        if not peer_der or not hashlib.sha256(peer_der).hexdigest() == self.fingerprint:
            raise NodeAgentError("Node Agent TLS certificate fingerprint mismatch.")

    async def _request(self, method: str, path: str, *, json: dict[str, Any] | None = None):
        try:
            response = await self._http.request(method, path, json=json)
        except httpx.HTTPError as exc:
            raise NodeAgentError("Node Agent transport/TLS request failed.") from exc
        self._verify_response_certificate(response)
        if response.status_code >= 400:
            try:
                detail = response.json().get("error", "request rejected")
            except Exception:
                detail = "request rejected"
            raise NodeAgentError(f"Node Agent returned HTTP {response.status_code}: {detail}")
        try:
            value = response.json()
        except ValueError as exc:
            raise NodeAgentError("Node Agent returned invalid JSON.") from exc
        if not isinstance(value, dict):
            raise NodeAgentError("Node Agent returned an invalid response shape.")
        return value

    async def health(self):
        return await self._request("GET", "/v1/health")

    async def capabilities(self):
        return await self._request("GET", "/v1/capabilities")

    async def list_wireguard_peers(self):
        value = await self._request("GET", "/v1/wireguard/peers")
        items = value.get("items")
        if not isinstance(items, list):
            raise NodeAgentError("Node Agent peer list is malformed.")
        return items

    async def provision_wireguard_peer(self, *, name: str, public_key: str,
                                       quota_bytes: int, expires_at_ms: int):
        value = await self._request("POST", "/v1/wireguard/provision",
                                    json={"name": name, "public_key": public_key,
                                          "quota_bytes": int(quota_bytes),
                                          "expires_at_ms": int(expires_at_ms)})
        peer = value.get("peer")
        required = ("peer_id", "public_key", "address", "endpoint", "server_public_key",
                    "quota_bytes", "expires_at_ms")
        if not isinstance(peer, dict) or any(
            not str(peer.get(k) or "").strip() for k in required
        ):
            raise NodeAgentError("Node Agent provision response is incomplete.")
        if str(peer["public_key"]) != str(public_key):
            raise NodeAgentError("Node Agent returned a different WireGuard public key.")
        if int(peer["quota_bytes"]) != int(quota_bytes) or int(peer["expires_at_ms"]) != int(expires_at_ms):
            raise NodeAgentError("Node Agent returned different quota or expiry limits.")
        return peer

    async def create_wireguard_peer(self, *, name: str, public_key: str, allowed_ip: str):
        return await self._request("POST", "/v1/wireguard/peers",
                                   json={"name": name, "public_key": public_key,
                                         "allowed_ip": allowed_ip})

    async def update_wireguard_peer_limits(self, peer_id: str, *,
                                            quota_bytes: int, expires_at_ms: int,
                                            reset_usage: bool = False):
        value = await self._request(
            "PATCH", "/v1/wireguard/peers/" + quote(str(peer_id), safe=""),
            json={"quota_bytes": int(quota_bytes),
                  "expires_at_ms": int(expires_at_ms),
                  "reset_usage": bool(reset_usage)},
        )
        peer = value.get("peer")
        if not isinstance(peer, dict):
            raise NodeAgentError("Node Agent limits response is malformed.")
        if int(peer.get("quota_bytes", -1)) != int(quota_bytes):
            raise NodeAgentError("Node Agent did not confirm the requested quota.")
        if int(peer.get("expires_at_ms", -1)) != int(expires_at_ms):
            raise NodeAgentError("Node Agent did not confirm the requested expiry.")
        return peer

    async def set_wireguard_peer_enabled(self, peer_id: str, enabled: bool):
        value = await self._request(
            "PATCH", "/v1/wireguard/peers/" + quote(str(peer_id), safe=""),
            json={"enabled": bool(enabled)},
        )
        peer = value.get("peer")
        if not isinstance(peer, dict) or bool(peer.get("enabled")) is not bool(enabled):
            raise NodeAgentError("Node Agent peer state response is malformed.")
        return peer

    async def delete_wireguard_peer(self, peer_id: str):
        value = await self._request("DELETE", "/v1/wireguard/peers/" + quote(str(peer_id), safe=""))
        if not isinstance(value.get("deleted"), bool):
            raise NodeAgentError("Node Agent delete response is malformed.")
        return value["deleted"]

    async def close(self):
        await self._http.aclose()
