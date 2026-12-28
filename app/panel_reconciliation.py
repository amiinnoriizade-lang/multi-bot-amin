"""Read-only inspection of unresolved native-panel operations.

This module never retries a write and never changes the journal. It resolves
only the exact stored panel instance and verifies the returned account identity.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from .native_panels import build_native_panel_adapter
from .panel_status import normalize_native_account_status


class ReconciliationError(RuntimeError):
    """An unresolved operation cannot be safely inspected."""


def _load_operation(path: str, operation_id: int) -> dict[str, Any]:
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT op.id, op.account_id, op.order_id, op.operation_type,
                   op.status, op.request_json, op.panel_operations_dummy,
                   a.username AS account_username, o.username AS order_username
            FROM panel_operations op
            LEFT JOIN accounts a ON a.id=op.account_id
            LEFT JOIN orders o ON o.id=op.order_id
            WHERE op.id=?
            """.replace(", op.panel_operations_dummy", ""),
            (int(operation_id),),
        ).fetchone()
    if row is None:
        raise ReconciliationError("عملیات موردنظر پیدا نشد.")
    item = dict(row)
    if item["status"] not in ("pending", "unknown"):
        raise ReconciliationError("فقط عملیات pending یا unknown قابل بررسی هستند.")
    try:
        request = json.loads(item.pop("request_json") or "{}")
    except (TypeError, ValueError) as exc:
        raise ReconciliationError("اطلاعات مسیریابی عملیات قابل خواندن نیست.") from exc
    if not isinstance(request, dict):
        raise ReconciliationError("اطلاعات مسیریابی عملیات معتبر نیست.")
    item["request"] = request
    return item


async def inspect_unresolved_operation(
    path: str, encryption_key: str, operation_id: int,
) -> dict[str, Any]:
    """Read the exact provider user for an unresolved operation, without writes."""
    operation = _load_operation(path, operation_id)
    request = operation["request"]
    panel_type = str(request.get("panel_type") or "").strip().lower()
    instance_id = str(request.get("panel_instance_id") or "").strip()
    if not panel_type or not instance_id:
        raise ReconciliationError("نوع پنل یا شناسه نمونهٔ پنل در گزارش عملیات ثبت نشده است.")

    expected_username = str(
        operation.get("account_username")
        or operation.get("order_username")
        or request.get("username")
        or ""
    ).strip()
    requested_username = str(request.get("username") or "").strip()
    if expected_username and requested_username and expected_username.casefold() != requested_username.casefold():
        raise ReconciliationError("نام کاربری ثبت‌شده در سفارش با گزارش عملیات یکسان نیست.")
    username = expected_username or requested_username
    if not username:
        raise ReconciliationError("نام کاربری برای جست‌وجوی امن کاربر ثبت نشده است.")

    # The factory reads credentials only from this exact enabled registry entry.
    instance, client, adapter = build_native_panel_adapter(path, encryption_key, instance_id)
    try:
        if str(instance.get("panel_type") or "").lower() != panel_type:
            raise ReconciliationError("نوع پنل نمونهٔ ثبت‌شده با نوع پنل عملیات یکسان نیست.")

        if panel_type == "pasarguard":
            user = await client.get_user_by_username(username)
        elif panel_type == "remnawave":
            user = await client.get_user_by_username(username)
        else:
            user = await client.get_user(username)

        if not isinstance(user, dict):
            raise ReconciliationError("پنل مقصد رکورد کاربر معتبری برنگرداند.")
        returned_username = str(user.get("username") or "").strip()
        if not returned_username or returned_username.casefold() != username.casefold():
            raise ReconciliationError("هویت کاربر برگشتی با نام کاربری عملیات مطابقت ندارد.")

        expected_provider_id = str(request.get("provider_user_id") or "").strip()
        actual_provider_id = str(user.get("id") or user.get("user_id") or "").strip()
        if expected_provider_id and actual_provider_id and expected_provider_id != actual_provider_id:
            raise ReconciliationError("شناسه کاربر پنل با شناسه ذخیره‌شده در گزارش مطابقت ندارد.")

        normalized = normalize_native_account_status(panel_type, user)
        # Return only safe operational facts. Never return the raw provider payload,
        # subscription URL, credentials, or request journal.
        return {
            "operation_id": int(operation["id"]),
            "operation_type": str(operation["operation_type"]),
            "operation_status": str(operation["status"]),
            "panel_type": panel_type,
            "panel_instance_id": instance_id,
            "provider_user_id": actual_provider_id or expected_provider_id or None,
            "username": returned_username,
            "provider_status": normalized["status"],
            "online": normalized["online"],
            "used_bytes": normalized["used_bytes"],
            "limit_bytes": normalized["limit_bytes"],
            "remaining_bytes": normalized["remaining_bytes"],
            "unlimited_quota": normalized["unlimited_quota"],
            "expires_at": normalized["expires_at"],
            "inspection_only": True,
        }
    finally:
        await client.close()
