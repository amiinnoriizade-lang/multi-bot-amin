"""Encrypted registry for independently configured native panel instances.

Only drivers with a real implementation may be registered. PasarGuard, Marzban, Marzneshin and Remnawave currently have separate native clients/adapters; adding another type
requires its own tested client/adapter and must never fall back to another driver.
"""
from __future__ import annotations

import json
import re
import sqlite3
from typing import Any
from urllib.parse import urlparse

from .security import SecretBox

SUPPORTED_NATIVE_PANEL_TYPES = frozenset({"pasarguard", "marzban", "marzneshin", "remnawave"})
_INSTANCE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


def ensure_schema(conn) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS native_panel_instances (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            instance_id TEXT NOT NULL UNIQUE COLLATE NOCASE,
            name TEXT NOT NULL,
            panel_type TEXT NOT NULL,
            base_url TEXT NOT NULL,
            username TEXT NOT NULL,
            password_enc TEXT NOT NULL DEFAULT '',
            auth_mode TEXT NOT NULL DEFAULT 'password',
            api_key_enc TEXT NOT NULL DEFAULT '',
            caddy_auth_key_enc TEXT NOT NULL DEFAULT '',
            verify_tls INTEGER NOT NULL DEFAULT 1 CHECK(verify_tls IN (0,1)),
            enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
            plan_map_json TEXT NOT NULL DEFAULT '{}',
            settings_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(native_panel_instances)")}
    for name, declaration in (("auth_mode", "TEXT NOT NULL DEFAULT 'password'"), ("api_key_enc", "TEXT NOT NULL DEFAULT ''"), ("caddy_auth_key_enc", "TEXT NOT NULL DEFAULT ''")):
        if name not in columns:
            conn.execute(f"ALTER TABLE native_panel_instances ADD COLUMN {name} {declaration}")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_native_panel_instances_type_enabled ON native_panel_instances(panel_type,enabled,id)")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS representative_native_panel_links (
            representative_id INTEGER NOT NULL,
            panel_instance_id TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(representative_id,panel_instance_id)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_rep_native_panel_links_instance ON representative_native_panel_links(panel_instance_id,representative_id)")


def _validate_instance(instance_id: str, name: str, panel_type: str,
                       base_url: str, username: str, password: str,
                       plan_map: dict[str, Any], auth_mode: str = "password", api_key: str = "") -> tuple[str, str, str, str, str]:
    instance_id = str(instance_id).strip()
    name = " ".join(str(name).split())[:80]
    panel_type = str(panel_type).strip().lower()
    base_url = str(base_url).strip().rstrip("/")
    username = str(username).strip()
    if not _INSTANCE_ID.fullmatch(instance_id):
        raise ValueError("instance_id must be 1-64 safe letters, digits, dot, underscore or hyphen.")
    auth_mode = str(auth_mode or "password").strip().lower()
    if auth_mode not in {"password", "api_key"}:
        raise ValueError("Unsupported native panel authentication mode.")
    if not name:
        raise ValueError("Panel name is required.")
    if auth_mode == "api_key" and not api_key:
        raise ValueError("A provider API key/token is required for API-key authentication.")
    if auth_mode == "password" and (not username or not password):
        raise ValueError("Panel username and password are required for password authentication.")
    if auth_mode == "api_key" and panel_type not in {"pasarguard", "remnawave"}:
        raise ValueError("Static API-key authentication is supported only for PasarGuard and Remnawave.")
    if panel_type not in SUPPORTED_NATIVE_PANEL_TYPES:
        raise ValueError(f"Native panel driver {panel_type!r} is not implemented and cannot be registered.")
    parsed = urlparse(base_url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Native panel URL must be HTTPS and must not embed credentials.")
    if parsed.query or parsed.fragment:
        raise ValueError("Native panel URL must not contain a query string or fragment.")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("Native panel URL contains an invalid port.") from exc
    if not isinstance(plan_map, dict):
        raise ValueError("Native panel plan map must be a JSON object.")
    # Empty maps are valid during installation; the panel can be connected first
    # and its real protocol/group/inbound mapping configured later in the web admin.
    if not plan_map:
        return instance_id, name, panel_type, base_url, username
    if panel_type == "pasarguard":
        from .pasarguard_sales import load_pasarguard_plan_map
        load_pasarguard_plan_map(json.dumps(plan_map))
    elif panel_type == "marzban":
        from .marzban_sales import load_marzban_plan_map
        load_marzban_plan_map(json.dumps(plan_map))
    elif panel_type == "marzneshin":
        from .marzneshin_sales import load_marzneshin_plan_map
        load_marzneshin_plan_map(json.dumps(plan_map))
    elif panel_type == "remnawave":
        from .remnawave_sales import load_remnawave_plan_map
        load_remnawave_plan_map(json.dumps(plan_map))
    return instance_id, name, panel_type, base_url, username


def save_native_panel_instance(path: str, encryption_key: str, *,
        instance_id: str, name: str, panel_type: str, base_url: str,
        username: str = "", password: str = "", plan_map: dict[str, Any],
        auth_mode: str = "password", api_key: str = "", caddy_auth_key: str = "",
        verify_tls: bool = True, enabled: bool = True,
        panel_row_id: int | None = None) -> int:
    values = _validate_instance(instance_id, name, panel_type, base_url,
                                username, password, plan_map, auth_mode, api_key)
    if not verify_tls:
        raise ValueError("TLS verification cannot be disabled for native panel instances.")
    import sqlite3
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        ensure_schema(conn)
        if panel_row_id is not None:
            current = conn.execute("SELECT instance_id,panel_type,base_url FROM native_panel_instances WHERE id=?",
                                   (int(panel_row_id),)).fetchone()
            if current is None:
                raise ValueError("Native panel instance not found.")
            if current["instance_id"].casefold() != values[0].casefold():
                raise ValueError("Instance IDs are immutable; create a new instance instead.")
            if current["panel_type"] != values[2] or current["base_url"].rstrip("/") != values[3]:
                raise ValueError("Panel type and endpoint are immutable; create a new instance to connect another panel.")
            conn.execute("""
                UPDATE native_panel_instances SET name=?,panel_type=?,base_url=?,username=?,
                    password_enc=?,auth_mode=?,api_key_enc=?,caddy_auth_key_enc=?,verify_tls=1,enabled=?,plan_map_json=?,
                    updated_at=CURRENT_TIMESTAMP WHERE id=?
            """, (values[1], values[2], values[3], values[4],
                  SecretBox(encryption_key).enc(password) if password else "", auth_mode,
                  SecretBox(encryption_key).enc(api_key) if api_key else "",
                  SecretBox(encryption_key).enc(caddy_auth_key) if caddy_auth_key else "", int(bool(enabled)),
                  json.dumps(plan_map, ensure_ascii=False, sort_keys=True), int(panel_row_id)))
            row_id = int(panel_row_id)
        else:
            cur = conn.execute("""
                INSERT INTO native_panel_instances
                    (instance_id,name,panel_type,base_url,username,password_enc,auth_mode,api_key_enc,caddy_auth_key_enc,
                     verify_tls,enabled,plan_map_json)
                VALUES(?,?,?,?,?,?,?,?,?,1,?,?)
            """, (values[0], values[1], values[2], values[3], values[4],
                  SecretBox(encryption_key).enc(password) if password else "", auth_mode,
                  SecretBox(encryption_key).enc(api_key) if api_key else "",
                  SecretBox(encryption_key).enc(caddy_auth_key) if caddy_auth_key else "", int(bool(enabled)),
                  json.dumps(plan_map, ensure_ascii=False, sort_keys=True)))
            row_id = int(cur.lastrowid)
        conn.commit()
        return row_id




def assign_native_panel_instance_to_representative(path: str, representative_id: int,
                                                   instance_id: str) -> bool:
    """Assign one enabled Native instance to a representative without exposing credentials."""
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        ensure_schema(conn)
        rep = conn.execute("SELECT id FROM representatives WHERE id=? AND active=1",
                           (int(representative_id),)).fetchone()
        if rep is None:
            raise ValueError("Representative is missing or inactive.")
        instance = conn.execute(
            "SELECT instance_id,enabled FROM native_panel_instances WHERE instance_id=?",
            (str(instance_id),),
        ).fetchone()
        if instance is None or not instance["enabled"]:
            raise ValueError("Native panel instance is missing or disabled.")
        cur = conn.execute("""
            INSERT OR IGNORE INTO representative_native_panel_links
                (representative_id,panel_instance_id) VALUES(?,?)
        """, (int(representative_id), str(instance_id)))
        conn.commit()
        return cur.rowcount == 1


def unassign_native_panel_instance_from_representative(path: str, representative_id: int,
                                                       instance_id: str) -> bool:
    with sqlite3.connect(path) as conn:
        ensure_schema(conn)
        cur = conn.execute("""
            DELETE FROM representative_native_panel_links
            WHERE representative_id=? AND panel_instance_id=?
        """, (int(representative_id), str(instance_id)))
        conn.commit()
        return cur.rowcount == 1


def list_representative_native_panel_instances(path: str, representative_id: int) -> list[dict[str, Any]]:
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        ensure_schema(conn)
        rows = conn.execute("""
            SELECT n.instance_id,n.name,n.panel_type,n.enabled,n.plan_map_json
            FROM representative_native_panel_links l
            JOIN native_panel_instances n ON n.instance_id=l.panel_instance_id
            WHERE l.representative_id=? ORDER BY n.name COLLATE NOCASE
        """, (int(representative_id),)).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["plan_map"] = json.loads(item.pop("plan_map_json"))
        result.append(item)
    return result


def list_representative_native_plan_choices(path: str, representative_id: int) -> list[dict[str, Any]]:
    """Return only validated provider plan mappings on enabled instances assigned to this representative."""
    from .protocols import SUPPORTED_PROTOCOLS, normalize_protocol
    choices = []
    for instance in list_representative_native_panel_instances(path, representative_id):
        if not instance["enabled"]:
            continue
        for provider_code, mapping in (instance.get("plan_map") or {}).items():
            if not isinstance(mapping, dict):
                continue
            try:
                protocol = normalize_protocol(mapping.get("protocol", ""))
            except Exception:
                continue
            if protocol not in SUPPORTED_PROTOCOLS:
                continue
            choices.append({
                "instance_id": instance["instance_id"],
                "instance_name": instance["name"],
                "panel_type": instance["panel_type"],
                "provider_code": str(provider_code),
                "protocol": protocol,
            })
    return choices


def representative_owns_native_panel_instance(path: str, representative_id: int,
                                               instance_id: str) -> bool:
    with sqlite3.connect(path) as conn:
        ensure_schema(conn)
        row = conn.execute("""
            SELECT 1 FROM representative_native_panel_links l
            JOIN native_panel_instances n ON n.instance_id=l.panel_instance_id
            JOIN representatives r ON r.id=l.representative_id AND r.active=1
            WHERE l.representative_id=? AND l.panel_instance_id=? AND n.enabled=1
        """, (int(representative_id), str(instance_id))).fetchone()
        return row is not None

def list_native_panel_instances(path: str) -> list[dict[str, Any]]:
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        ensure_schema(conn)
        rows = conn.execute("""
            SELECT id,instance_id,name,panel_type,base_url,username,auth_mode,verify_tls,
                   enabled,plan_map_json,created_at,updated_at
            FROM native_panel_instances ORDER BY id
        """).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["plan_map"] = json.loads(item.pop("plan_map_json"))
        result.append(item)
    return result


def get_native_panel_instance(path: str, encryption_key: str,
                              instance_id: str, *, include_secret: bool = False) -> dict[str, Any] | None:
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        ensure_schema(conn)
        row = conn.execute("SELECT * FROM native_panel_instances WHERE instance_id=?",
                           (str(instance_id),)).fetchone()
    if row is None:
        return None
    item = dict(row)
    if not item["enabled"]:
        raise ValueError("Native panel instance is disabled.")
    item["plan_map"] = json.loads(item.pop("plan_map_json"))
    item["settings"] = json.loads(item.pop("settings_json"))
    encrypted = item.pop("password_enc")
    api_key_enc = item.pop("api_key_enc", "")
    caddy_key_enc = item.pop("caddy_auth_key_enc", "")
    if include_secret:
        item["password"] = SecretBox(encryption_key).dec(encrypted) if encrypted else ""
        item["api_key"] = SecretBox(encryption_key).dec(api_key_enc) if api_key_enc else ""
        item["caddy_auth_key"] = SecretBox(encryption_key).dec(caddy_key_enc) if caddy_key_enc else ""
    return item


def update_native_panel_plan_map(path: str, encryption_key: str, instance_id: str,
                                plan_map: dict[str, Any]) -> bool:
    """Update only a native instance's validated plan mapping; keep credentials unchanged."""
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        ensure_schema(conn)
        row = conn.execute(
            "SELECT * FROM native_panel_instances WHERE instance_id=?",
            (str(instance_id),),
        ).fetchone()
        if row is None:
            raise ValueError("Native panel instance was not found.")
        password = SecretBox(encryption_key).dec(row["password_enc"]) if row["password_enc"] else ""
        api_key = SecretBox(encryption_key).dec(row["api_key_enc"]) if row["api_key_enc"] else ""
        _validate_instance(
            row["instance_id"], row["name"], row["panel_type"], row["base_url"],
            row["username"], password, plan_map, row["auth_mode"], api_key,
        )
        cur = conn.execute(
            "UPDATE native_panel_instances SET plan_map_json=?,updated_at=CURRENT_TIMESTAMP WHERE instance_id=?",
            (json.dumps(plan_map, ensure_ascii=False, sort_keys=True), str(instance_id)),
        )
        conn.commit()
        return cur.rowcount == 1


def set_native_panel_instance_enabled(path: str, instance_id: str, enabled: bool) -> bool:
    with sqlite3.connect(path) as conn:
        ensure_schema(conn)
        cur = conn.execute("""
            UPDATE native_panel_instances SET enabled=?,updated_at=CURRENT_TIMESTAMP
            WHERE instance_id=?
        """, (int(bool(enabled)), str(instance_id)))
        conn.commit()
        return cur.rowcount == 1


def resolve_native_plan(path: str, encryption_key: str, plan_code: str,
                        protocol: str, *, instance_id: str | None = None) -> dict[str, Any] | None:
    """Resolve a provider mapping, optionally pinned to one exact native instance.

    Omitting instance_id preserves legacy unique-code resolution and continues
    to fail closed when multiple enabled instances expose the same mapping key.
    """
    matches = []
    for instance in list_native_panel_instances(path):
        if not instance["enabled"]:
            continue
        if instance_id is not None and str(instance["instance_id"]).casefold() != str(instance_id).casefold():
            continue
        if plan_code not in instance["plan_map"]:
            continue
        if instance["panel_type"] == "pasarguard":
            from .pasarguard_sales import load_pasarguard_plan_map
            parsed = load_pasarguard_plan_map(json.dumps(instance["plan_map"]))
            mapped_protocol = parsed[plan_code].protocol
        elif instance["panel_type"] == "marzban":
            from .marzban_sales import load_marzban_plan_map
            parsed = load_marzban_plan_map(json.dumps(instance["plan_map"]))
            mapped_protocol = parsed[plan_code]["protocol"]
        elif instance["panel_type"] == "marzneshin":
            from .marzneshin_sales import load_marzneshin_plan_map
            parsed = load_marzneshin_plan_map(json.dumps(instance["plan_map"]))
            mapped_protocol = parsed[plan_code]["protocol"]
        elif instance["panel_type"] == "remnawave":
            from .remnawave_sales import load_remnawave_plan_map
            parsed = load_remnawave_plan_map(json.dumps(instance["plan_map"]))
            mapped_protocol = parsed[plan_code]["protocol"]
        else:
            raise ValueError(f"Native panel driver {instance['panel_type']!r} is not implemented.")
        if mapped_protocol != str(protocol).strip().lower():
            raise ValueError(f"Plan {plan_code} protocol does not match native panel instance {instance['instance_id']}.")
        matches.append(instance)
    if len(matches) > 1:
        raise ValueError(f"Plan {plan_code} is mapped to more than one enabled native panel instance.")
    if not matches:
        return None
    return get_native_panel_instance(path, encryption_key, matches[0]["instance_id"],
                                     include_secret=True)


def resolve_catalog_native_plan(path: str, encryption_key: str, plan: Any) -> dict[str, Any] | None:
    """Resolve a plans/orders row using its persisted exact native identity.

    Legacy rows without native identity columns retain the old unique-code
    lookup. New rows always carry both the instance ID and provider mapping key.
    """
    keys = set(plan.keys()) if hasattr(plan, "keys") else set()
    catalog_code = str(plan["code"] if "code" in keys else plan["plan_code"])
    protocol = str(plan["protocol"])
    native_code_value = plan["native_plan_code"] if "native_plan_code" in keys else None
    instance_id = plan["native_panel_instance_id"] if "native_panel_instance_id" in keys else None
    native_code = str(native_code_value or catalog_code)
    if instance_id is not None and not str(instance_id).strip():
        instance_id = None
    if instance_id is None and native_code_value:
        raise ValueError("Native plan identity is incomplete; refusing legacy or X-UI fallback.")
    if instance_id is not None:
        resolved = resolve_native_plan(
            path, encryption_key, native_code, protocol,
            instance_id=str(instance_id),
        )
        if resolved is None:
            raise ValueError(
                f"Native plan mapping {native_code!r} is unavailable or disabled on instance {instance_id!r}; refusing fallback."
            )
        return resolved
    return resolve_native_plan(path, encryption_key, native_code, protocol)


def build_native_panel_adapter(path: str, encryption_key: str, instance_id: str):
    """Build a client and sales adapter from the exact persisted instance."""
    instance = get_native_panel_instance(
        path, encryption_key, instance_id, include_secret=True
    )
    if instance is None:
        raise ValueError(f"Native panel instance {instance_id!r} was not found.")
    if instance["panel_type"] == "pasarguard":
        from .panels.pasarguard import PasarGuardClient
        from .pasarguard_sales import PasarGuardSalesAdapter, load_pasarguard_plan_map
        client = PasarGuardClient(
            instance["base_url"], instance["username"], instance["password"],
            api_key=instance.get("api_key", ""), verify_tls=True,
        )
        adapter = PasarGuardSalesAdapter(
            client, load_pasarguard_plan_map(
                json.dumps(instance["plan_map"], ensure_ascii=False)
            )
        )
    elif instance["panel_type"] == "marzban":
        from .panels.marzban import MarzbanClient
        from .marzban_sales import MarzbanSalesAdapter, load_marzban_plan_map
        client = MarzbanClient(
            instance["base_url"], instance["username"], instance["password"],
            verify_tls=True,
        )
        adapter = MarzbanSalesAdapter(
            client, load_marzban_plan_map(
                json.dumps(instance["plan_map"], ensure_ascii=False)
            )
        )
    elif instance["panel_type"] == "marzneshin":
        from .panels.marzneshin import MarzneshinClient
        from .marzneshin_sales import MarzneshinSalesAdapter, load_marzneshin_plan_map
        client = MarzneshinClient(
            instance["base_url"], instance["username"], instance["password"],
            verify_tls=True,
        )
        adapter = MarzneshinSalesAdapter(
            client, load_marzneshin_plan_map(
                json.dumps(instance["plan_map"], ensure_ascii=False)
            )
        )
    elif instance["panel_type"] == "remnawave":
        from .panels.remnawave import RemnawaveClient
        from .remnawave_sales import RemnawaveSalesAdapter, load_remnawave_plan_map
        client = RemnawaveClient(
            instance["base_url"], instance["username"], instance["password"],
            api_token=instance.get("api_key", "") if instance.get("auth_mode") == "api_key" else "",
            caddy_auth_key=instance.get("caddy_auth_key", ""), verify_tls=True,
        )
        adapter = RemnawaveSalesAdapter(
            client, load_remnawave_plan_map(
                json.dumps(instance["plan_map"], ensure_ascii=False)
            )
        )
    else:
        raise ValueError(f"Native panel driver {instance['panel_type']!r} is not implemented.")
    return instance, client, adapter


async def native_user_exists(path: str, encryption_key: str, instance_id: str,
                             username: str) -> bool:
    """Check a username on one exact Native provider without leaking to X-UI.

    A provider 404 means the name is available. Authentication, permission,
    network and schema errors propagate so a failed lookup never becomes a
    false claim that the username is free.
    """
    name = str(username or "").strip()
    if not name:
        raise ValueError("A username is required for a Native provider lookup.")
    instance, client, _adapter = build_native_panel_adapter(
        path, encryption_key, str(instance_id)
    )
    try:
        if instance["panel_type"] in {"pasarguard", "remnawave"}:
            lookup = client.get_user_by_username
        else:
            lookup = client.get_user
        try:
            user = await lookup(name)
        except Exception as exc:
            message = str(exc).casefold()
            if "http 404" in message or "status code 404" in message or "404 not found" in message:
                return False
            raise
        if not isinstance(user, dict):
            raise RuntimeError("Native provider returned an invalid user lookup response.")
        returned = str(user.get("username") or "").strip()
        if returned.casefold() != name.casefold():
            raise RuntimeError("Native provider returned a different username during lookup.")
        return True
    finally:
        await client.close()
