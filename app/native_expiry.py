"""Provider-specific native user expiry values to UTC epoch milliseconds."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def native_user_expiry_ms(user: dict[str, Any]) -> int:
    """Read the known expiry field for supported native panels.

    Marzban/PasarGuard use expire (normally epoch seconds), Marzneshin uses
    expire_date (ISO datetime), and Remnawave uses expireAt (ISO datetime).
    Missing/zero means unlimited; malformed non-empty values fail closed.
    """
    if not isinstance(user, dict):
        raise TypeError("Native provider user must be an object.")
    value = None
    for key in ("expireAt", "expire_date", "expire"):
        candidate = user.get(key)
        if candidate not in (None, ""):
            value = candidate
            break
    if value in (None, "", 0, "0"):
        return 0
    if isinstance(value, bool):
        raise ValueError("Native provider expiry is invalid.")
    if isinstance(value, (int, float)):
        number = float(value)
        if number < 0:
            raise ValueError("Native provider expiry cannot be negative.")
        milliseconds = number if number > 100_000_000_000 else number * 1000
        return int(milliseconds)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Native provider returned an invalid expiry timestamp.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.astimezone(timezone.utc).timestamp() * 1000)
