"""Durable provider-account mapping and per-account operation journal.

These tables deliberately sit beside the legacy X-UI-shaped `accounts` table.
They let native user/subscription panels keep their own identifiers without
misusing inbound_id, panel_identity, or panel_client_id.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any


async def ensure_panel_account_schema(db) -> None:
    await db.executescript("""
    CREATE TABLE IF NOT EXISTS panel_account_links (
        account_id INTEGER PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
        panel_type TEXT NOT NULL,
        panel_instance_id TEXT NOT NULL,
        provider_user_id TEXT NOT NULL,
        provider_username TEXT NOT NULL COLLATE NOCASE,
        subscription_url TEXT NOT NULL DEFAULT '',
        group_ids_json TEXT NOT NULL DEFAULT '[]',
        metadata_json TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(panel_type, panel_instance_id, provider_user_id),
        UNIQUE(panel_type, panel_instance_id, provider_username)
    );
    CREATE INDEX IF NOT EXISTS idx_panel_account_links_provider
      ON panel_account_links(panel_type, panel_instance_id, provider_username);

    CREATE TABLE IF NOT EXISTS panel_operations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        account_id INTEGER REFERENCES accounts(id) ON DELETE CASCADE,
        order_id INTEGER REFERENCES orders(id) ON DELETE CASCADE,
        operation_type TEXT NOT NULL CHECK(operation_type IN
          ('create','renewal','topup','enable','disable','delete')),
        idempotency_key TEXT NOT NULL UNIQUE,
        status TEXT NOT NULL DEFAULT 'pending'
          CHECK(status IN ('pending','succeeded','failed','unknown')),
        request_json TEXT NOT NULL DEFAULT '{}',
        result_json TEXT NOT NULL DEFAULT '{}',
        error TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        completed_at TEXT,
        CHECK((operation_type='create' AND order_id IS NOT NULL)
           OR (operation_type<>'create' AND account_id IS NOT NULL))
    );
    CREATE INDEX IF NOT EXISTS idx_panel_operations_account
      ON panel_operations(account_id, id DESC);
    CREATE UNIQUE INDEX IF NOT EXISTS idx_panel_operations_one_active
      ON panel_operations(account_id)
      WHERE account_id IS NOT NULL AND status IN ('pending','unknown');
    CREATE UNIQUE INDEX IF NOT EXISTS idx_panel_operations_one_active_order
      ON panel_operations(order_id)
      WHERE operation_type='create' AND status IN ('pending','unknown');
    """)


def _json_dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


async def bind_panel_account(
    path: str,
    *,
    account_id: int,
    panel_type: str,
    panel_instance_id: str,
    provider_user_id: str | int,
    provider_username: str,
    subscription_url: str = "",
    group_ids: list[int] | None = None,
    metadata: dict[str, Any] | None = None,
) -> int:
    """Create an immutable provider mapping; never silently rebind an account."""
    values = (
        int(account_id), str(panel_type).strip().lower(),
        str(panel_instance_id).strip(), str(provider_user_id).strip(),
        str(provider_username).strip(), str(subscription_url or "").strip(),
        _json_dump(group_ids or []), _json_dump(metadata or {}),
    )
    if values[0] <= 0 or not all(values[1:5]):
        raise ValueError("A valid account, panel type/instance and provider user identity are required.")
    if not isinstance(group_ids, (list, type(None))):
        raise ValueError("group_ids must be a list.")
    if not isinstance(metadata, (dict, type(None))):
        raise ValueError("metadata must be an object.")
    from .db import connect
    async with connect(path) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            cur = await db.execute("""
              INSERT INTO panel_account_links
                (account_id,panel_type,panel_instance_id,provider_user_id,
                 provider_username,subscription_url,group_ids_json,metadata_json)
              VALUES(?,?,?,?,?,?,?,?)
            """, values)
            await db.commit()
            return int(cur.lastrowid)
        except sqlite3.IntegrityError as exc:
            await db.rollback()
            raise ValueError("This account or provider identity is already linked; refusing an implicit rebind.") from exc


async def get_panel_account_link(path: str, account_id: int) -> dict[str, Any] | None:
    from .db import connect
    async with connect(path) as db:
        row = await (await db.execute(
            "SELECT * FROM panel_account_links WHERE account_id=?", (int(account_id),)
        )).fetchone()
    if not row:
        return None
    result = dict(row)
    result["group_ids"] = json.loads(result.pop("group_ids_json"))
    result["metadata"] = json.loads(result.pop("metadata_json"))
    return result


async def begin_panel_operation(
    path: str,
    *,
    account_id: int | None = None,
    order_id: int | None = None,
    operation_type: str,
    idempotency_key: str,
    request: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], bool]:
    """Atomically journal an operation and serialize mutations per account.

    Returns (existing_or_new_row, created). An existing idempotency key is
    returned without re-execution. Pending/unknown operations block a second
    mutation until reconciled.
    """
    operation_type = str(operation_type).strip().lower()
    key = str(idempotency_key).strip()
    if (operation_type not in {"create", "renewal", "topup", "enable", "disable", "delete"}
        or not key or len(key) > 200
        or (operation_type == "create" and (order_id is None or int(order_id) <= 0))
        or (operation_type != "create" and (account_id is None or int(account_id) <= 0))):
        raise ValueError("Invalid panel operation identity.")
    request_json = _json_dump(request or {})
    from .db import connect
    async with connect(path) as db:
        await db.execute("BEGIN IMMEDIATE")
        existing = await (await db.execute(
            "SELECT * FROM panel_operations WHERE idempotency_key=?", (key,)
        )).fetchone()
        if existing:
            row = dict(existing)
            stored_request = json.loads(row["request_json"] or "{}")
            incoming_request = json.loads(request_json)
            # A Node Agent create operation may append encrypted, panel-generated
            # WireGuard key material after journaling. Retries must match the
            # original order identity while preserving that same keypair.
            if (operation_type == "create"
                    and stored_request.get("panel_type") == "node_agent"
                    and "wg_private_key_enc" in stored_request
                    and "wg_public_key" in stored_request):
                stored_request.pop("wg_private_key_enc", None)
                stored_request.pop("wg_public_key", None)
                # The Node Agent create flow journals the generated limits as
                # well as the keypair. They are derived once and reused by the
                # provisioning function; they are not part of the caller's
                # original order identity used to look up this idempotency key.
                stored_request.pop("wg_expires_at_ms", None)
                stored_request.pop("wg_quota_bytes", None)
            if ((account_id is not None and row["account_id"] != int(account_id))
                or row["order_id"] != (int(order_id) if order_id is not None else None)
                or row["operation_type"] != operation_type
                or _json_dump(stored_request) != request_json):
                await db.rollback()
                raise ValueError("Idempotency key was already used for a different operation.")
            await db.commit()
            return row, False
        if operation_type == "create":
            active = await (await db.execute("""
              SELECT id,status FROM panel_operations
              WHERE order_id=? AND operation_type='create'
                AND status IN ('pending','unknown') LIMIT 1
            """, (int(order_id),))).fetchone()
        else:
            active = await (await db.execute("""
              SELECT id,status FROM panel_operations
              WHERE account_id=? AND status IN ('pending','unknown') LIMIT 1
            """, (int(account_id),))).fetchone()
        if active:
            await db.rollback()
            raise RuntimeError(
                f"Account has unresolved panel operation {active['id']} ({active['status']})."
            )
        try:
            cur = await db.execute("""
              INSERT INTO panel_operations
                (account_id,order_id,operation_type,idempotency_key,request_json)
              VALUES(?,?,?,?,?)
            """, (int(account_id) if account_id is not None else None,
                  int(order_id) if order_id is not None else None,
                  operation_type, key, request_json))
        except sqlite3.IntegrityError:
            await db.rollback()
            raise
        row = await (await db.execute(
            "SELECT * FROM panel_operations WHERE id=?", (int(cur.lastrowid),)
        )).fetchone()
        await db.commit()
        return dict(row), True


async def find_unresolved_panel_operation(
    path: str, *, account_id: int, operation_type: str, request: dict[str, Any]
) -> dict[str, Any] | None:
    """Find a matching pending/unknown account operation so retries reuse its key."""
    from .db import connect
    async with connect(path) as db:
        row = await (await db.execute("""
            SELECT * FROM panel_operations
            WHERE account_id=? AND status IN ('pending','unknown')
            ORDER BY id DESC LIMIT 1
        """, (int(account_id),))).fetchone()
    if row is None:
        return None
    value = dict(row)
    try:
        stored_request = json.loads(value.get("request_json") or "{}")
    except (TypeError, ValueError) as exc:
        raise RuntimeError("Unresolved panel operation has invalid request data.") from exc
    if value.get("operation_type") != str(operation_type).strip().lower() or stored_request != (request or {}):
        raise RuntimeError(
            f"Account has unresolved panel operation {value['id']} ({value['operation_type']}); reconcile it before another action."
        )
    return value


async def finish_panel_operation(
    path: str,
    operation_id: int,
    *,
    status: str,
    result: dict[str, Any] | None = None,
    error: str | None = None,
    account_id: int | None = None,
) -> bool:
    """Resolve a pending/unknown operation after a panel response or reconciliation."""
    status = str(status).strip().lower()
    if status not in {"succeeded", "failed", "unknown"}:
        raise ValueError("Operation status must be succeeded, failed or unknown.")
    from .db import connect
    async with connect(path) as db:
        cur = await db.execute("""
          UPDATE panel_operations
          SET status=?,result_json=?,error=?,account_id=COALESCE(?,account_id),
              updated_at=CURRENT_TIMESTAMP,
              completed_at=CASE WHEN ? IN ('succeeded','failed') THEN CURRENT_TIMESTAMP ELSE NULL END
          WHERE id=? AND status IN ('pending','unknown')
        """, (status, _json_dump(result or {}), str(error)[:1000] if error else None,
              int(account_id) if account_id is not None else None,
              status, int(operation_id)))
        await db.commit()
        return cur.rowcount == 1



async def reconcile_panel_operation_not_applied(
    path: str,
    operation_id: int,
    *,
    actor: str,
    note: str,
) -> bool:
    """Resolve an unknown operation only after an operator confirms no remote mutation.

    This does not call the provider and never guesses from a timeout. For a
    create operation it returns the paid order to review only after the
    operation journal is atomically marked failed, allowing a controlled retry.
    """
    actor = str(actor or "").strip()
    note = str(note or "").strip()
    if not actor or len(actor) > 128:
        raise ValueError("A valid reconciliation actor is required.")
    if len(note) < 12 or len(note) > 1000:
        raise ValueError("Reconciliation note must be between 12 and 1000 characters.")
    from .db import connect
    async with connect(path) as db:
        await db.execute("BEGIN IMMEDIATE")
        row = await (await db.execute(
            "SELECT id,order_id,operation_type,status FROM panel_operations WHERE id=?",
            (int(operation_id),),
        )).fetchone()
        if row is None:
            await db.rollback()
            raise ValueError("Panel operation was not found.")
        if row["status"] == "failed":
            prior = await (await db.execute(
                "SELECT result_json FROM panel_operations WHERE id=?", (int(operation_id),)
            )).fetchone()
            try:
                prior_result = json.loads(prior["result_json"] or "{}") if prior else {}
            except (TypeError, ValueError):
                prior_result = {}
            await db.rollback()
            if prior_result.get("reconciliation") == "provider_confirmed_not_applied":
                return False
            raise ValueError("Only an unknown operation can be reconciled as not applied.")
        if row["status"] != "unknown":
            await db.rollback()
            raise ValueError("Only an unknown operation can be reconciled as not applied.")
        if row["order_id"] is not None:
            order = await (await db.execute(
                "SELECT status FROM orders WHERE id=?", (int(row["order_id"]),)
            )).fetchone()
            if order is None or order["status"] != "provisioning_unknown":
                await db.rollback()
                raise ValueError("Related order is not in the expected unknown state.")
        result = _json_dump({
            "reconciliation": "provider_confirmed_not_applied",
            "actor": actor,
            "note": note,
        })
        cur = await db.execute("""
            UPDATE panel_operations
            SET status='failed',result_json=?,error=NULL,
                updated_at=CURRENT_TIMESTAMP,completed_at=CURRENT_TIMESTAMP
            WHERE id=? AND status='unknown'
        """, (result, int(operation_id)))
        if cur.rowcount != 1:
            await db.rollback()
            return False
        if row["order_id"] is not None:
            order_cur = await db.execute("""
                UPDATE orders SET status='review',error=NULL,updated_at=CURRENT_TIMESTAMP
                WHERE id=? AND status='provisioning_unknown'
            """, (int(row["order_id"]),))
            if order_cur.rowcount != 1:
                await db.rollback()
                raise ValueError("Related order changed during reconciliation; no state was changed.")
        await db.commit()
        return True


async def list_unresolved_panel_operations(
    path: str,
    *,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Return a safe, bounded summary of pending/unknown operations.

    Deliberately excludes request/result JSON and idempotency keys: those may
    contain provider identifiers or subscription secrets and are not needed
    to decide which records require manual reconciliation.
    """
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
        raise ValueError("limit must be an integer between 1 and 500.")
    from .db import connect
    async with connect(path) as db:
        rows = await (await db.execute("""
            SELECT op.id, op.account_id, op.order_id, op.operation_type,
                   op.status, op.error, op.created_at, op.updated_at,
                   op.request_json,
                   a.username AS account_username, o.username AS order_username
            FROM panel_operations op
            LEFT JOIN accounts a ON a.id=op.account_id
            LEFT JOIN orders o ON o.id=op.order_id
            WHERE op.status IN ('pending','unknown')
            ORDER BY op.id ASC
            LIMIT ?
        """, (limit,))).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        try:
            request = json.loads(item.pop("request_json") or "{}")
        except (TypeError, ValueError):
            request = {}
        # Expose only routing identity needed for manual reconciliation.
        # Never return the raw journal payload, subscription URLs or credentials.
        for key in ("panel_type", "panel_instance_id", "provider_user_id"):
            value = request.get(key)
            item[key] = str(value)[:128] if value is not None else None
        result.append(item)
    return result
