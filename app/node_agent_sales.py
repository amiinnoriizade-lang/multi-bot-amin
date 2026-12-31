"""Provision and manage WireGuard accounts mapped to independent Node Agents.

Client private keys remain encrypted on the panel host. Peer creation, status,
quota, expiry, usage and deletion are confirmed against the exact registered
Node Agent before local order/account state is finalized.
"""
from __future__ import annotations

import json
import uuid
import time

from .node_registry import build_node_agent_client
from .panel_accounts import (begin_panel_operation, finish_panel_operation,
                             find_unresolved_panel_operation)
from .security import SecretBox
from .wireguard import (generate_wireguard_keypair, render_wireguard_client_config,
                        wireguard_public_key)
from .service import add_months_ms, gb_bytes
from .db import finish_order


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

    request = {"panel_type": "node_agent", "node_id": node_id,
               "peer_id": peer_id, "protocol": protocol}
    operation = await find_unresolved_panel_operation(
        cfg.database_path, account_id=int(account_id), operation_type="delete",
        request=request,
    )
    if operation is None:
        operation, _created = await begin_panel_operation(
            cfg.database_path, account_id=int(account_id), operation_type="delete",
            idempotency_key=f"account:{int(account_id)}:node-agent-delete:{uuid.uuid4().hex}",
            request=request,
        )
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
                WHERE id=? AND account_id=? AND status IN ('pending','unknown')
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
    request = {"panel_type": "node_agent", "node_id": node_id,
               "peer_id": peer_id, "protocol": str(account["protocol"])}
    operation = await find_unresolved_panel_operation(
        cfg.database_path, account_id=int(account_id), operation_type=action,
        request=request,
    )
    if operation is None:
        operation, _created = await begin_panel_operation(
            cfg.database_path, account_id=int(account_id), operation_type=action,
            idempotency_key=f"account:{int(account_id)}:node-agent-{action}:{uuid.uuid4().hex}",
            request=request,
        )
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
                WHERE id=? AND account_id=? AND status IN ('pending','unknown')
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

