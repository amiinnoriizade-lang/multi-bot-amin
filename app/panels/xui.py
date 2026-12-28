"""X-UI-compatible API driver shared by 3X-UI and compatible forks.

The account/service layer deliberately reuses the already-tested VPN-UI/X-UI
HTTP contract. Compatibility is verified at connection time; no fork is
assumed compatible merely because of its display name.
"""
from ..vpnui import VPNUIClient, VPNUIError

class XUICompatibleClient(VPNUIClient):
    panel_label = "X-UI compatible"

    async def verify_compatibility(self):
        await self.login()
        rows = await self.list_inbounds()
        if not isinstance(rows, list):
            raise VPNUIError(f"{self.panel_label}: پاسخ API برای Inboundها معتبر نیست.")
        return {"ok": True, "inbounds": len(rows), "panel": self.panel_label}

class SanaeiClient(XUICompatibleClient):
    panel_label = "Sanaei"

class ThreeXUIClient(XUICompatibleClient):
    panel_label = "3X-UI"

class AlirezaXUIClient(XUICompatibleClient):
    panel_label = "Alireza X-UI"
