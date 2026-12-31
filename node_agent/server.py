"""Minimal, authenticated WireGuard node agent for Multi-Bot.

This service exposes only fixed peer-management operations; it never accepts
shell commands, private keys, arbitrary paths, or arbitrary interface names.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import sqlite3
import subprocess
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
import ssl

NAME_RE = re.compile(r"^[A-Za-z0-9_.@-]{1,64}$")
PUBKEY_RE = re.compile(r"^[A-Za-z0-9+/]{42}[AEIMQUYcgkosw048]=$")


class AgentError(Exception):
    pass


class Settings:
    def __init__(self) -> None:
        self.token = os.environ.get("NODE_AGENT_TOKEN", "")
        self.listen = os.environ.get("NODE_AGENT_LISTEN", "127.0.0.1:8787")
        self.cert = os.environ.get("NODE_AGENT_TLS_CERT", "")
        self.key = os.environ.get("NODE_AGENT_TLS_KEY", "")
        self.db = os.environ.get("NODE_AGENT_DB", "/var/lib/multi-bot-node/agent.sqlite3")
        self.interface = os.environ.get("NODE_AGENT_WG_INTERFACE", "wg0")
        self.allowed = [
            ipaddress.ip_network(x.strip(), strict=False)
            for x in os.environ.get("NODE_AGENT_ALLOWED_CIDRS", "").split(",")
            if x.strip()
        ]
        self.endpoint = os.environ.get("NODE_AGENT_WG_ENDPOINT", "")
        self.server_address = os.environ.get("NODE_AGENT_WG_SERVER_ADDRESS", "")
        self.dns = os.environ.get("NODE_AGENT_WG_DNS", "1.1.1.1")

        if len(self.token) < 32:
            raise AgentError("NODE_AGENT_TOKEN must contain at least 32 characters.")
        if not self.cert or not self.key or not Path(self.cert).is_file() or not Path(self.key).is_file():
            raise AgentError("A readable TLS certificate and private key are required.")
        if not self.allowed:
            raise AgentError("NODE_AGENT_ALLOWED_CIDRS must restrict access to panel source IPs.")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,15}", self.interface):
            raise AgentError("Invalid WireGuard interface name.")
        if not self.endpoint or not self.server_address:
            raise AgentError("WireGuard endpoint and server address are required.")
        host, sep, port = self.listen.rpartition(":")
        if not sep or not host or not port.isdigit() or not 1 <= int(port) <= 65535:
            raise AgentError("NODE_AGENT_LISTEN must be host:port.")
        self.host, self.port = host.strip("[]"), int(port)


class Store:
    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS wg_peers(
                    peer_id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE,
                    public_key TEXT NOT NULL UNIQUE, allowed_ip TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
                    quota_bytes INTEGER NOT NULL DEFAULT 0,
                    expires_at_ms INTEGER NOT NULL DEFAULT 0,
                    rx_bytes_total INTEGER NOT NULL DEFAULT 0,
                    tx_bytes_total INTEGER NOT NULL DEFAULT 0,
                    last_rx_bytes INTEGER NOT NULL DEFAULT 0,
                    last_tx_bytes INTEGER NOT NULL DEFAULT 0,
                    expired INTEGER NOT NULL DEFAULT 0 CHECK(expired IN (0,1))
                )
            """)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(wg_peers)")}
            migrations = {
                "enabled": "INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1))",
                "quota_bytes": "INTEGER NOT NULL DEFAULT 0",
                "expires_at_ms": "INTEGER NOT NULL DEFAULT 0",
                "rx_bytes_total": "INTEGER NOT NULL DEFAULT 0",
                "tx_bytes_total": "INTEGER NOT NULL DEFAULT 0",
                "last_rx_bytes": "INTEGER NOT NULL DEFAULT 0",
                "last_tx_bytes": "INTEGER NOT NULL DEFAULT 0",
                "expired": "INTEGER NOT NULL DEFAULT 0 CHECK(expired IN (0,1))",
            }
            for column, definition in migrations.items():
                if column not in columns:
                    db.execute(f"ALTER TABLE wg_peers ADD COLUMN {column} {definition}")

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def list(self) -> list[dict[str, Any]]:
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                "SELECT peer_id,name,public_key,allowed_ip,created_at,enabled,quota_bytes,expires_at_ms,rx_bytes_total,tx_bytes_total,expired FROM wg_peers ORDER BY created_at"
            )]

    def by_id(self, peer_id: str):
        with self.connect() as db:
            row = db.execute("SELECT * FROM wg_peers WHERE peer_id=?", (peer_id,)).fetchone()
            return dict(row) if row else None

    def insert(self, name: str, public_key: str, allowed_ip: str, *, quota_bytes: int = 0, expires_at_ms: int = 0):
        with self.connect() as db:
            existing = db.execute(
                "SELECT * FROM wg_peers WHERE public_key=?", (public_key,)
            ).fetchone()
            if existing:
                row = dict(existing)
                if row["name"] != name or row["allowed_ip"] != allowed_ip:
                    raise AgentError("Public key is already registered with different peer data.")
                return row, False
            if db.execute("SELECT 1 FROM wg_peers WHERE name=? OR allowed_ip=?",
                          (name, allowed_ip)).fetchone():
                raise AgentError("Peer name or allowed IP is already allocated.")
            peer_id = str(uuid.uuid4())
            db.execute(
                """INSERT INTO wg_peers
                   (peer_id,name,public_key,allowed_ip,quota_bytes,expires_at_ms)
                   VALUES(?,?,?,?,?,?)""",
                (peer_id, name, public_key, allowed_ip, int(quota_bytes), int(expires_at_ms)),
            )
            row = db.execute("SELECT * FROM wg_peers WHERE peer_id=?", (peer_id,)).fetchone()
            return dict(row), True

    def update_usage(self, peer_id: str, rx_total: int, tx_total: int, rx_now: int, tx_now: int) -> bool:
        with self.connect() as db:
            cur = db.execute(
                """UPDATE wg_peers SET rx_bytes_total=?,tx_bytes_total=?,
                   last_rx_bytes=?,last_tx_bytes=? WHERE peer_id=?""",
                (int(rx_total), int(tx_total), int(rx_now), int(tx_now), peer_id),
            )
            return cur.rowcount == 1

    def mark_expired(self, peer_id: str) -> bool:
        with self.connect() as db:
            cur = db.execute(
                "UPDATE wg_peers SET enabled=0,expired=1 WHERE peer_id=? AND expired=0",
                (peer_id,),
            )
            return cur.rowcount == 1

    def update_limits(self, peer_id: str, quota_bytes: int, expires_at_ms: int,
                      *, reset_usage: bool = False, baseline_rx: int = 0,
                      baseline_tx: int = 0) -> bool:
        with self.connect() as db:
            if reset_usage:
                cur = db.execute(
                    """UPDATE wg_peers SET quota_bytes=?,expires_at_ms=?,
                       rx_bytes_total=0,tx_bytes_total=0,last_rx_bytes=?,last_tx_bytes=?,
                       enabled=1,expired=0 WHERE peer_id=?""",
                    (int(quota_bytes), int(expires_at_ms), int(baseline_rx),
                     int(baseline_tx), peer_id),
                )
            else:
                cur = db.execute(
                    """UPDATE wg_peers SET quota_bytes=?,expires_at_ms=?,
                       enabled=1,expired=0 WHERE peer_id=?""",
                    (int(quota_bytes), int(expires_at_ms), peer_id),
                )
            return cur.rowcount == 1

    def set_enabled(self, peer_id: str, enabled: bool) -> bool:
        with self.connect() as db:
            cur = db.execute(
                "UPDATE wg_peers SET enabled=? WHERE peer_id=?",
                (int(bool(enabled)), peer_id),
            )
            return cur.rowcount == 1

    def delete(self, peer_id: str) -> dict[str, Any] | None:
        with self.connect() as db:
            row = db.execute("SELECT * FROM wg_peers WHERE peer_id=?", (peer_id,)).fetchone()
            if not row:
                return None
            value = dict(row)
            db.execute("DELETE FROM wg_peers WHERE peer_id=?", (peer_id,))
            return value


