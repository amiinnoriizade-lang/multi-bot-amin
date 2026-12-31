"""Construct a panel client from the validated application configuration."""
from ..vpnui import VPNUIClient, VPNUIError
from .registry import get_panel_spec
from .xui import SanaeiClient, ThreeXUIClient, AlirezaXUIClient

_CLIENTS = {
    "vpn_ui": VPNUIClient,
    "sanaei": SanaeiClient,
    "3x_ui": ThreeXUIClient,
    "alireza_xui": AlirezaXUIClient,
}


class _NativeOnlyPanelClient:
    """Fail-closed placeholder when an installation uses native panel drivers only."""
    async def close(self):
        return None

    def __getattr__(self, name):
        async def unavailable(*args, **kwargs):
            raise VPNUIError(
                "این نصب اتصال VPN-UI/X-UI ندارد؛ عملیات باید از مسیر پنل بومی و پلن نگاشت‌شده انجام شود."
            )
        return unavailable


def create_vpnui_client(panel_type, base_url, username, password, verify_tls=True, dry_run=False, api_token=None):
    """Construct the exact X-UI-family client for a registered connection."""
    spec = get_panel_spec(panel_type)
    if not spec.driver or spec.key not in _CLIENTS:
        raise VPNUIError(
            f"پنل {spec.title} در فهرست Multi-Bot درایور عملیاتی ندارد؛ اتصال متوقف شد."
        )
    if api_token and spec.key not in {"sanaei", "3x_ui"}:
        raise VPNUIError("API Token فقط برای Sanaei و 3X-UI در این نسخه پشتیبانی می‌شود.")
    client_type = _CLIENTS[spec.key]
    return client_type(
        base_url, username, password, verify_tls=verify_tls,
        dry_run=dry_run, api_token=api_token,
    )


def is_native_only():
    import os
    return os.getenv("PANEL_NATIVE_ONLY", "false").strip().lower() in ("1", "true", "yes", "on")


def create_panel_client(cfg):
    if is_native_only():
        return _NativeOnlyPanelClient()
    return create_vpnui_client(
        getattr(cfg, "panel_type", "vpn_ui"), cfg.panel_base_url,
        cfg.panel_username, cfg.panel_password, cfg.verify_tls, cfg.dry_run,
        api_token=getattr(cfg, "panel_api_token", None),
    )