async def provision_node_agent_order(cfg, order, operation_id: int) -> dict:
    """Provision a paid WireGuard order on its exact registered Node Agent."""
    if str(order["protocol"]).strip().lower() not in {"wg-c", "wireguard"}:
        raise ValueError("Node Agent sales currently support WireGuard only.")
    node_id = str(order["native_panel_instance_id"] or "").strip()
    username = str(order["username"] or "").strip()
    volume_gb = int(order["volume_gb"] or 0)
    months = int(order["months"] or 0)
    if not node_id or not username or volume_gb < 0 or not 1 <= months <= 36:
        raise ValueError("WireGuard order identity, quota or duration is invalid.")
    quota_bytes = gb_bytes(volume_gb) if volume_gb else 0
    # Persist the complete provisioning identity and limits before the remote
    # mutation. A retry must reuse the exact expiry too: the Node Agent treats a
    # repeated public key with different limits as a conflicting request.
    from .db import connect
    box = SecretBox(cfg.encryption_key)
    async with connect(cfg.database_path) as db:
        await db.execute("BEGIN IMMEDIATE")
        row = await (await db.execute(
            "SELECT order_id,operation_type,status,request_json FROM panel_operations WHERE id=?",
            (int(operation_id),),
        )).fetchone()
        if (row is None or row["order_id"] != int(order["id"])
                or row["operation_type"] != "create"
                or row["status"] not in {"pending", "unknown"}):
            await db.rollback()
            raise RuntimeError("Node Agent create operation journal is missing or not retryable.")
        request = json.loads(row["request_json"] or "{}")
        expected = {"panel_type":"node_agent","panel_instance_id":node_id,
                    "protocol":"wg-c","username":username,
                    "volume_gb":volume_gb,"months":months}
        if any(request.get(k) != v for k,v in expected.items()):
            await db.rollback()
            raise RuntimeError("Node Agent create operation does not match the paid order.")
        encrypted_private = request.get("wg_private_key_enc")
        public_key = request.get("wg_public_key")
        if encrypted_private and public_key:
            private_key = box.dec(encrypted_private)
            if wireguard_public_key(private_key) != public_key:
                await db.rollback()
                raise RuntimeError("Stored WireGuard keypair failed integrity validation.")
        elif encrypted_private or public_key:
            await db.rollback()
            raise RuntimeError("Node Agent operation contains incomplete WireGuard key material.")
        else:
            private_key, public_key = generate_wireguard_keypair()
            request["wg_private_key_enc"] = box.enc(private_key)
            request["wg_public_key"] = public_key

        stored_expiry = request.get("wg_expires_at_ms")
        if stored_expiry is None:
            expiry_ms = add_months_ms(months)
            request["wg_expires_at_ms"] = expiry_ms
        else:
            if type(stored_expiry) is not int or stored_expiry <= 0:
                await db.rollback()
                raise RuntimeError("Stored WireGuard provisioning expiry is invalid.")
            expiry_ms = stored_expiry
        stored_quota = request.get("wg_quota_bytes")
        if stored_quota is None:
            request["wg_quota_bytes"] = quota_bytes
        elif type(stored_quota) is not int or stored_quota != quota_bytes:
            await db.rollback()
            raise RuntimeError("Stored WireGuard provisioning quota does not match the paid order.")
        if expiry_ms <= int(time.time() * 1000):
            await db.rollback()
            raise RuntimeError("The journaled WireGuard provisioning expiry has passed; manual reconciliation is required.")
        await db.execute(
            "UPDATE panel_operations SET request_json=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (json.dumps(request,ensure_ascii=False,sort_keys=True,separators=(",",":")),
             int(operation_id)),
        )
        await db.commit()
    _node, client = build_node_agent_client(cfg.database_path, cfg.encryption_key, node_id)
    try:
        health = await client.health()
        capabilities = await client.capabilities()
        if health.get("ok") is not True or not capabilities.get("wireguard", {}).get("available"):
            raise RuntimeError("The selected Node Agent does not report WireGuard as available.")
        peer = await client.provision_wireguard_peer(
            name=username, public_key=public_key,
            quota_bytes=quota_bytes, expires_at_ms=expiry_ms,
        )
        config_text = render_wireguard_client_config(private_key, peer)
        encrypted = SecretBox(cfg.encryption_key).enc(private_key)
        values = (
            int(order["telegram_id"]), username, "wg-c", 0,
            str(peer["peer_id"]), encrypted, f"{username}@node-agent.invalid",
            volume_gb, expiry_ms, "active", int(order["id"]), "udp",
        )
        link = {
            "panel_type": "node_agent", "panel_instance_id": node_id,
            "provider_user_id": str(peer["peer_id"]), "provider_username": username,
            "subscription_url": "", "group_ids": [],
            "metadata": {"public_key": public_key, "quota_bytes": quota_bytes,
                         "expires_at_ms": expiry_ms, "address": str(peer["address"])},
            "operation_result": {"peer_id": str(peer["peer_id"]), "public_key": public_key,
                                 "address": str(peer["address"]), "quota_bytes": quota_bytes,
                                 "expires_at_ms": expiry_ms},
        }
        await finish_order(cfg.database_path, int(order["id"]), str(peer["peer_id"]),
                           values, provider_link=link, panel_operation_id=int(operation_id))
        return {"identity": str(peer["peer_id"]), "filename": f"{username}.conf",
                "file_content": config_text.encode("utf-8"), "credential": private_key,
                "expiry_ms": expiry_ms, "volume_gb": volume_gb,
                "username": username, "transport": "udp"}
    finally:
        await client.close()

async def node_agent_peer_usage(client, peer_id: str) -> dict:
    """Return the exact persisted peer counters from the recorded Node Agent."""
    peer_id = str(peer_id or "").strip()
    if not peer_id:
        raise ValueError("Node Agent peer identity is missing.")
    peers = await client.list_wireguard_peers()
    match = next((item for item in peers if str(item.get("peer_id") or "") == peer_id), None)
    if match is None:
        raise RuntimeError("The mapped WireGuard peer is missing from its recorded Node Agent.")
    for field in ("rx_bytes_total", "tx_bytes_total", "quota_bytes", "expires_at_ms"):
        try:
            match[field] = int(match.get(field) or 0)
        except (TypeError, ValueError) as exc:
            raise RuntimeError("Node Agent returned invalid usage or limit data.") from exc
    return match

