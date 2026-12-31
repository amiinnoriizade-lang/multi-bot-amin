"""Additive schema migration and explicit route resolution for multiple VPN-UI instances.

Orders and accounts already carry a nullable panel_id. NULL means legacy records
whose route may be inferred; 0 explicitly selects the legacy default connection.
This migration extends the same identity to the sales catalogs. Native providers
continue to use panel_account_links and their string instance IDs.
"""
from __future__ import annotations

import json
import sqlite3


ROUTED_TABLES = ("plans", "dynamic_services", "representative_plans", "orders", "accounts")


async def ensure_vpnui_routing_schema(db) -> None:
    """Ensure provider scope exists on catalogs, orders and accounts without guessing ownership."""
    for table in ROUTED_TABLES:
        columns = {
            row["name"]
            for row in await (await db.execute(f"PRAGMA table_info({table})")).fetchall()
        }
        if "panel_id" not in columns:
            await db.execute(f"ALTER TABLE {table} ADD COLUMN panel_id INTEGER")
    await db.executescript("""
        CREATE INDEX IF NOT EXISTS idx_plans_panel_route
          ON plans(panel_id,inbound_id);
        CREATE INDEX IF NOT EXISTS idx_dynamic_services_panel_route
          ON dynamic_services(panel_id,inbound_id);
        CREATE INDEX IF NOT EXISTS idx_representative_plans_panel_route
          ON representative_plans(panel_id,inbound_id);
        CREATE INDEX IF NOT EXISTS idx_orders_panel_route
          ON orders(panel_id,inbound_id,status);
        CREATE INDEX IF NOT EXISTS idx_accounts_panel_route
          ON accounts(panel_id,inbound_id,username);
    """)


async def resolve_vpnui_panel_id_async(db, inbound_id: int, panel_id: int | None = None) -> int:
    """Resolve a route using an existing aiosqlite connection/transaction."""
    try:
        inbound = int(inbound_id)
    except (TypeError, ValueError) as exc:
        raise ValueError("Inbound ID must be an integer.") from exc
    if inbound <= 0:
        raise ValueError("Inbound ID must be positive.")
    if panel_id is not None:
        try:
            selected = int(panel_id)
        except (TypeError, ValueError) as exc:
            raise ValueError("VPN-UI panel ID must be an integer.") from exc
        if selected < 0:
            raise ValueError("VPN-UI panel ID cannot be negative.")
        if selected == 0:
            return 0
        row = await (await db.execute(
            "SELECT enabled,inbound_ids_json FROM vpnui_panels WHERE id=?", (selected,)
        )).fetchone()
        if row is None:
            raise ValueError("Selected VPN-UI panel does not exist.")
        if not row["enabled"]:
            raise ValueError("Selected VPN-UI panel is disabled.")
        try:
            ids = {int(value) for value in json.loads(row["inbound_ids_json"] or "[]")}
        except (TypeError, ValueError):
            raise ValueError("Selected VPN-UI panel has an invalid Inbound mapping.")
        if inbound not in ids:
            raise ValueError("Inbound does not belong to the selected VPN-UI panel.")
        return selected
    matches = []
    rows = await (await db.execute(
        "SELECT id,enabled,inbound_ids_json FROM vpnui_panels ORDER BY id"
    )).fetchall()
    for row in rows:
        try:
            ids = {int(value) for value in json.loads(row["inbound_ids_json"] or "[]")}
        except (TypeError, ValueError):
            raise ValueError("A registered VPN-UI panel has an invalid Inbound mapping.")
        if inbound in ids:
            matches.append((int(row["id"]), bool(row["enabled"])))
    if len(matches) > 1:
        raise ValueError("Inbound is mapped to multiple VPN-UI panels; specify panel_id.")
    if matches and not matches[0][1]:
        raise ValueError("Inbound belongs to a disabled VPN-UI panel.")
    return matches[0][0] if matches else 0


def resolve_vpnui_panel_id(path: str, inbound_id: int, panel_id: int | None = None) -> int:
    """Resolve and validate a VPN-UI route; NULL is the legacy default connection.

    Explicit panel_id=0 selects the legacy connection. A positive ID must exist,
    be enabled and own the requested Inbound. When omitted, exactly one
    registered match is accepted; no match preserves legacy routing. Ambiguity
    fails closed rather than selecting an arbitrary host.
    """
    try:
        inbound = int(inbound_id)
    except (TypeError, ValueError) as exc:
        raise ValueError("Inbound ID must be an integer.") from exc
    if inbound <= 0:
        raise ValueError("Inbound ID must be positive.")

    with sqlite3.connect(path, timeout=5) as conn:
        conn.row_factory = sqlite3.Row
        from .multi_vpnui import ensure_schema
        ensure_schema(conn)
        if panel_id is not None:
            try:
                selected = int(panel_id)
            except (TypeError, ValueError) as exc:
                raise ValueError("VPN-UI panel ID must be an integer.") from exc
            if selected < 0:
                raise ValueError("VPN-UI panel ID cannot be negative.")
            if selected == 0:
                return 0
            row = conn.execute(
                "SELECT enabled,inbound_ids_json FROM vpnui_panels WHERE id=?",
                (selected,),
            ).fetchone()
            if row is None:
                raise ValueError("Selected VPN-UI panel does not exist.")
            if not row["enabled"]:
                raise ValueError("Selected VPN-UI panel is disabled.")
            try:
                inbound_ids = {int(value) for value in json.loads(row["inbound_ids_json"] or "[]")}
            except (TypeError, ValueError):
                raise ValueError("Selected VPN-UI panel has an invalid Inbound mapping.")
            if inbound not in inbound_ids:
                raise ValueError("Inbound does not belong to the selected VPN-UI panel.")
            return selected

        matches = []
        for row in conn.execute(
            "SELECT id,enabled,inbound_ids_json FROM vpnui_panels ORDER BY id"
        ):
            try:
                ids = {int(value) for value in json.loads(row["inbound_ids_json"] or "[]")}
            except (TypeError, ValueError):
                raise ValueError("A registered VPN-UI panel has an invalid Inbound mapping.")
            if inbound in ids:
                matches.append((int(row["id"]), bool(row["enabled"])))
        if len(matches) > 1:
            raise ValueError("Inbound is mapped to multiple VPN-UI panels; specify panel_id.")
        if matches and not matches[0][1]:
            raise ValueError("Inbound belongs to a disabled VPN-UI panel.")
        return matches[0][0] if matches else 0



def ensure_vpnui_route_columns(conn) -> None:
    """Synchronous additive migration for web requests using older SQLite files."""
    for table in ("plans", "dynamic_services", "representative_plans", "orders", "accounts"):
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        if not exists:
            continue
        columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if "panel_id" not in columns:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN panel_id INTEGER")
