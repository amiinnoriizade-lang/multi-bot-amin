"""Provider-neutral, conservative normalization of native VPN account status."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


_STATUS_ALIASES = {
    "active": "active", "enabled": "active", "on": "active", "running": "active",
    "disabled": "disabled", "inactive": "disabled", "off": "disabled",
    "expired": "expired", "expiry": "expired",
    "limited": "quota_exhausted", "quota_exhausted": "quota_exhausted",
    "traffic_limited": "quota_exhausted", "data_limit_reached": "quota_exhausted",
    "pending": "pending", "on_hold": "pending", "processing": "pending",
    "error": "error", "invalid": "error",
}


def _integer(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number >= 0 else None


def _expiry(value: Any) -> datetime | None:
    if value in (None, "", 0, "0") or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        seconds = float(value) / 1000 if float(value) > 100_000_000_000 else float(value)
        try:
            return datetime.fromtimestamp(seconds, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def normalize_native_account_status(
    panel_type: str, user: dict[str, Any], *, now: datetime | None = None,
) -> dict[str, Any]:
    """Normalize provider fields without inventing online state."""
    if not isinstance(user, dict):
        raise TypeError("Provider user must be an object.")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    else:
        now = now.astimezone(timezone.utc)

    raw_status = user.get("status")
    if raw_status is None:
        raw_status = user.get("state")
    normalized = _STATUS_ALIASES.get(str(raw_status or "").strip().lower(), "unknown")

    enabled = user.get("enabled")
    if enabled is None and "is_disabled" in user:
        disabled = user.get("is_disabled")
        if isinstance(disabled, bool):
            enabled = not disabled
    if isinstance(enabled, bool):
        normalized = "active" if enabled else "disabled"

    expiry_value = user.get("expire_date")
    if expiry_value in (None, ""):
        expiry_value = user.get("expire")
    if expiry_value in (None, ""):
        expiry_value = user.get("expireAt")
    expiry = _expiry(expiry_value)
    if normalized in {"active", "unknown"} and expiry is not None and expiry <= now:
        normalized = "expired"

    traffic = user.get("userTraffic")
    traffic = traffic if isinstance(traffic, dict) else {}
    used = _integer(user.get("used_traffic"))
    if used is None:
        used = _integer(user.get("usedTraffic"))
    if used is None:
        used = _integer(traffic.get("usedTrafficBytes"))
    limit = _integer(user.get("data_limit"))
    if limit is None:
        limit = _integer(user.get("dataLimit"))
    if limit is None:
        limit = _integer(user.get("trafficLimitBytes"))
    if normalized in {"active", "unknown"} and limit not in (None, 0) and used is not None and used >= limit:
        normalized = "quota_exhausted"

    online = user.get("is_online")
    if online is None:
        online = user.get("online")
    if not isinstance(online, bool):
        online = None

    remaining = None if limit in (None, 0) or used is None else max(0, limit - used)
    return {
        "panel_type": str(panel_type or "").strip().lower(),
        "username": str(user.get("username") or ""),
        "status": normalized,
        "raw_status": str(raw_status) if raw_status is not None else None,
        "enabled": enabled if isinstance(enabled, bool) else None,
        "online": online,
        "used_bytes": used,
        "limit_bytes": limit,
        "remaining_bytes": remaining,
        "unlimited_quota": limit == 0,
        "expires_at": expiry.isoformat() if expiry else None,
    }


def native_status_label_fa(status: str) -> str:
    return {
        "active": "فعال", "disabled": "غیرفعال", "expired": "منقضی",
        "quota_exhausted": "اتمام حجم", "pending": "در انتظار",
        "error": "خطای پنل", "unknown": "نامشخص",
    }.get(str(status), "نامشخص")


def native_online_label_fa(online: bool | None) -> str:
    if online is True:
        return "آنلاین"
    if online is False:
        return "آفلاین"
    return "وضعیت اتصال نامشخص"
