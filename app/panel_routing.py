"""Additive schema migration and explicit route resolution for multiple VPN-UI instances.

Legacy records use vpnui_panel_id=0. Positive values identify rows in
vpnui_panels. Native providers continue to use panel_account_links and their
string instance IDs; this numeric key is deliberately VPN-UI-specific.
"""
from __future__ import annotations

import json
import sqlite3


ROUTED_TABLES = (
    "plans",
    "dynamic_services",
    "representative_plans",
    "orders",
    "accounts",
)


async def ensure_vpnui_routing_schema(db) -> None:
    """Add provider scope without rewriting or guessing legacy ownership."""
    for table in ROUTED_TABLES:
        columns = {
            row["name"]
            for row in await (await db.execute(f"PRAGMA table_info({table})")).fetchall()
        }
        if "vpnui_panel_id" not in columns:
            await db.execute(
                f"ALTER TABLE {table} ADD COLUMN vpnui_panel_id INTEGER NOT NULL DEFAULT 0 "
                "CHECK(vpnui_panel_id >= 0)"
            )
    await db.executescript("""
        CREATE INDEX IF NOT EXISTS idx_plans_vpnui_route
          ON plans(vpnui_panel_id,inbound_id);
        CREATE INDEX IF NOT EXISTS idx_dynamic_services_vpnui_route
          ON dynamic_services(vpnui_panel_id,inbound_id);
        CREATE INDEX IF NOT EXISTS idx_representative_plans_vpnui_route
          ON representative_plans(vpnui_panel_id,inbound_id);
        CREATE INDEX IF NOT EXISTS idx_orders_vpnui_route
          ON orders(vpnui_panel_id,inbound_id,status);
        CREATE INDEX IF NOT EXISTS idx_accounts_vpnui_route
          ON accounts(vpnui_panel_id,inbound_id,username);
    """)


def resolve_vpnui_panel_id(path: str, inbound_id: int, panel_id: int | None = None) -> int:
    """Resolve and validate a VPN-UI route; 0 is the legacy default connection.

    Explicit positive IDs must exist, be enabled, and own the requested Inbound.
    When omitted, exactly one registered match is accepted; no match preserves
    legacy routing. Ambiguity fails closed instead of selecting an arbitrary host.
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
            "SELECT id,inbound_ids_json FROM vpnui_panels WHERE enabled=1 ORDER BY id"
        ):
            try:
                ids = {int(value) for value in json.loads(row["inbound_ids_json"] or "[]")}
            except (TypeError, ValueError):
                raise ValueError("A registered VPN-UI panel has an invalid Inbound mapping.")
            if inbound in ids:
                matches.append(int(row["id"]))
        if len(matches) > 1:
            raise ValueError("Inbound is mapped to multiple VPN-UI panels; specify panel_id.")
        return matches[0] if matches else 0
