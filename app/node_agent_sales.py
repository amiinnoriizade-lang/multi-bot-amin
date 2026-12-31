"""Sales lifecycle operations for accounts mapped to independent Node Agents.

This first slice deliberately implements deletion only. WireGuard has no native
per-peer enable flag, and quota/expiry enforcement needs a traffic/lease service;
those operations fail closed until implemented rather than pretending to work.
"""
from __future__ import annotations

import json
import uuid
import time

from .node_registry import build_node_agent_client
from .panel_accounts import begin_panel_operation


async def delete_node_agent_account(cfg, account_id: int, account, link) -> str:
    """Delete the exact mapped WireGuard peer and atomically mark the local account."""
    if str(link.get("panel_type", "")).lower() != "node_agent":
        raise ValueError("Account is not linked to a Node Agent.")
    if str(account["status"] or "").lower() == "deleted":
        raise ValueError("This account has already been deleted.")
    protocol = str(account["protocol"] or "").strip().lower()
    if protocol not in {"wg-c", "wireguard"}:
        raise ValueError("Node Agent account protocol is not WireGuard.")
    node_id = str(link.get("panel_instance_id") or "").strip()
    peer_id = str(link.get("provider_user_id") or "").strip()
    if not node_id or not peer_id:
        raise ValueError("Node Agent account mapping is incomplete; deletion stopped.")
    metadata = link.get("metadata") or {}
    if isinstance(metadata, str):
        metadata = json.loads(metadata)
    expected_key = str(metadata.get("public_key") or "").strip()

    operation, created = await begin_panel_operation(
        cfg.database_path,
        account_id=int(account_id),
        operation_type="delete",
        idempotency_key=f"account:{int(account_id)}:node-agent-delete:{uuid.uuid4().hex}",
        request={"panel_type": "node_agent", "node_id": node_id,
                 "peer_id": peer_id, "protocol": protocol},
    )
    if not created:
        raise RuntimeError("A prior Node Agent account deletion is already journaled.")
    client = None
    try:
        _node, client = build_node_agent_client(
            cfg.database_path, cfg.encryption_key, node_id
        )
        peers = await client.list_wireguard_peers()
        match = next((item for item in peers if str(item.get("peer_id")) == peer_id), None)
        if match is not None and expected_key and str(match.get("public_key")) != expected_key:
            raise RuntimeError("Remote peer public key does not match the stored account mapping.")
        if match is not None:
            await client.delete_wireguard_peer(peer_id)
        remaining = await client.list_wireguard_peers()
        if any(str(item.get("peer_id")) == peer_id for item in remaining):
            raise RuntimeError("Node Agent still reports the peer after delete; result is unresolved.")

        from .db import connect
        async with connect(cfg.database_path) as db:
            await db.execute("BEGIN IMMEDIATE")
            account_update = await db.execute(
                "UPDATE accounts SET status='deleted' WHERE id=? AND status<>'deleted'",
                (int(account_id),),
            )
            journal_update = await db.execute("""
                UPDATE panel_operations
                SET status='succeeded',result_json=?,error=NULL,
                    updated_at=CURRENT_TIMESTAMP,completed_at=CURRENT_TIMESTAMP
                WHERE id=? AND account_id=? AND status='pending'
            """, (json.dumps({"deleted": True, "node_id": node_id,
                              "peer_id": peer_id}, sort_keys=True),
                  int(operation["id"]), int(account_id)))
            if account_update.rowcount != 1 or journal_update.rowcount != 1:
                await db.rollback()
                raise RuntimeError("Local account or operation journal changed during deletion.")
            await db.commit()
        return "حساب WireGuard از نود مستقل حذف و وضعیت محلی آن ثبت شد."
    except Exception as exc:
        from .panel_accounts import finish_panel_operation
        await finish_panel_operation(
            cfg.database_path, int(operation["id"]), status="unknown",
            error=str(exc)[:1000],
        )
        raise
    finally:
        if client is not None:
            await client.close()


