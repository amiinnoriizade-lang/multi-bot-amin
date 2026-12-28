"""Plan mapping and lifecycle adapter for Remnawave v3.4.x."""
from __future__ import annotations

import calendar
import json
import re
from datetime import datetime, timezone
from typing import Any


class RemnawavePlanError(ValueError):
    pass


_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-8][0-9a-fA-F]{3}-[89aAbB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$")
_PROTOCOLS = {"vless", "trojan", "shadowsocks"}


def load_remnawave_plan_map(raw: str) -> dict[str, dict[str, Any]]:
    try:
        payload = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as exc:
        raise RemnawavePlanError("Remnawave plan map must be valid JSON.") from exc
    if not isinstance(payload, dict) or not payload:
        raise RemnawavePlanError("Remnawave plan map must be a non-empty object.")
    result = {}
    for raw_code, value in payload.items():
        code = str(raw_code).strip()
        if not code or not isinstance(value, dict):
            raise RemnawavePlanError("Each Remnawave plan entry must be an object.")
        protocol = str(value.get("protocol") or "").strip().lower()
        if protocol not in _PROTOCOLS:
            raise RemnawavePlanError(f"Plan {code}: protocol must be vless, trojan or shadowsocks.")
        squads = value.get("active_internal_squads") or []
        if (not isinstance(squads, list) or
                any(not isinstance(x, str) or not _UUID.fullmatch(x) for x in squads) or
                len(set(squads)) != len(squads)):
            raise RemnawavePlanError(f"Plan {code}: active_internal_squads must contain unique UUIDs.")
        external = value.get("external_squad_uuid")
        if external is not None and (not isinstance(external, str) or not _UUID.fullmatch(external)):
            raise RemnawavePlanError(f"Plan {code}: external_squad_uuid must be a UUID.")
        if not squads and not external:
            raise RemnawavePlanError(f"Plan {code}: configure at least one internal or external squad.")
        strategy = str(value.get("traffic_limit_strategy") or "NO_RESET").upper()
        if strategy != "NO_RESET":
            raise RemnawavePlanError(f"Plan {code}: only NO_RESET is supported for cumulative quota top-ups.")
        result[code] = {
            "protocol": protocol, "active_internal_squads": list(squads),
            "external_squad_uuid": external, "traffic_limit_strategy": strategy,
            "description": str(value.get("description") or "")[:500],
        }
    return result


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


def _parse_expiry(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def _calendar_expiry(months: int, base: datetime | None = None) -> datetime:
    if isinstance(months, bool) or int(months) != months or not 1 <= int(months) <= 120:
        raise ValueError("Remnawave duration must be a whole number between 1 and 120 months.")
    base = base or datetime.now(timezone.utc)
    idx = base.month - 1 + int(months)
    year, month = base.year + idx // 12, idx % 12 + 1
    return base.replace(year=year, month=month,
                        day=min(base.day, calendar.monthrange(year, month)[1]))


def _user_traffic(user: dict[str, Any]) -> dict[str, Any]:
    value = user.get("userTraffic")
    if not isinstance(value, dict) or "usedTrafficBytes" not in value:
        raise RuntimeError("Remnawave user response is missing userTraffic.usedTrafficBytes.")
    return value


def _nonnegative_int(value: Any, field: str) -> int:
    if isinstance(value, bool):
        raise RuntimeError(f"Remnawave response has invalid {field}.")
    try:
        result = int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise RuntimeError(f"Remnawave response has invalid {field}.") from exc
    if result < 0 or result != value:
        raise RuntimeError(f"Remnawave response has invalid {field}.")
    return result


class RemnawaveSalesAdapter:
    def __init__(self, client, plan_map: dict[str, dict[str, Any]]):
        self.client, self.plan_map = client, dict(plan_map)

    def plan_for_order(self, order: Any) -> dict[str, Any]:
        code = str(order["plan_code"])
        plan = self.plan_map.get(code)
        if plan is None:
            raise RemnawavePlanError(f"Plan {code} has no Remnawave mapping; no remote write was attempted.")
        if str(order["protocol"]).strip().lower() != plan["protocol"]:
            raise RemnawavePlanError(f"Plan {code} is mapped to {plan['protocol']}, not {order['protocol']}.")
        return plan

    async def get_user(self, provider_user_id: str | int) -> dict[str, Any]:
        return await self.client.get_user(provider_user_id)

    async def create_from_order(self, order: Any) -> dict[str, Any]:
        plan = self.plan_for_order(order)
        volume = _whole_number(order["volume_gb"], "Quota GB", 0)
        months = _whole_number(order["months"], "Duration months", 1, 120)
        expiry = _calendar_expiry(months).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        payload = {
            "username": str(order["username"]),
            "status": "ACTIVE",
            "expireAt": expiry,
            "trafficLimitBytes": volume * 1024**3,
            "trafficLimitStrategy": plan["traffic_limit_strategy"],
            "activeInternalSquads": plan["active_internal_squads"],
            "externalSquadUuid": plan["external_squad_uuid"],
            "description": plan["description"] or f"Multi-Bot order {int(order['id'])}",
        }
        user = await self.client.create_user(payload)
        subscription = str(user.get("subscriptionUrl") or "").strip()
        if not subscription:
            user = await self.client.get_user_by_username(str(order["username"]))
            subscription = str(user.get("subscriptionUrl") or "").strip()
        if not subscription:
            raise RuntimeError("Remnawave did not return a panel-issued subscription URL.")
        return {
            "provider_user_id": str(user["id"]),
            "provider_username": str(user["username"]),
            "subscription_url": subscription,
            "group_ids": [],
            "metadata": {"protocol": plan["protocol"], "active_internal_squads": plan["active_internal_squads"],
                         "external_squad_uuid": plan["external_squad_uuid"],
                         "traffic_limit_strategy": plan["traffic_limit_strategy"],
                         "months": months},
            "user": user,
        }

    async def add_quota(self, provider_user_id: str | int, gigabytes: int) -> dict[str, Any]:
        amount = _whole_number(gigabytes, "Top-up GB", 1)
        current = await self.get_user(provider_user_id)
        old_limit = _nonnegative_int(current.get("trafficLimitBytes"), "trafficLimitBytes")
        if old_limit == 0:
            raise ValueError("Cannot add a finite top-up to a user with unlimited quota.")
        old_traffic = _nonnegative_int(_user_traffic(current).get("usedTrafficBytes"), "userTraffic.usedTrafficBytes")
        old_expire = current.get("expireAt")
        changes = {"trafficLimitBytes": old_limit + amount * 1024**3}
        if str(current.get("status") or "").upper() == "LIMITED":
            changes["status"] = "ACTIVE"
        await self.client.update_user(str(current["username"]), changes)
        updated = await self.get_user(provider_user_id)
        if (_nonnegative_int(updated.get("trafficLimitBytes"), "trafficLimitBytes") != old_limit + amount * 1024**3
                or _nonnegative_int(_user_traffic(updated).get("usedTrafficBytes"), "userTraffic.usedTrafficBytes") != old_traffic
                or updated.get("expireAt") != old_expire
                or (changes.get("status") == "ACTIVE" and str(updated.get("status") or "").upper() != "ACTIVE")):
            raise RuntimeError("Remnawave changed unrelated usage/expiry fields during top-up.")
        return updated

    async def renew(self, provider_user_id: str | int, months: int) -> dict[str, Any]:
        count = _whole_number(months, "Renewal months", 1, 120)
        current = await self.get_user(provider_user_id)
        old_expire = _parse_expiry(current.get("expireAt"))
        if old_expire is None:
            raise ValueError("Remnawave users must have a finite expiration date to renew.")
        new_expire = _calendar_expiry(count, max(old_expire, datetime.now(timezone.utc)))
        # The API stores millisecond ISO timestamps; compare at that precision.
        new_expire = new_expire.replace(microsecond=(new_expire.microsecond // 1000) * 1000)
        old_limit = _nonnegative_int(current.get("trafficLimitBytes"), "trafficLimitBytes")
        old_used = _nonnegative_int(_user_traffic(current).get("usedTrafficBytes"), "userTraffic.usedTrafficBytes")
        changes = {"expireAt": new_expire.isoformat(timespec="milliseconds").replace("+00:00", "Z")}
        if str(current.get("status") or "").upper() == "EXPIRED":
            changes["status"] = "ACTIVE"
        await self.client.update_user(str(current["username"]), changes)
        updated = await self.get_user(provider_user_id)
        if (_nonnegative_int(updated.get("trafficLimitBytes"), "trafficLimitBytes") != old_limit
                or _nonnegative_int(_user_traffic(updated).get("usedTrafficBytes"), "userTraffic.usedTrafficBytes") != old_used
                or _parse_expiry(updated.get("expireAt")) != new_expire):
            raise RuntimeError("Remnawave changed quota/usage during renewal; manual reconciliation is required.")
        return updated

    async def set_user_enabled(self, provider_user_id: str | int, enabled: bool) -> dict[str, Any]:
        return await self.client.set_user_enabled(provider_user_id, enabled)

    async def delete_user(self, provider_user_id: str | int) -> Any:
        return await self.client.delete_user(provider_user_id)