class WireGuard:
    def __init__(self, settings: Settings, store: Store):
        self.settings, self.store = settings, store
        self.lock = threading.RLock()

    def run(self, *args: str) -> str:
        result = subprocess.run(
            ["wg", *args], check=True, capture_output=True, text=True, timeout=10
        )
        return result.stdout.strip()

    def ensure_ready(self) -> None:
        self.run("show", self.settings.interface, "public-key")

    def capabilities(self) -> dict[str, Any]:
        self.ensure_ready()
        return {"wireguard": {"available": True, "operations": ["list", "provision", "create", "enable", "disable", "update_limits", "delete"], "quota_enforcement": True, "expiry_enforcement": True, "traffic_counters": True},
                "openvpn": {"available": False, "reason": "not implemented"},
                "ssh": {"available": False, "reason": "not implemented"}}

    def reconcile(self):
        """Enforce expiry/quota before restoring durable peers after a restart."""
        with self.lock:
            # Kernel counters may reset on interface restart, but persisted totals
            # remain authoritative. Expired/exhausted peers must never be briefly
            # re-added to the interface during service startup.
            self.enforce_limits()
            self.ensure_ready()
            for peer in self.store.list():
                if peer["enabled"]:
                    self.run("set", self.settings.interface, "peer", peer["public_key"],
                             "allowed-ips", peer["allowed_ip"], "persistent-keepalive", "25")
                else:
                    self.run("set", self.settings.interface, "peer", peer["public_key"], "remove")

    def list_peers(self):
        """Return persisted peers plus the public connection fields needed for config delivery."""
        self.ensure_ready()
        server_public_key = self.run("show", self.settings.interface, "public-key")
        return [
            {**peer, "endpoint": self.settings.endpoint, "dns": self.settings.dns,
             "server_public_key": server_public_key}
            for peer in self.store.list()
        ]

    def _allocate_client_ip(self) -> str:
        try:
            interface = ipaddress.ip_interface(self.settings.server_address)
        except ValueError as exc:
            raise AgentError("Configured WireGuard server address must include a valid prefix.") from exc
        network = interface.network
        used = {str(ipaddress.ip_interface(peer["allowed_ip"]).ip)
                for peer in self.store.list()}
        server_ip = str(interface.ip)
        # Bound iteration even on very large IPv6 networks.
        candidates = network.hosts()
        for _ in range(65536):
            try:
                candidate = next(candidates)
            except StopIteration:
                break
            value = str(candidate)
            if value != server_ip and value not in used:
                return f"{value}/{network.max_prefixlen}"
        raise AgentError("No free WireGuard client address is available in the configured subnet.")

    def provision_peer(self, name: str, public_key: str, *, quota_bytes: int = 0,
                       expires_at_ms: int = 0) -> dict[str, Any]:
        """Register a panel-generated public key and return only non-secret config.

        Repeating the same name/public-key request returns the same peer and
        address, so a lost HTTP response cannot orphan a newly generated key.
        """
        name = str(name or "").strip()
        public_key = str(public_key or "").strip()
        if not NAME_RE.fullmatch(name):
            raise AgentError("Peer name must be 1-64 safe characters.")
        if not PUBKEY_RE.fullmatch(public_key):
            raise AgentError("Invalid WireGuard public key.")
        try:
            public_raw = base64.b64decode(public_key, validate=True)
        except Exception as exc:
            raise AgentError("Invalid WireGuard public key.") from exc
        if len(public_raw) != 32:
            raise AgentError("WireGuard public key must decode to 32 bytes.")
        if type(quota_bytes) is not int or quota_bytes < 0:
            raise AgentError("quota_bytes must be a non-negative integer.")
        if type(expires_at_ms) is not int or expires_at_ms <= 0:
            raise AgentError("expires_at_ms must be a positive Unix timestamp in milliseconds.")
        if expires_at_ms <= __import__("time").time_ns() // 1_000_000:
            raise AgentError("WireGuard account expiry must be in the future.")
        endpoint = str(getattr(self.settings, "endpoint", "") or "").strip()
        dns = str(getattr(self.settings, "dns", "1.1.1.1") or "1.1.1.1").strip()
        if not endpoint or any(ch.isspace() for ch in endpoint):
            raise AgentError("A valid WireGuard endpoint is not configured.")
        if not dns or any(ch in dns for ch in "\r\n"):
            raise AgentError("A valid WireGuard DNS value is not configured.")
        with self.lock:
            self.ensure_ready()
            peer = next((p for p in self.store.list()
                         if p["public_key"] == public_key), None)
            if peer is not None:
                if peer["name"] != name:
                    raise AgentError("Public key is already registered under a different peer name.")
                if int(peer.get("quota_bytes") or 0) != quota_bytes or int(peer.get("expires_at_ms") or 0) != expires_at_ms:
                    raise AgentError("Public key is already registered with different quota or expiry.")
            else:
                allowed_ip = self._allocate_client_ip()
                peer, _created = self.create_peer({
                    "name": name, "public_key": public_key,
                    "allowed_ip": allowed_ip, "quota_bytes": quota_bytes,
                    "expires_at_ms": expires_at_ms,
                })
            server_public_key = self.run("show", self.settings.interface, "public-key")
            return {
                "peer_id": peer["peer_id"], "name": name,
                "public_key": public_key, "address": peer["allowed_ip"],
                "endpoint": endpoint, "dns": dns,
                "server_public_key": server_public_key,
                "quota_bytes": int(peer.get("quota_bytes") or 0),
                "expires_at_ms": int(peer.get("expires_at_ms") or 0),
                "rx_bytes_total": int(peer.get("rx_bytes_total") or 0),
                "tx_bytes_total": int(peer.get("tx_bytes_total") or 0),
                "expired": bool(peer.get("expired")),
            }

    def create_peer(self, payload: dict[str, Any]):
        name = str(payload.get("name", "")).strip()
        public_key = str(payload.get("public_key", "")).strip()
        allowed_ip = str(payload.get("allowed_ip", "")).strip()
        if not NAME_RE.fullmatch(name):
            raise AgentError("Peer name must be 1-64 safe characters.")
        if not PUBKEY_RE.fullmatch(public_key):
            raise AgentError("Invalid WireGuard public key.")
        try:
            key = base64.b64decode(public_key, validate=True)
        except Exception as exc:
            raise AgentError("Invalid WireGuard public key.") from exc
        if len(key) != 32:
            raise AgentError("WireGuard public key must decode to 32 bytes.")
        try:
            parsed = ipaddress.ip_interface(allowed_ip)
        except ValueError as exc:
            raise AgentError("Invalid peer allowed_ip.") from exc
        if parsed.network.prefixlen not in (32, 128) or str(parsed) != allowed_ip:
            raise AgentError("allowed_ip must be a single IPv4 /32 or IPv6 /128 address.")
        with self.lock:
            self.ensure_ready()
            existing = next((p for p in self.store.list() if p["public_key"] == public_key), None)
            if existing:
                if existing["name"] == name and existing["allowed_ip"] == allowed_ip:
                    return existing, False
                raise AgentError("Public key is already registered with different peer data.")
            # Apply to kernel first. If persistence fails, remove the kernel peer.
            self.run("set", self.settings.interface, "peer", public_key,
                     "allowed-ips", allowed_ip, "persistent-keepalive", "25")
            try:
                row, created = self.store.insert(
                name, public_key, allowed_ip,
                quota_bytes=int(payload.get("quota_bytes") or 0),
                expires_at_ms=int(payload.get("expires_at_ms") or 0),
            )
            except Exception:
                self.run("set", self.settings.interface, "peer", public_key, "remove")
                raise
            return row, created

    def enforce_limits(self, now_ms: int | None = None):
        """Accumulate WireGuard transfer counters and disable expired/quota-exhausted peers."""
        now_ms = int(now_ms if now_ms is not None else __import__("time").time_ns() // 1_000_000)
        with self.lock:
            self.ensure_ready()
            output = self.run("show", self.settings.interface, "transfer")
            counters = {}
            for line in output.splitlines():
                parts = line.split("\t")
                if len(parts) != 3:
                    continue
                try:
                    counters[parts[0]] = (int(parts[1]), int(parts[2]))
                except ValueError:
                    continue
            changed = []
            for peer in self.store.list():
                if not peer["enabled"] or peer.get("expired"):
                    continue
                rx_now, tx_now = counters.get(peer["public_key"], (0, 0))
                rx_last = int(peer.get("last_rx_bytes") or 0)
                tx_last = int(peer.get("last_tx_bytes") or 0)
                rx_total = int(peer.get("rx_bytes_total") or 0) + (
                    rx_now - rx_last if rx_now >= rx_last else rx_now
                )
                tx_total = int(peer.get("tx_bytes_total") or 0) + (
                    tx_now - tx_last if tx_now >= tx_last else tx_now
                )
                if not self.store.update_usage(
                    peer["peer_id"], rx_total, tx_total, rx_now, tx_now
                ):
                    raise AgentError("Could not persist WireGuard usage counters.")
                quota = int(peer.get("quota_bytes") or 0)
                expiry = int(peer.get("expires_at_ms") or 0)
                if (expiry and now_ms >= expiry) or (quota and rx_total + tx_total >= quota):
                    self.run("set", self.settings.interface, "peer",
                             peer["public_key"], "remove")
                    if not self.store.mark_expired(peer["peer_id"]):
                        raise AgentError("Could not persist WireGuard expiry state.")
                    changed.append(peer["peer_id"])
            return changed

    def update_peer_limits(self, peer_id: str, quota_bytes: int,
                           expires_at_ms: int, *, reset_usage: bool = False):
        if type(quota_bytes) is not int or quota_bytes < 0:
            raise AgentError("quota_bytes must be a non-negative integer.")
        if type(expires_at_ms) is not int or expires_at_ms <= __import__("time").time_ns() // 1_000_000:
            raise AgentError("expires_at_ms must be a future Unix timestamp in milliseconds.")
        if type(reset_usage) is not bool:
            raise AgentError("reset_usage must be a boolean.")
        with self.lock:
            self.ensure_ready()
            row = self.store.by_id(peer_id)
            if not row:
                raise AgentError("Peer was not found.")
            baseline_rx = baseline_tx = 0
            if reset_usage:
                output = self.run("show", self.settings.interface, "transfer")
                for line in output.splitlines():
                    parts = line.split("\t")
                    if len(parts) == 3 and parts[0] == row["public_key"]:
                        try:
                            baseline_rx, baseline_tx = int(parts[1]), int(parts[2])
                        except ValueError:
                            raise AgentError("WireGuard returned invalid transfer counters.")
                        break
            was_enabled = bool(row["enabled"])
            if not was_enabled:
                self.run("set", self.settings.interface, "peer", row["public_key"],
                         "allowed-ips", row["allowed_ip"], "persistent-keepalive", "25")
            try:
                if not self.store.update_limits(
                    peer_id, quota_bytes, expires_at_ms,
                    reset_usage=reset_usage, baseline_rx=baseline_rx,
                    baseline_tx=baseline_tx,
                ):
                    raise AgentError("Peer limits could not be persisted.")
            except Exception:
                if not was_enabled:
                    self.run("set", self.settings.interface, "peer", row["public_key"], "remove")
                raise
            return self.store.by_id(peer_id)

    def set_peer_enabled(self, peer_id: str, enabled: bool):
        with self.lock:
            self.ensure_ready()
            row = self.store.by_id(peer_id)
            if not row:
                raise AgentError("Peer was not found.")
            enabled = bool(enabled)
            if bool(row["enabled"]) == enabled:
                return dict(row)
            if enabled and bool(row.get("expired")):
                raise AgentError("Expired WireGuard peer cannot be enabled; renew it first.")
            if enabled:
                self.run("set", self.settings.interface, "peer", row["public_key"],
                         "allowed-ips", row["allowed_ip"], "persistent-keepalive", "25")
            else:
                self.run("set", self.settings.interface, "peer", row["public_key"], "remove")
            try:
                if not self.store.set_enabled(peer_id, enabled):
                    raise AgentError("Peer state could not be persisted.")
            except Exception:
                # Restore the previous kernel state if durable state could not be changed.
                if enabled:
                    self.run("set", self.settings.interface, "peer", row["public_key"], "remove")
                else:
                    self.run("set", self.settings.interface, "peer", row["public_key"],
                             "allowed-ips", row["allowed_ip"], "persistent-keepalive", "25")
                raise
            row["enabled"] = int(enabled)
            return row

    def delete_peer(self, peer_id: str):
        with self.lock:
            self.ensure_ready()
            row = self.store.by_id(peer_id)
            if not row:
                return False
            # Disabled peers are already absent from the kernel.
            if row["enabled"]:
                self.run("set", self.settings.interface, "peer", row["public_key"], "remove")
            self.store.delete(peer_id)
            return True


def build_handler(settings: Settings, store: Store, wg: WireGuard):
    class Handler(BaseHTTPRequestHandler):
        server_version = "MultiBotNode/0.1"

        def log_message(self, fmt, *args):
            # Avoid logging authorization headers or request bodies.
            print("node-agent:", self.client_address[0], self.command, self.path.split("?")[0])

        def send_json(self, status: int, data: dict[str, Any]):
            body = json.dumps(data, separators=(",", ":")).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def authorized(self):
            try:
                remote = ipaddress.ip_address(self.client_address[0])
            except ValueError:
                return False
            if not any(remote in network for network in settings.allowed):
                return False
            supplied = self.headers.get("Authorization", "")
            expected = "Bearer " + settings.token
            return hmac.compare_digest(supplied.encode(), expected.encode())

        def body_json(self):
            raw_length = self.headers.get("Content-Length", "")
            if not raw_length.isdigit() or int(raw_length) > 8192:
                raise AgentError("Invalid or oversized request body.")
            try:
                value = json.loads(self.rfile.read(int(raw_length)))
            except Exception as exc:
                raise AgentError("Request body must be valid JSON.") from exc
            if not isinstance(value, dict):
                raise AgentError("Request body must be a JSON object.")
            return value

        def do_GET(self):
            if not self.authorized():
                return self.send_json(403, {"error": "forbidden"})
            try:
                if self.path == "/v1/health":
                    wg.ensure_ready()
                    return self.send_json(200, {"ok": True, "agent": "multi-bot-node", "version": "0.1.0"})
                if self.path == "/v1/capabilities":
                    return self.send_json(200, wg.capabilities())
                if self.path == "/v1/wireguard/peers":
                    return self.send_json(200, {"items": wg.list_peers()})
                return self.send_json(404, {"error": "not_found"})
            except (AgentError, subprocess.SubprocessError, OSError) as exc:
                return self.send_json(503, {"error": str(exc)})

        def do_POST(self):
            if not self.authorized():
                return self.send_json(403, {"error": "forbidden"})
            if self.path == "/v1/wireguard/provision":
                try:
                    payload = self.body_json()
                    result = wg.provision_peer(
                        str(payload.get("name", "")), str(payload.get("public_key", "")),
                        quota_bytes=payload.get("quota_bytes"),
                        expires_at_ms=payload.get("expires_at_ms"),
                    )
                    return self.send_json(201, {"peer": result})
                except AgentError as exc:
                    return self.send_json(400, {"error": str(exc)})
                except (subprocess.SubprocessError, OSError) as exc:
                    return self.send_json(503, {"error": "WireGuard provisioning failed."})
            if self.path != "/v1/wireguard/peers":
                return self.send_json(404, {"error": "not_found"})
            try:
                row, created = wg.create_peer(self.body_json())
                return self.send_json(201 if created else 200, {"peer": row, "created": created})
            except AgentError as exc:
                return self.send_json(400, {"error": str(exc)})
            except (subprocess.SubprocessError, OSError) as exc:
                return self.send_json(503, {"error": "WireGuard operation failed: " + str(exc)})

        def do_PATCH(self):
            if not self.authorized():
                return self.send_json(403, {"error": "forbidden"})
            prefix = "/v1/wireguard/peers/"
            if not self.path.startswith(prefix):
                return self.send_json(404, {"error": "not_found"})
            peer_id = self.path[len(prefix):]
            if not re.fullmatch(r"[0-9a-f-]{36}", peer_id):
                return self.send_json(400, {"error": "invalid_peer_id"})
            try:
                payload = self.body_json()
                if "enabled" in payload and type(payload.get("enabled")) is bool and len(payload) == 1:
                    peer = wg.set_peer_enabled(peer_id, payload["enabled"])
                    return self.send_json(200, {"peer": peer})
                if (type(payload.get("quota_bytes")) is int
                        and type(payload.get("expires_at_ms")) is int
                        and type(payload.get("reset_usage", False)) is bool
                        and set(payload).issubset({"quota_bytes", "expires_at_ms", "reset_usage"})):
                    peer = wg.update_peer_limits(
                        peer_id, payload["quota_bytes"], payload["expires_at_ms"],
                        reset_usage=payload.get("reset_usage", False),
                    )
                    return self.send_json(200, {"peer": peer})
                raise AgentError("PATCH requires either enabled or valid quota/expiry limits.")
            except AgentError as exc:
                return self.send_json(400, {"error": str(exc)})
            except (subprocess.SubprocessError, OSError) as exc:
                return self.send_json(503, {"error": "WireGuard state update failed: " + str(exc)})

        def do_DELETE(self):
            if not self.authorized():
                return self.send_json(403, {"error": "forbidden"})
            prefix = "/v1/wireguard/peers/"
            if not self.path.startswith(prefix):
                return self.send_json(404, {"error": "not_found"})
            peer_id = self.path[len(prefix):]
            if not re.fullmatch(r"[0-9a-f-]{36}", peer_id):
                return self.send_json(400, {"error": "invalid_peer_id"})
            try:
                removed = wg.delete_peer(peer_id)
                return self.send_json(200, {"deleted": removed})
            except (AgentError, subprocess.SubprocessError, OSError) as exc:
                return self.send_json(503, {"error": str(exc)})

        def do_PUT(self):
            return self.send_json(405, {"error": "method_not_allowed"})

    return Handler


def main():
    settings = Settings()
    store = Store(settings.db)
    wg = WireGuard(settings, store)
    wg.reconcile()
    server = ThreadingHTTPServer((settings.host, settings.port),
                                 build_handler(settings, store, wg))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(settings.cert, settings.key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    monitor_stop = threading.Event()
    def monitor_loop():
        while not monitor_stop.wait(10):
            try:
                wg.enforce_limits()
            except Exception as exc:
                print("node-agent: WireGuard quota/expiry monitor error:", str(exc)[:300])
    monitor_thread = threading.Thread(target=monitor_loop, name="wg-limit-monitor", daemon=True)
    monitor_thread.start()
    try:
        server.serve_forever()
    finally:
        monitor_stop.set()
        monitor_thread.join(timeout=2)


if __name__ == "__main__":
    main()
