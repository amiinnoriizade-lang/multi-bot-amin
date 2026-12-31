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
    """MHSanaei 3x-ui driver using the independent Clients API (v3.13+)."""

    panel_label = "Sanaei"

    async def _get_client_record(self, email):
        from urllib.parse import quote
        data = await self.request(
            "GET", f"/panel/api/clients/get/{quote(str(email), safe='')}"
        )
        obj = data.get("obj") if isinstance(data, dict) else None
        if not isinstance(obj, dict):
            raise VPNUIError("کلاینت در API مستقل Sanaei پیدا نشد.")
        client = obj.get("client") if isinstance(obj.get("client"), dict) else obj
        inbound_ids = obj.get("inboundIds")
        if not isinstance(client, dict) or not isinstance(inbound_ids, list):
            raise VPNUIError("ساختار پاسخ کلاینت Sanaei نامعتبر است.")
        return client, inbound_ids

    async def add_client(self, inbound_id, client):
        if self.dry_run:
            return {"success": True, "dry_run": True, "msg": "No API write sent (DRY_RUN)."}
        email = str(client.get("email") or "").strip()
        if not email:
            raise VPNUIError("ساخت اکانت Sanaei به email معتبر نیاز دارد.")
        # v3.13.5 uses the independent Clients API; the old inbounds/addClient
        # form endpoint is not the supported creation contract.
        result = await self.request(
            "POST", "/panel/api/clients/add",
            json={"client": client, "inboundIds": [int(inbound_id)]},
        )
        # Confirm the durable record and its inbound attachment before reporting
        # success to the order workflow.
        saved, inbound_ids = await self._get_client_record(email)
        if int(inbound_id) not in {int(x) for x in inbound_ids}:
            raise VPNUIError("Sanaei رکورد کلاینت را برگرداند اما اتصال آن به Inbound تأیید نشد.")
        expected = str(client.get("id") or client.get("password") or client.get("auth") or "")
        actual_values = {
            str(saved.get(key) or "")
            for key in ("id", "uuid", "password", "auth", "email")
        }
        if expected and expected not in actual_values:
            raise VPNUIError("هویت کلاینت ذخیره‌شده در Sanaei با درخواست ساخت مطابقت ندارد.")
        return result

    async def update_client(self, inbound_id, identity, client):
        if self.dry_run:
            return {"success": True, "dry_run": True}
        from urllib.parse import quote
        email = str(client.get("email") or "").strip()
        if not email:
            raise VPNUIError("برای ویرایش کلاینت Sanaei، email لازم است.")
        result = await self.request(
            "POST", f"/panel/api/clients/update/{quote(email, safe='')}",
            json=client,
        )
        saved, inbound_ids = await self._get_client_record(email)
        if int(inbound_id) not in {int(x) for x in inbound_ids}:
            raise VPNUIError("پس از ویرایش، اتصال کلاینت Sanaei به Inbound تأیید نشد.")
        return result

    async def delete_client(self, inbound_id, identity):
        if self.dry_run:
            return {"success": True, "dry_run": True}
        from urllib.parse import quote
        data = await self.request("GET", "/panel/api/clients/list")
        rows = data.get("obj") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise VPNUIError("فهرست کلاینت‌های Sanaei برای حذف قابل خواندن نیست.")
        target = None
        needle = str(identity)
        for row in rows:
            if not isinstance(row, dict):
                continue
            attached = row.get("inboundIds") or []
            if int(inbound_id) not in {int(x) for x in attached}:
                continue
            values = {
                str(row.get(key) or "")
                for key in ("id", "uuid", "email", "password", "auth")
            }
            nested = row.get("client")
            nested = nested if isinstance(nested, dict) else {}
            if nested:
                values.update(str(nested.get(key) or "") for key in ("id", "uuid", "email", "password", "auth"))
            if needle in values:
                target = str(row.get("email") or nested.get("email") or "")
                break
        if not target:
            raise VPNUIError("کلاینت متناظر با هویت ذخیره‌شده در Sanaei پیدا نشد؛ حذف متوقف شد.")
        return await self.request(
            "POST", f"/panel/api/clients/del/{quote(target, safe='')}"
        )

class ThreeXUIClient(XUICompatibleClient):
    panel_label = "3X-UI"

class AlirezaXUIClient(XUICompatibleClient):
    panel_label = "Alireza X-UI"
