"""Plan-to-native-user adapter for PasarGuard.

This module is deliberately isolated from X-UI inbound provisioning. It validates
an explicit per-plan group/proxy mapping before any remote write.
"""
from __future__ import annotations

import calendar
import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


class PasarGuardPlanError(ValueError):
    pass


@dataclass(frozen=True)
class PasarGuardPlan:
    code: str
    protocol: str
    group_ids: tuple[int, ...]
    proxy_settings: dict[str, Any]
    hwid_limit: int | None = None
    note: str = ""


def load_pasarguard_plan_map(raw: str) -> dict[str, PasarGuardPlan]:
    """Parse JSON mapping: plan_code -> protocol/group_ids/proxy_settings."""
    try:
        payload = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as exc:
        raise PasarGuardPlanError("PASARGUARD_PLAN_MAP_JSON is not valid JSON.") from exc
    if not isinstance(payload, dict) or not payload:
        raise PasarGuardPlanError("PasarGuard plan map must be a non-empty JSON object.")
    result: dict[str, PasarGuardPlan] = {}
    for raw_code, value in payload.items():
        code = str(raw_code).strip()
        if not code or not isinstance(value, dict):
            raise PasarGuardPlanError("Each PasarGuard plan entry must be an object with a plan code.")
        protocol = str(value.get("protocol") or "").strip().lower()
        groups = value.get("group_ids")
        proxy = value.get("proxy_settings")
        if not protocol or not isinstance(groups, list) or not groups:
            raise PasarGuardPlanError(f"Plan {code}: protocol and non-empty group_ids are required.")
        try:
            group_ids = tuple(sorted({int(item) for item in groups}))
        except (TypeError, ValueError) as exc:
            raise PasarGuardPlanError(f"Plan {code}: group_ids must contain positive integers.") from exc
        if any(item <= 0 for item in group_ids):
            raise PasarGuardPlanError(f"Plan {code}: group_ids must contain positive integers.")
        if not isinstance(proxy, dict) or not proxy:
            raise PasarGuardPlanError(f"Plan {code}: proxy_settings must be a non-empty object.")
        hwid = value.get("hwid_limit")
        if hwid is not None and (isinstance(hwid, bool) or int(hwid) <= 0):
            raise PasarGuardPlanError(f"Plan {code}: hwid_limit must be a positive integer.")
        result[code] = PasarGuardPlan(
            code=code, protocol=protocol, group_ids=group_ids,
            proxy_settings=proxy, hwid_limit=int(hwid) if hwid is not None else None,
            note=str(value.get("note") or "")[:500],
        )
    return result


def _expiry_from_months(months: int, now_ms: int | None = None) -> str | int:
    months = int(months)
    if months < 0 or months > 120:
        raise ValueError("Plan duration must be between 0 and 120 months.")
    if months == 0:
        return 0
    base_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    base = datetime.fromtimestamp(base_ms / 1000, tz=timezone.utc)
    month_index = base.month - 1 + months
    year = base.year + month_index // 12
    month = month_index % 12 + 1
    day = min(base.day, calendar.monthrange(year, month)[1])
    target = base.replace(year=year, month=month, day=day)
    return target.isoformat()


