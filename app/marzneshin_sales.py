"""Plan mapping and lifecycle adapter for native Marzneshin users."""
from __future__ import annotations

import calendar
import json
import time
from datetime import datetime, timezone
from typing import Any


class MarzneshinPlanError(ValueError):
    pass


def load_marzneshin_plan_map(raw: str) -> dict[str, dict[str, Any]]:
    try:
        payload = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as exc:
        raise MarzneshinPlanError("Marzneshin plan map must be valid JSON.") from exc
    if not isinstance(payload, dict) or not payload:
        raise MarzneshinPlanError("Marzneshin plan map must be a non-empty object.")
    result = {}
    for raw_code, value in payload.items():
        code = str(raw_code).strip()
        if not code or not isinstance(value, dict):
            raise MarzneshinPlanError("Each Marzneshin plan entry must be an object.")
        protocol = str(value.get("protocol") or "").strip().lower()
        service_ids = value.get("service_ids")
        if not protocol:
            raise MarzneshinPlanError(f"Plan {code}: protocol is required.")
        if (not isinstance(service_ids, list) or not service_ids
                or any(isinstance(x, bool) or not isinstance(x, int) or x <= 0 for x in service_ids)
                or len(set(service_ids)) != len(service_ids)):
            raise MarzneshinPlanError(f"Plan {code}: service_ids must be unique positive integers.")
        strategy = str(value.get("data_limit_reset_strategy") or "no_reset")
        if strategy != "no_reset":
            raise MarzneshinPlanError(f"Plan {code}: only no_reset is supported for cumulative top-ups.")
        expire_strategy = str(value.get("expire_strategy") or "fixed_date")
        if expire_strategy not in {"fixed_date", "never"}:
            raise MarzneshinPlanError(f"Plan {code}: expire_strategy must be fixed_date or never.")
        result[code] = {
            "protocol": protocol, "service_ids": list(service_ids),
            "data_limit_reset_strategy": strategy,
            "expire_strategy": expire_strategy,
            "note": str(value.get("note") or "")[:500],
        }
    return result


def _parse_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _calendar_expiry(months: int, base: datetime | None = None) -> datetime:
    if isinstance(months, bool) or int(months) != months or not 1 <= int(months) <= 120:
        raise ValueError("Marzneshin duration must be a whole number between 1 and 120 months.")
    base = base or datetime.now(timezone.utc)
    idx = base.month - 1 + int(months)
    year, month = base.year + idx // 12, idx % 12 + 1
    return base.replace(year=year, month=month,
                        day=min(base.day, calendar.monthrange(year, month)[1]))


class MarzneshinSalesAdapter:
    def __init__(self, client, plan_map: dict[str, dict[str, Any]]):
        self.client, self.plan_map = client, dict(plan_map)

    def plan_for_order(self, order: Any) -> dict[str, Any]:
        code = str(order["plan_code"])
        plan = self.plan_map.get(code)
        if plan is None:
            raise MarzneshinPlanError(f"Plan {code} has no Marzneshin mapping; no remote write was attempted.")
        if str(order["protocol"]).strip().lower() != plan["protocol"]:
            raise MarzneshinPlanError(f"Plan {code} is mapped to {plan['protocol']}, not {order['protocol']}.")
        return plan

    async def get_user(self, provider_user_id: str | int) -> dict[str, Any]:
        return await self.client.get_user(str(provider_user_id))

    async def create_from_order(self, order: Any) -> dict[str, Any]:
        plan = self.plan_for_order(order)
        volume = self._whole_number(order["volume_gb"], "Quota GB", 0)
        months = self._whole_number(order["months"], "Duration months", 0, 120)
        if months == 0 and plan["expire_strategy"] != "never":
            raise ValueError("Unlimited duration is not allowed by this plan mapping.")
        if months > 0 and plan["expire_strategy"] != "fixed_date":
            raise ValueError("Finite duration requires fixed_date expiry strategy.")
        expiry = None if months == 0 else _calendar_expiry(months).isoformat()
        payload = {
            "username": str(order["username"]),
            "service_ids": plan["service_ids"],
            "expire_strategy": "never" if months == 0 else "fixed_date",
            "expire_date": expiry,
            "data_limit": volume * 1024**3,
            "data_limit_reset_strategy": plan["data_limit_reset_strategy"],
            "note": plan["note"] or f"Multi-Bot order {int(order['id'])}",
        }
        user = await self.client.create_user(payload)
        subscription = str(user.get("subscription_url") or "").strip()
        if not subscription:
            user = await self.client.get_user(str(order["username"]))
            subscription = str(user.get("subscription_url") or "").strip()
        if not subscription:
            raise RuntimeError("Marzneshin did not return a panel-issued subscription URL.")
        return {
            "provider_user_id": str(user["username"]),
            "provider_username": str(user["username"]),
            "subscription_url": subscription,
            "group_ids": [],
            "metadata": {"protocol": plan["protocol"], "service_ids": plan["service_ids"],
                         "volume_gb": volume, "months": months},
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
        old_expire = current.get("expire_date")
        updated = await self.client.modify_user(
            str(provider_user_id), {"data_limit": old_limit + amount * 1024**3}
        )
        if (int(updated.get("data_limit") or 0) != old_limit + amount * 1024**3
                or int(updated.get("used_traffic") or 0) != old_used
                or updated.get("expire_date") != old_expire):
            raise RuntimeError("Marzneshin changed unrelated usage/expiry fields during top-up.")
        return updated

    async def renew(self, provider_user_id: str | int, months: int) -> dict[str, Any]:
        count = self._whole_number(months, "Renewal months", 1, 120)
        current = await self.get_user(provider_user_id)
        old_expire = _parse_datetime(current.get("expire_date"))
        if old_expire is None or current.get("expire_strategy") != "fixed_date":
            raise ValueError("Only fixed-date Marzneshin users can be renewed.")
        new_expire = _calendar_expiry(count, max(old_expire, datetime.now(timezone.utc)))
        old_limit, old_used = int(current.get("data_limit") or 0), int(current.get("used_traffic") or 0)
        updated = await self.client.modify_user(
            str(provider_user_id), {"expire_strategy": "fixed_date",
                                    "expire_date": new_expire.isoformat()}
        )
        if (int(updated.get("data_limit") or 0) != old_limit
                or int(updated.get("used_traffic") or 0) != old_used
                or _parse_datetime(updated.get("expire_date")) != new_expire):
            raise RuntimeError("Marzneshin changed quota/usage during renewal; manual reconciliation is required.")
        return updated

    async def set_user_enabled(self, provider_user_id: str | int, enabled: bool) -> dict[str, Any]:
        return await self.client.set_user_enabled(str(provider_user_id), enabled)

    async def delete_user(self, provider_user_id: str | int) -> Any:
        return await self.client.delete_user(str(provider_user_id))
