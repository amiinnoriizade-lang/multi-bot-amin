"""Encrypted registry for separately hosted Linux Node Agents."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

from .node_agent import NodeAgentClient

NODE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{1,63}$")
SUPPORTED_NODE_PROTOCOLS = {"wireguard"}


def _connect(path):
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=10000")
    return conn


def ensure_node_agent_schema(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS node_agents(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            node_id TEXT NOT NULL UNIQUE COLLATE NOCASE,
            name TEXT NOT NULL,
            base_url TEXT NOT NULL,
            token_enc TEXT NOT NULL,
            ca_cert_path TEXT NOT NULL,
            certificate_sha256 TEXT NOT NULL,
            protocols_json TEXT NOT NULL DEFAULT '["wireguard"]',
            enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_node_agents_enabled ON node_agents(enabled,node_id)")


def _validate(node_id, name, base_url, token, ca_cert_path, fingerprint, protocols):
    node_id = str(node_id or "").strip()
    name = str(name or "").strip()
    base_url = str(base_url or "").strip().rstrip("/")
    token = str(token or "")
    ca_cert_path = str(ca_cert_path or "").strip()
    fingerprint = str(fingerprint or "").replace(":", "").lower()
    if not NODE_ID_RE.fullmatch(node_id):
        raise ValueError("شناسه نود باید ۲ تا ۶۴ نویسه امن باشد.")
    if not name or len(name) > 80:
        raise ValueError("نام نود باید بین ۱ تا ۸۰ نویسه باشد.")
    parsed = urlsplit(base_url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("آدرس Node Agent باید HTTPS معتبر و بدون اطلاعات ورود در URL باشد.")
    if len(token) < 32:
        raise ValueError("توکن Node Agent باید حداقل ۳۲ نویسه باشد.")
    cert_path = Path(ca_cert_path)
    if not cert_path.is_absolute() or not cert_path.is_file():
        raise ValueError("مسیر گواهی PEM باید مطلق و به فایل موجود روی سرور ربات اشاره کند.")
    if len(fingerprint) != 64 or any(c not in "0123456789abcdef" for c in fingerprint):
        raise ValueError("اثر انگشت SHA-256 باید ۶۴ رقم هگزادسیمال باشد.")
    selected = sorted({str(x).strip().lower() for x in (protocols or [])})
    if not selected or not set(selected).issubset(SUPPORTED_NODE_PROTOCOLS):
        raise ValueError("در این نسخه فقط WireGuard به‌عنوان پروتکل عملیاتی نود فعال است.")
    # Reuse the production client's strict PEM/fingerprint validation.
    client = NodeAgentClient(base_url, token, ca_cert=str(cert_path),
                             certificate_sha256=fingerprint)
    import asyncio
    asyncio.run(client.close())
    return node_id, name, base_url, token, str(cert_path), fingerprint, selected


def save_node_agent(path, encryption_key, *, node_id, name, base_url, token,
                    ca_cert_path, certificate_sha256, protocols=("wireguard",),
                    enabled=True):
    from .security import SecretBox
    values = _validate(node_id, name, base_url, token, ca_cert_path,
                       certificate_sha256, protocols)
    node_id, name, base_url, token, cert, fingerprint, protocols = values
    encrypted = SecretBox(encryption_key).enc(token)
    with _connect(path) as conn:
        ensure_node_agent_schema(conn)
        conn.execute("""
            INSERT INTO node_agents(node_id,name,base_url,token_enc,ca_cert_path,
                certificate_sha256,protocols_json,enabled,updated_at)
            VALUES(?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)
            ON CONFLICT(node_id) DO UPDATE SET
                name=excluded.name,base_url=excluded.base_url,
                token_enc=excluded.token_enc,ca_cert_path=excluded.ca_cert_path,
                certificate_sha256=excluded.certificate_sha256,
                protocols_json=excluded.protocols_json,enabled=excluded.enabled,
                updated_at=CURRENT_TIMESTAMP
        """, (node_id, name, base_url, encrypted, cert, fingerprint,
              json.dumps(protocols), int(bool(enabled))))
        row = conn.execute("SELECT id FROM node_agents WHERE node_id=?", (node_id,)).fetchone()
        return int(row["id"])


def list_node_agents(path):
    with _connect(path) as conn:
        ensure_node_agent_schema(conn)
        rows = conn.execute("""
            SELECT id,node_id,name,base_url,ca_cert_path,certificate_sha256,
                   protocols_json,enabled,created_at,updated_at
            FROM node_agents ORDER BY node_id
        """).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["protocols"] = json.loads(item.pop("protocols_json") or "[]")
            item["enabled"] = bool(item["enabled"])
            result.append(item)
        return result


def get_node_agent(path, encryption_key, node_id):
    from .security import SecretBox
    with _connect(path) as conn:
        ensure_node_agent_schema(conn)
        row = conn.execute("SELECT * FROM node_agents WHERE node_id=?", (str(node_id),)).fetchone()
        if row is None:
            raise ValueError("Node Agent پیدا نشد.")
        value = dict(row)
    if not value["enabled"]:
        raise ValueError("Node Agent غیرفعال است؛ اتصال متوقف شد.")
    value["token"] = SecretBox(encryption_key).dec(value.pop("token_enc"))
    value["protocols"] = json.loads(value.pop("protocols_json") or "[]")
    return value


def set_node_agent_enabled(path, node_id, enabled):
    with _connect(path) as conn:
        ensure_node_agent_schema(conn)
        cur = conn.execute(
            "UPDATE node_agents SET enabled=?,updated_at=CURRENT_TIMESTAMP WHERE node_id=?",
            (int(bool(enabled)), str(node_id)),
        )
        return cur.rowcount == 1


def build_node_agent_client(path, encryption_key, node_id):
    row = get_node_agent(path, encryption_key, node_id)
    client = NodeAgentClient(
        row["base_url"], row["token"], ca_cert=row["ca_cert_path"],
        certificate_sha256=row["certificate_sha256"],
    )
    return row, client


async def inspect_node_agent(path, encryption_key, node_id):
    row, client = build_node_agent_client(path, encryption_key, node_id)
    try:
        health = await client.health()
        capabilities = await client.capabilities()
        if health.get("ok") is not True:
            raise RuntimeError("Node Agent health check did not return ok=true.")
        reported = capabilities.get("wireguard", {})
        available = bool(reported.get("available"))
        if "wireguard" in row["protocols"] and not available:
            raise RuntimeError("WireGuard is configured for this node but the agent reports it unavailable.")
        return {"health": health, "capabilities": capabilities}
    finally:
        await client.close()