async def set_node_agent_account_enabled(cfg, account_id: int, account, link, enabled: bool) -> str:
    """Enable/disable a mapped WireGuard peer and verify the remote state."""
    if str(link.get("panel_type", "")).lower() != "node_agent":
        raise ValueError("Account is not linked to a Node Agent.")
    status = str(account["status"] or "").strip().lower()
    if status == "deleted":
        raise ValueError("This account has already been deleted.")
    if enabled:
        expiry_ms = int(account["expiry_ms"] or 0)
        if status == "expired" or (expiry_ms > 0 and expiry_ms <= int(time.time() * 1000)):
            raise ValueError("Expired WireGuard accounts cannot be re-enabled; renew the account first.")
    if str(account["protocol"] or "").strip().lower() not in {"wg-c", "wireguard"}:
        raise ValueError("Node Agent account protocol is not WireGuard.")
    node_id = str(link.get("panel_instance_id") or "").strip()
    peer_id = str(link.get("provider_user_id") or "").strip()
    if not node_id or not peer_id:
        raise ValueError("Node Agent account mapping is incomplete; operation stopped.")
    metadata = link.get("metadata") or {}
    if isinstance(metadata, str):
        metadata = json.loads(metadata)
    expected_key = str(metadata.get("public_key") or "").strip()
    action = "enable" if enabled else "disable"
    operation, created = await begin_panel_operation(
        cfg.database_path, account_id=int(account_id), operation_type=action,
        idempotency_key=f"account:{int(account_id)}:node-agent-{action}:{uuid.uuid4().hex}",
        request={"panel_type": "node_agent", "node_id": node_id,
                 "peer_id": peer_id, "protocol": str(account["protocol"])},
    )
    if not created:
        raise RuntimeError("A prior Node Agent account state operation is already journaled.")
    client = None
    try:
        _node, client = build_node_agent_client(
            cfg.database_path, cfg.encryption_key, node_id
        )
        peers = await client.list_wireguard_peers()
        match = next((item for item in peers if str(item.get("peer_id")) == peer_id), None)
        if match is None:
            raise RuntimeError("Mapped WireGuard peer is missing on the recorded Node Agent.")
        if expected_key and str(match.get("public_key")) != expected_key:
            raise RuntimeError("Remote peer public key does not match the stored account mapping.")
        updated = await client.set_wireguard_peer_enabled(peer_id, bool(enabled))
        if bool(updated.get("enabled")) is not bool(enabled):
            raise RuntimeError("Node Agent did not confirm the requested peer state.")
        readback = await client.list_wireguard_peers()
        verified = next((item for item in readback if str(item.get("peer_id")) == peer_id), None)
        if verified is None or bool(verified.get("enabled")) is not bool(enabled):
            raise RuntimeError("WireGuard peer state could not be verified after update.")
        from .db import connect
        async with connect(cfg.database_path) as db:
            await db.execute("BEGIN IMMEDIATE")
            account_update = await db.execute(
                "UPDATE accounts SET status=? WHERE id=? AND status<>'deleted'",
                ("active" if enabled else "disabled", int(account_id)),
            )
            journal_update = await db.execute("""
                UPDATE panel_operations
                SET status='succeeded',result_json=?,error=NULL,
                    updated_at=CURRENT_TIMESTAMP,completed_at=CURRENT_TIMESTAMP
                WHERE id=? AND account_id=? AND status='pending'
            """, (json.dumps({"enabled": bool(enabled), "node_id": node_id,
                              "peer_id": peer_id}, sort_keys=True),
                  int(operation["id"]), int(account_id)))
            if account_update.rowcount != 1 or journal_update.rowcount != 1:
                await db.rollback()
                raise RuntimeError("Local account or operation journal changed during state update.")
            await db.commit()
        return "وضعیت حساب WireGuard در نود مستقل تغییر و تأیید شد."
    except Exception as exc:
        from .panel_accounts import finish_panel_operation
        await finish_panel_operation(
            cfg.database_path, int(operation["id"]), status="unknown",
            error=str(exc)[:1000],
        )
        raise
    finally:
        if client is not None:
            await client.close()
