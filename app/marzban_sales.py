"""Plan mapping and lifecycle adapter for native Marzban users."""
from __future__ import annotations

import calendar
import json
import time
from datetime import datetime, timezone
from typing import Any


class MarzbanPlanError(ValueError):
    pass


def load_marzban_plan_map(raw: str) -> dict[str, dict[str, Any]]:
    try:
        payload = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as exc:
        raise MarzbanPlanError("Marzban plan map must be valid JSON.") from exc
    if not isinstance(payload, dict) or not payload:
        raise MarzbanPlanError("Marzban plan map must be a non-empty object.")
    result = {}
    allowed_reset = {"no_reset"}
    for raw_code, value in payload.items():
        code = str(raw_code).strip()
        if not code or not isinstance(value, dict):
            raise MarzbanPlanError("Each Marzban plan entry must be an object with a plan code.")
        protocol = str(value.get("protocol") or "").strip().lower()
        proxies, inbounds = value.get("proxies"), value.get("inbounds")
        reset = str(value.get("data_limit_reset_strategy") or "no_reset")
        if not protocol or not isinstance(proxies, dict) or protocol not in proxies:
            raise MarzbanPlanError(f"Plan {code}: proxies must explicitly configure its protocol.")
        if not isinstance(inbounds, dict) or protocol not in inbounds:
            raise MarzbanPlanError(f"Plan {code}: inbounds must explicitly list tags for its protocol.")
        tags = inbounds[protocol]
        if not isinstance(tags, list) or not tags or any(not isinstance(x, str) or not x.strip() for x in tags):
            raise MarzbanPlanError(f"Plan {code}: explicit non-empty inbound tags are required.")
        if reset not in allowed_reset:
            raise MarzbanPlanError(f"Plan {code}: invalid data limit reset strategy.")
        result[code] = {
            "protocol": protocol, "proxies": proxies,
            "inbounds": {k: list(v) for k, v in inbounds.items()},
            "data_limit_reset_strategy": reset,
            "note": str(value.get("note") or "")[:500],
        }
    return result


def _calendar_expiry(months: int, base_seconds: int | None = None) -> int:
    months = int(months)
    if not 1 <= months <= 120:
        raise ValueError("Marzban duration must be between 1 and 120 months.")
    base = datetime.fromtimestamp(
        int(base_seconds if base_seconds is not None else time.time()), tz=timezone.utc
    )
    idx = base.month - 1 + months
    year, month = base.year + idx // 12, idx % 12 + 1
    return int(base.replace(year=year, month=month,
                            day=min(base.day, calendar.monthrange(year, month)[1])).timestamp())


