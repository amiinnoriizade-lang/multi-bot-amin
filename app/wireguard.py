"""Panel-side WireGuard key generation and safe client config rendering."""
from __future__ import annotations

import base64
import ipaddress
import re

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey


_ENDPOINT_RE = re.compile(r"^(?:\[[0-9A-Fa-f:]+\]|[A-Za-z0-9.-]+):([0-9]{1,5})$")
_DNS_LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")


def _key(value: str, label: str) -> str:
    try:
        raw = base64.b64decode(str(value or ""), validate=True)
    except Exception as exc:
        raise ValueError(f"Invalid WireGuard {label}.") from exc
    if len(raw) != 32:
        raise ValueError(f"Invalid WireGuard {label} length.")
    return str(value)


def generate_wireguard_keypair() -> tuple[str, str]:
    """Return base64 private/public X25519 keys in WireGuard's 32-byte format."""
    private = X25519PrivateKey.generate()
    private_raw = private.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_raw = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return (
        base64.b64encode(private_raw).decode("ascii"),
        base64.b64encode(public_raw).decode("ascii"),
    )


def render_wireguard_client_config(private_key: str, peer: dict) -> str:
    """Render a full-tunnel WireGuard config after validating every interpolated field."""
    private_key = _key(private_key, "private key")
    server_key = _key(peer.get("server_public_key", ""), "server public key")
    address = str(peer.get("address") or "").strip()
    try:
        parsed_address = ipaddress.ip_interface(address)
    except ValueError as exc:
        raise ValueError("Invalid WireGuard client address.") from exc
    if str(parsed_address) != address or parsed_address.network.prefixlen not in (32, 128):
        raise ValueError("WireGuard client address must be a canonical /32 or /128 host address.")

    endpoint = str(peer.get("endpoint") or "").strip()
    match = _ENDPOINT_RE.fullmatch(endpoint)
    if not match or not 1 <= int(match.group(1)) <= 65535:
        raise ValueError("Invalid WireGuard endpoint.")

    dns = str(peer.get("dns") or "1.1.1.1").strip()
    if not dns or any(ch in dns for ch in "\r\n"):
        raise ValueError("Invalid WireGuard DNS.")
    dns_values = [item.strip() for item in dns.split(",")]
    if not dns_values or any(not item for item in dns_values):
        raise ValueError("Invalid WireGuard DNS.")
    for item in dns_values:
        try:
            ipaddress.ip_address(item)
        except ValueError:
            if not _DNS_LABEL_RE.fullmatch(item):
                raise ValueError("Invalid WireGuard DNS.")

    return (
        "[Interface]\n"
        f"PrivateKey = {private_key}\n"
        f"Address = {address}\n"
        f"DNS = {', '.join(dns_values)}\n\n"
        "[Peer]\n"
        f"PublicKey = {server_key}\n"
        "AllowedIPs = 0.0.0.0/0, ::/0\n"
        f"Endpoint = {endpoint}\n"
        "PersistentKeepalive = 25\n"
    )


def wireguard_public_key(private_key: str) -> str:
    """Derive and return the canonical public key for a stored client private key."""
    private_key = _key(private_key, "private key")
    raw = base64.b64decode(private_key, validate=True)
    private = X25519PrivateKey.from_private_bytes(raw)
    public_raw = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return base64.b64encode(public_raw).decode("ascii")
