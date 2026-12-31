"""Authoritative registry of panel drivers and their implementation status."""
from dataclasses import dataclass

@dataclass(frozen=True)
class PanelSpec:
    key: str
    title: str
    status: str
    driver: str | None
    notes: str

PANEL_REGISTRY = {
    "vpn_ui": PanelSpec("vpn_ui", "VPN-UI", "stable", "vpn_ui", "Existing production integration retained from the source project."),
    "sanaei": PanelSpec("sanaei", "Sanaei (3x-ui fork)", "compatible", "xui", "Uses the X-UI API family; validate the exact panel build and enabled endpoints before production."),
    "3x_ui": PanelSpec("3x_ui", "3X-UI", "compatible", "xui", "Supports documented Bearer API token or session login; validate the exact panel build and enabled endpoints before production."),
    "alireza_xui": PanelSpec("alireza_xui", "Alireza X-UI", "compatible", "xui", "X-UI-compatible integration; endpoint compatibility must be confirmed against the installed release."),
    "pasarguard": PanelSpec("pasarguard", "PasarGuard", "api_client", "native", "Native API client and sales adapter are implemented; real-panel staging is still pending."),
    "marzban": PanelSpec("marzban", "Marzban", "api_client", "native", "Native API client and sales adapter are implemented; real-panel staging is still pending."),
    "marzneshin": PanelSpec("marzneshin", "Marzneshin", "api_client", "native", "Native API client and sales adapter are implemented; real-panel staging is still pending."),
    "hiddify": PanelSpec("hiddify", "Hiddify Manager", "planned", None, "Separate API and subscription model; driver is not enabled in this release."),
    "remnawave": PanelSpec("remnawave", "Remnawave", "api_client", "native", "Native API client and sales adapter are implemented; real-panel staging is still pending."),
    "s_ui": PanelSpec("s_ui", "S-UI", "planned", None, "sing-box-specific API; driver is not enabled in this release."),
    "rebecca": PanelSpec("rebecca", "Rebecca", "planned", None, "API compatibility must be assessed before enabling."),
    "wgdashboard": PanelSpec("wgdashboard", "WGDashboard", "planned", None, "WireGuard-only driver planned; does not expose the X-UI account model."),
    "mikrotik": PanelSpec("mikrotik", "MikroTik RouterOS", "planned", None, "RouterOS API driver planned; service semantics differ from X-UI panels."),
    "ibsng": PanelSpec("ibsng", "IBSng", "planned", None, "Legacy RADIUS/PPPoE-oriented integration planned; not enabled."),
}

def get_panel_spec(key: str) -> PanelSpec:
    try:
        return PANEL_REGISTRY[str(key or "vpn_ui").strip().lower()]
    except KeyError as exc:
        raise ValueError(f"Unknown panel type: {key}") from exc

def selectable_panels():
    return [spec for spec in PANEL_REGISTRY.values() if spec.driver]