class MarzbanSalesAdapter:
    def __init__(self, client, plan_map: dict[str, dict[str, Any]]):
        self.client, self.plan_map = client, dict(plan_map)

    def plan_for_order(self, order: Any) -> dict[str, Any]:
        code = str(order["plan_code"])
        plan = self.plan_map.get(code)
        if plan is None:
            raise MarzbanPlanError(f"Plan {code} has no Marzban mapping; no remote write was attempted.")
        if str(order["protocol"]).strip().lower() != plan["protocol"]:
            raise MarzbanPlanError(f"Plan {code} is mapped to {plan['protocol']}, not {order['protocol']}.")
        return plan

    async def get_user(self, provider_user_id: str | int) -> dict[str, Any]:
        return await self.client.get_user(str(provider_user_id))

    async def create_from_order(self, order: Any) -> dict[str, Any]:
        plan = self.plan_for_order(order)
        volume = int(order["volume_gb"])
        if volume < 0:
            raise ValueError("Order quota cannot be negative.")
        expiry = 0 if int(order["months"]) == 0 else _calendar_expiry(int(order["months"]))
        payload = {
            "username": str(order["username"]),
            "proxies": plan["proxies"], "inbounds": plan["inbounds"],
            "expire": expiry, "data_limit": volume * 1024**3,
            "data_limit_reset_strategy": plan["data_limit_reset_strategy"],
            "status": "active",
            "note": plan["note"] or f"Multi-Bot order {int(order['id'])}",
        }
        user = await self.client.create_user(payload)
        subscription = str(user.get("subscription_url") or "").strip()
        if not subscription:
            user = await self.client.get_user(str(order["username"]))
            subscription = str(user.get("subscription_url") or "").strip()
        if not subscription:
            raise RuntimeError("Marzban did not return a panel-issued subscription URL.")
        return {
            "provider_user_id": str(user["username"]),
            "provider_username": str(user["username"]),
            "subscription_url": subscription,
            "group_ids": [],
            "metadata": {"protocol": plan["protocol"], "volume_gb": volume,
                         "months": int(order["months"])},
            "user": user,
        }

    @staticmethod
    def _whole_number(value: Any, field: str, minimum: int, maximum: int | None = None) -> int:
        if isinstance(value, bool):
            raise ValueError(f"{field} must be a whole number.")
        try:
            parsed = int(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"{field} must be a whole number.") from exc
        if isinstance(value, float) and not value.is_integer():
            raise ValueError(f"{field} must be a whole number.")
        if isinstance(value, str) and str(parsed) != value.strip():
            raise ValueError(f"{field} must be a whole number.")
        if not isinstance(value, str) and value != parsed:
            raise ValueError(f"{field} must be a whole number.")
        if parsed < minimum or (maximum is not None and parsed > maximum):
            raise ValueError(f"{field} is outside the permitted range.")
        return parsed

    async def add_quota(self, provider_user_id: str | int, gigabytes: int) -> dict[str, Any]:
        amount = self._whole_number(gigabytes, "Top-up GB", 1)
        current = await self.get_user(provider_user_id)
        old_limit = int(current.get("data_limit") or 0)
        if old_limit == 0:
            raise ValueError("Cannot add a finite top-up to a user with unlimited quota.")
        old_used = int(current.get("used_traffic") or 0)
        old_expire = current.get("expire")
        updated = await self.client.modify_user(
            str(provider_user_id), {"data_limit": old_limit + amount * 1024**3}
        )
        if (int(updated.get("data_limit") or 0) != old_limit + amount * 1024**3
                or int(updated.get("used_traffic") or 0) != old_used
                or updated.get("expire") != old_expire):
            raise RuntimeError("Marzban changed unrelated quota usage/expiry fields during top-up.")
        return updated

    async def renew(self, provider_user_id: str | int, months: int) -> dict[str, Any]:
        count = self._whole_number(months, "Renewal months", 1, 120)
        current = await self.get_user(provider_user_id)
        old_expire = int(current.get("expire") or 0)
        if old_expire <= 0:
            raise ValueError("Unlimited-expiry Marzban users cannot be renewed.")
        new_expire = _calendar_expiry(count, max(old_expire, int(time.time())))
        old_limit, old_used = int(current.get("data_limit") or 0), int(current.get("used_traffic") or 0)
        # Renewing an expired user may reactivate it, but a deliberately
        # disabled user must remain disabled. Never overwrite provider status
        # unconditionally as that would bypass an administrator's suspension.
        changes = {"expire": new_expire}
        if str(current.get("status") or "").strip().lower() == "expired":
            changes["status"] = "active"
        updated = await self.client.modify_user(str(provider_user_id), changes)
        if (int(updated.get("expire") or 0) != new_expire
                or int(updated.get("data_limit") or 0) != old_limit
                or int(updated.get("used_traffic") or 0) != old_used):
            raise RuntimeError("Marzban changed quota/usage during renewal; manual reconciliation is required.")
        return updated

    async def set_user_enabled(self, provider_user_id: str | int, enabled: bool) -> dict[str, Any]:
        return await self.client.set_user_enabled(str(provider_user_id), enabled)

    async def delete_user(self, provider_user_id: str | int) -> Any:
        return await self.client.delete_user(str(provider_user_id))
