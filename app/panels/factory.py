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

def create_panel_client(cfg):
    spec = get_panel_spec(getattr(cfg, "panel_type", "vpn_ui"))
    if not spec.driver or spec.key not in _CLIENTS:
        raise VPNUIError(
            f"پنل {spec.title} در فهرست Multi-Bot وجود دارد، اما در این نسخه درایور عملیاتی ندارد. "
            "برای جلوگیری از ساخت/تمدید اشتباه حساب، اتصال متوقف شد."
        )
    client_type = _CLIENTS[spec.key]
    return client_type(cfg.panel_base_url, cfg.panel_username, cfg.panel_password,
                       verify_tls=cfg.verify_tls, dry_run=cfg.dry_run)