class PasarGuardSalesAdapter:
    """Create native PasarGuard users from explicitly mapped Multi-Bot plans."""

    def __init__(self, client, plan_map: dict[str, PasarGuardPlan]):
        self.client = client
        self.plan_map = dict(plan_map)

    async def get_user(self, provider_user_id: str | int) -> dict[str, Any]:
        return await self.client.get_user(int(provider_user_id))

    async def delete_user(self, provider_user_id: str | int) -> Any:
        return await self.client.delete_user(int(provider_user_id))

    async def set_user_enabled(self, provider_user_id: str | int, enabled: bool) -> dict[str, Any]:
        return await self.client.set_user_enabled(int(provider_user_id), enabled)

    def plan_for_order(self, order: Any) -> PasarGuardPlan:
        code = str(order["plan_code"])
        plan = self.plan_map.get(code)
        if plan is None:
            raise PasarGuardPlanError(
                f"Plan {code} has no PasarGuard group/proxy mapping; remote provisioning was not attempted."
            )
        if str(order["protocol"]).strip().lower() != plan.protocol:
            raise PasarGuardPlanError(
                f"Plan {code} is mapped to {plan.protocol}, not {order['protocol']}."
            )
        return plan

    async def create_from_order(self, order: Any) -> dict[str, Any]:
        plan = self.plan_for_order(order)
        volume_gb = int(order["volume_gb"])
        if volume_gb < 0:
            raise ValueError("Order quota cannot be negative.")
        user = await self.client.create_user(
            username=str(order["username"]),
            group_ids=list(plan.group_ids),
            proxy_settings=plan.proxy_settings,
            data_limit=volume_gb * 1024**3,
            expire=_expiry_from_months(int(order["months"])),
            hwid_limit=plan.hwid_limit,
            note=plan.note or f"Multi-Bot order {int(order['id'])}",
        )
        user_id = int(user["id"])
        # Subscription URL must be read back from PasarGuard; never synthesize it.
        subscription_url = await self.client.get_subscription_url(user_id)
        return {
            "provider_user_id": str(user_id),
            "provider_username": str(user["username"]),
            "subscription_url": subscription_url,
            "group_ids": list(plan.group_ids),
            "metadata": {
                "protocol": plan.protocol,
                "volume_gb": volume_gb,
                "months": int(order["months"]),
                "hwid_limit": plan.hwid_limit,
            },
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
        if parsed < minimum or (maximum is not None and parsed > maximum):
            bound = f" between {minimum} and {maximum}" if maximum is not None else f" at least {minimum}"
            raise ValueError(f"{field} must be{bound}.")
        return parsed

    async def add_quota(self, provider_user_id: str | int, gigabytes: int) -> dict[str, Any]:
        amount = self._whole_number(gigabytes, "Top-up GB", 1)
        return await self.client.add_user_quota(int(provider_user_id), amount * 1024**3)

    async def renew(self, provider_user_id: str | int, months: int) -> dict[str, Any]:
        months = self._whole_number(months, "Renewal months", 1, 120)
        # Calendar months are not fixed 30-day intervals. Read current expiry,
        # calculate a calendar target, and preserve quota/usage with a single PUT.
        current = await self.client.get_user(int(provider_user_id))
        raw_expire = current.get("expire")
        if raw_expire in (None, 0, "0", ""):
            raise ValueError("Unlimited-expiry users cannot be renewed.")
        try:
            expiry = datetime.fromisoformat(str(raw_expire).replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("PasarGuard returned an invalid expiry timestamp.") from exc
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        base = max(expiry.astimezone(timezone.utc), now)
        month_index = base.month - 1 + months
        year = base.year + month_index // 12
        month = month_index % 12 + 1
        day = min(base.day, calendar.monthrange(year, month)[1])
        new_expiry = base.replace(year=year, month=month, day=day)
        old_limit = int(current.get("data_limit") or 0)
        old_used = int(current.get("used_traffic") or 0)
        updated = await self.client.modify_user(
            int(provider_user_id), {"expire": new_expiry.isoformat()}
        )
        if (int(updated.get("data_limit") or 0) != old_limit
                or int(updated.get("used_traffic") or 0) != old_used):
            raise RuntimeError("PasarGuard changed quota/usage during renewal; manual review is required.")
        return updated


def order_uses_pasarguard(order: Any, adapter: PasarGuardSalesAdapter | None) -> bool:
    """Route only explicitly mapped direct-manager plans to the configured PasarGuard instance.

    Unmapped plans retain the existing VPN-UI/X-UI route. Representative plans
    cannot inherit a manager-owned PasarGuard route implicitly.
    """
    if adapter is None:
        return False
    code = str(order["plan_code"])
    if code not in adapter.plan_map:
        return False
    if order["representative_id"] is not None:
        raise PasarGuardPlanError(
            f"Plan {code} is routed to the manager's PasarGuard instance and cannot be sold by a representative."
        )
    adapter.plan_for_order(order)
    return True
