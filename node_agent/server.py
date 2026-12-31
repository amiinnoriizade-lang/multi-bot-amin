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
                    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1))
                )
            """)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(wg_peers)")}
            if "enabled" not in columns:
                db.execute("ALTER TABLE wg_peers ADD COLUMN enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1))")

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def list(self) -> list[dict[str, Any]]:
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                "SELECT peer_id,name,public_key,allowed_ip,created_at,enabled FROM wg_peers ORDER BY created_at"
            )]

    def by_id(self, peer_id: str):
        with self.connect() as db:
            row = db.execute("SELECT * FROM wg_peers WHERE peer_id=?", (peer_id,)).fetchone()
            return dict(row) if row else None

    def insert(self, name: str, public_key: str, allowed_ip: str):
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
                "INSERT INTO wg_peers(peer_id,name,public_key,allowed_ip) VALUES(?,?,?,?)",
                (peer_id, name, public_key, allowed_ip),
            )
            row = db.execute("SELECT * FROM wg_peers WHERE peer_id=?", (peer_id,)).fetchone()
            return dict(row), True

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
        return {"wireguard": {"available": True, "operations": ["list", "create", "enable", "disable", "delete"]},
                "openvpn": {"available": False, "reason": "not implemented"},
                "ssh": {"available": False, "reason": "not implemented"}}

    def reconcile(self):
        """Re-apply durable peer state after an interface or host restart."""
        with self.lock:
            self.ensure_ready()
            for peer in self.store.list():
                if peer["enabled"]:
                    self.run("set", self.settings.interface, "peer", peer["public_key"],
                             "allowed-ips", peer["allowed_ip"], "persistent-keepalive", "25")
                else:
                    self.run("set", self.settings.interface, "peer", peer["public_key"], "remove")

    def list_peers(self):
        self.ensure_ready()
        return self.store.list()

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

    def provision_peer(self, name: str) -> dict[str, Any]:
        """Generate a client keypair in memory, allocate an address and add its public key.

        The private key is returned once over the authenticated TLS channel and is
        never written to the agent database or command logs.
        """
        name = str(name or "").strip()
        if not NAME_RE.fullmatch(name):
            raise AgentError("Peer name must be 1-64 safe characters.")
        endpoint = str(getattr(self.settings, "endpoint", "") or "").strip()
        dns = str(getattr(self.settings, "dns", "1.1.1.1") or "1.1.1.1").strip()
        if not endpoint or any(ch.isspace() for ch in endpoint):
            raise AgentError("A valid WireGuard endpoint is not configured.")
        with self.lock:
            self.ensure_ready()
            try:
                private_result = subprocess.run(
                    ["wg", "genkey"], check=True, capture_output=True,
                    text=True, timeout=10,
                )
                private_key = private_result.stdout.strip()
                public_result = subprocess.run(
                    ["wg", "pubkey"], input=private_key + "\\n",
                    check=True, capture_output=True, text=True, timeout=10,
                )
                public_key = public_result.stdout.strip()
            except (subprocess.SubprocessError, OSError) as exc:
                raise AgentError("WireGuard key generation failed.") from exc
            try:
                private_raw = base64.b64decode(private_key, validate=True)
                public_raw = base64.b64decode(public_key, validate=True)
            except Exception as exc:
                raise AgentError("WireGuard returned an invalid keypair.") from exc
            if len(private_raw) != 32 or len(public_raw) != 32:
                raise AgentError("WireGuard returned an invalid keypair length.")
            allowed_ip = self._allocate_client_ip()
            peer, created = self.create_peer({
                "name": name, "public_key": public_key, "allowed_ip": allowed_ip,
            })
            if not created:
                raise AgentError("Generated WireGuard public key unexpectedly already exists.")
            server_public_key = self.run("show", self.settings.interface, "public-key")
            return {
                "peer_id": peer["peer_id"], "name": name,
                "private_key": private_key, "public_key": public_key,
                "address": allowed_ip, "endpoint": endpoint, "dns": dns,
                "server_public_key": server_public_key,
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
                row, created = self.store.insert(name, public_key, allowed_ip)
            except Exception:
                self.run("set", self.settings.interface, "peer", public_key, "remove")
                raise
            return row, created

    def set_peer_enabled(self, peer_id: str, enabled: bool):
        with self.lock:
            self.ensure_ready()
            row = self.store.by_id(peer_id)
            if not row:
                raise AgentError("Peer was not found.")
            enabled = bool(enabled)
            if bool(row["enabled"]) == enabled:
                return dict(row)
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
                    result = wg.provision_peer(str(payload.get("name", "")))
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
                if type(payload.get("enabled")) is not bool:
                    raise AgentError("enabled must be a boolean.")
                peer = wg.set_peer_enabled(peer_id, payload["enabled"])
                return self.send_json(200, {"peer": peer})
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
    server.serve_forever()


if __name__ == "__main__":
    main()