async def update_node_agent_account_limits(
    cfg, account_id: int, account, link, *, order_id: int,
    operation_type: str, quota_bytes: int, expires_at_ms: int,
    reset_usage: bool,
):
    """Update limits on the exact mapped peer and verify remote state before local finalization."""
    operation_type = str(operation_type).strip().lower()
    if operation_type not in {"renewal", "topup"}:
        raise ValueError("Unsupported Node Agent account limit operation.")
    if str(link.get("panel_type", "")).lower() != "node_agent":
        raise ValueError("Account is not linked to a Node Agent.")
    node_id = str(link.get("panel_instance_id") or "").strip()
    peer_id = str(link.get("provider_user_id") or "").strip()
    metadata = link.get("metadata") or {}
    if isinstance(metadata, str):
        metadata = json.loads(metadata)
    expected_key = str(metadata.get("public_key") or "").strip()
    if not node_id or not peer_id or not expected_key:
        raise ValueError("Node Agent account mapping is incomplete.")
    if type(quota_bytes) is not int or quota_bytes < 0 or type(expires_at_ms) is not int:
        raise ValueError("Node Agent quota or expiry is invalid.")
    # If a previous attempt reached the node but failed before local order
    # finalization, the original expiry is authoritative. This matters when a
    # renewal starts from an already-expired account: recalculating from "now"
    # on retry would change the idempotency request and strand the operation.
    from .db import connect
    async with connect(cfg.database_path) as db:
        prior = await (await db.execute("""
            SELECT request_json FROM panel_operations
            WHERE account_id=? AND order_id=? AND operation_type=?
              AND status IN ('pending','unknown')
            ORDER BY id DESC LIMIT 1
        """, (int(account_id), int(order_id), operation_type))).fetchone()
    if prior:
        try:
            stored_request = json.loads(prior["request_json"] or "{}")
        except (TypeError, ValueError) as exc:
            raise RuntimeError("Stored Node Agent limit operation is invalid.") from exc
        identity = {"panel_type":"node_agent","panel_instance_id":node_id,
                    "peer_id":peer_id,"quota_bytes":quota_bytes,
                    "reset_usage":bool(reset_usage)}
        if any(stored_request.get(key) != value for key, value in identity.items()):
            raise RuntimeError("Unresolved Node Agent limit operation does not match this order and account.")
        stored_expiry = stored_request.get("expires_at_ms")
        if type(stored_expiry) is not int or stored_expiry <= 0:
            raise RuntimeError("Stored Node Agent limit operation has an invalid expiry.")
        expires_at_ms = stored_expiry
    operation, created = await begin_panel_operation(
        cfg.database_path, account_id=int(account_id), order_id=int(order_id),
        operation_type=operation_type,
        idempotency_key=f"order:{int(order_id)}:node-agent:{operation_type}",
        request={"panel_type":"node_agent","panel_instance_id":node_id,
                 "peer_id":peer_id,"quota_bytes":quota_bytes,
                 "expires_at_ms":expires_at_ms,"reset_usage":bool(reset_usage)},
    )
    if not created and operation.get("status") not in {"pending", "unknown"}:
        raise RuntimeError("This Node Agent limit update has already been finalized.")
    client = None
    try:
        _node, client = build_node_agent_client(
            cfg.database_path, cfg.encryption_key, node_id
        )
        peers = await client.list_wireguard_peers()
        current = next((p for p in peers if str(p.get("peer_id")) == peer_id), None)
        if current is None or str(current.get("public_key")) != expected_key:
            raise RuntimeError("Remote WireGuard peer identity does not match the stored account mapping.")
        await client.update_wireguard_peer_limits(
            peer_id, quota_bytes=quota_bytes, expires_at_ms=expires_at_ms,
            reset_usage=bool(reset_usage),
        )
        readback = await client.list_wireguard_peers()
        verified = next((p for p in readback if str(p.get("peer_id")) == peer_id), None)
        if (verified is None or str(verified.get("public_key")) != expected_key
                or not bool(verified.get("enabled")) or bool(verified.get("expired"))
                or int(verified.get("quota_bytes") or 0) != quota_bytes
                or int(verified.get("expires_at_ms") or 0) != expires_at_ms):
            raise RuntimeError("Node Agent did not confirm the requested WireGuard limits.")
        metadata.update({"quota_bytes":quota_bytes,"expires_at_ms":expires_at_ms})
        from .db import connect
        async with connect(cfg.database_path) as db:
            cur = await db.execute(
                """UPDATE panel_account_links SET metadata_json=?,updated_at=CURRENT_TIMESTAMP
                   WHERE account_id=? AND panel_type='node_agent'
                     AND panel_instance_id=? AND provider_user_id=?""",
                (json.dumps(metadata,ensure_ascii=False,sort_keys=True),
                 int(account_id),node_id,peer_id),
            )
            await db.commit()
            if cur.rowcount != 1:
                raise RuntimeError("Node Agent account metadata could not be updated.")
        config_peer = await client.provision_wireguard_peer(
            name=str(account["username"]), public_key=expected_key,
            quota_bytes=quota_bytes, expires_at_ms=expires_at_ms,
        )
        return int(operation["id"]), verified, config_peer
    except Exception as exc:
        await finish_panel_operation(
            cfg.database_path, int(operation["id"]), status="unknown",
            error=str(exc)[:1000],
        )
        raise
    finally:
        if client is not None:
            await client.close()
