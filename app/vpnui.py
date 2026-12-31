from __future__ import annotations
import json
import httpx


class VPNUIError(RuntimeError):
    pass


class VPNUIClient:
    def __init__(self, base_url, username="", password="", verify_tls=True, dry_run=True, api_token=None):
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.api_token = str(api_token or "").strip()
        self.dry_run = dry_run
        self._logged_in = False
        headers = {
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json",
        }
        if self.api_token:
            headers["Authorization"] = f"Bearer {self.api_token}"
            # Sanaei API tokens authenticate API requests directly; no browser
            # session or POST /login is required.
            self._logged_in = True
        self.http = httpx.AsyncClient(
            timeout=httpx.Timeout(25), verify=verify_tls,
            follow_redirects=False, headers=headers,
        )

    async def close(self):
        await self.http.aclose()

    async def _json(self, response):
        if response.status_code == 404:
            raise VPNUIError("پاسخ 404 پنل؛ Base Path یا مسیر API را بررسی کنید.")
        if response.status_code in (301, 302, 307, 308):
            raise VPNUIError("پنل درخواست را به صفحه ورود هدایت کرد.")
        response.raise_for_status()
        content_type = response.headers.get("content-type", "")
        if "json" not in content_type:
            raise VPNUIError(f"پاسخ پنل JSON نیست: {content_type}")
        data = response.json()
        if isinstance(data, dict) and data.get("success") is False:
            raise VPNUIError(str(data.get("msg") or "درخواست پنل رد شد."))
        return data

    async def login(self):
        if self.api_token:
            self._logged_in = True
            return {"success": True, "auth": "bearer"}
        data = await self._json(await self.http.post(
            self.base_url + "/login",
            data={"username": self.username, "password": self.password},
        ))
        if isinstance(data, dict) and isinstance(data.get("obj"), dict) and data["obj"].get("twoFactorRequired"):
            raise VPNUIError("2FA پنل در این نسخه پشتیبانی نشده است.")
        self._logged_in = True
        return data

    async def request(self, method, path, **kwargs):
        if not self._logged_in:
            await self.login()
        response = await self.http.request(method, self.base_url + path, **kwargs)
        if response.status_code == 404 and not self.api_token:
            self._logged_in = False
            await self.login()
            response = await self.http.request(method, self.base_url + path, **kwargs)
        return await self._json(response)

    async def reseller_balance(self):
        data = await self.request("GET", "/panel/api/inbounds/resellerBalance")
        obj = data.get("obj") if isinstance(data, dict) else None
        if not isinstance(obj, dict) or obj.get("isReseller") is not True:
            raise VPNUIError("این حساب VPN-UI نماینده فروش فعال نیست؛ حساب Reseller را بررسی کنید.")
        return obj

    async def list_inbounds(self):
        data = await self.request("GET", "/panel/api/inbounds/list")
        obj = data.get("obj") if isinstance(data, dict) else None
        if not isinstance(obj, list):
            raise VPNUIError("ساختار لیست Inbound نامعتبر است.")
        return obj

    async def get_inbound(self, inbound_id):
        data = await self.request("GET", f"/panel/api/inbounds/get/{int(inbound_id)}")
        obj = data.get("obj") if isinstance(data, dict) else None
        if not isinstance(obj, dict):
            raise VPNUIError("ساختار Inbound نامعتبر است.")
        return obj

    async def import_inbound(self, inbound):
        if not isinstance(inbound, dict):
            raise VPNUIError("ساختار Inbound بکاپ نامعتبر است.")
        payload = json.dumps(inbound, ensure_ascii=False, separators=(",", ":"))
        return await self.request("POST", "/panel/api/inbounds/import", data={"data": payload})

    async def delete_inbound(self, inbound_id):
        return await self.request("POST", f"/panel/api/inbounds/del/{int(inbound_id)}")

    async def existing_usernames(self, inbound_ids):
        names = set()
        all_ids = set(int(value) for value in (inbound_ids or []))
        rows = await self.list_inbounds() or []
        for row in rows:
            if not isinstance(row, dict):
                continue
            try:
                all_ids.add(int(row.get("id")))
            except (TypeError, ValueError):
                continue
        for inbound_id in all_ids:
            obj = await self.get_inbound(inbound_id)
            settings = obj.get("settings") if isinstance(obj, dict) else None
            if isinstance(settings, str):
                try:
                    settings = json.loads(settings)
                except (TypeError, ValueError):
                    settings = {}
            if not isinstance(settings, dict):
                settings = {}
            clients = settings.get("clients") or []
            if not isinstance(clients, (list, tuple)):
                clients = []
            for client in clients:
                if not isinstance(client, dict):
                    continue
                for key in ("id", "vpnUsername", "email", "comment"):
                    value = client.get(key)
                    if isinstance(value, str) and value:
                        names.add(value.casefold())
        return names

    async def add_client(self, inbound_id, client):
        if self.dry_run:
            return {"success": True, "dry_run": True, "msg": "No API write sent (DRY_RUN)."}
        settings = json.dumps({"clients": [client]}, separators=(",", ":"))
        return await self.request("POST", "/panel/api/inbounds/addClient",
                                  data={"id": str(int(inbound_id)), "settings": settings})

    async def update_client(self, inbound_id, identity, client):
        if self.dry_run:
            return {"success": True, "dry_run": True}
        from urllib.parse import quote
        settings = json.dumps({"clients": [client]}, separators=(",", ":"))
        return await self.request(
            "POST", f"/panel/api/inbounds/updateClient/{quote(str(identity), safe='')}",
            data={"id": str(int(inbound_id)), "settings": settings},
        )

    async def delete_client(self, inbound_id, identity):
        if self.dry_run:
            return {"success": True, "dry_run": True}
        from urllib.parse import quote
        return await self.request(
            "POST", f"/panel/api/inbounds/{int(inbound_id)}/delClient/{quote(str(identity), safe='')}"
        )

    async def download_openvpn_profile(self, inbound_id, transport):
        transport = str(transport).lower()
        if transport not in ("tcp", "udp"):
            raise VPNUIError("نوع اتصال OpenVPN نامعتبر است.")
        if not self._logged_in:
            await self.login()
        path = f"/panel/api/inbounds/{int(inbound_id)}/ovpn/{transport}"
        response = await self.http.get(self.base_url + path, headers={"Accept": "*/*"})
        if response.status_code == 404 and not self.api_token:
            self._logged_in = False
            await self.login()
            response = await self.http.get(self.base_url + path, headers={"Accept": "*/*"})
        if response.status_code in (301, 302, 307, 308):
            raise VPNUIError("پنل درخواست دریافت پروفایل را به صفحه ورود هدایت کرد.")
        response.raise_for_status()
        content_type = response.headers.get("content-type", "").lower()
        body = response.content
        if not body or b"<client" in body[:200].lower() or b"<!doctype html" in body[:500].lower() or b"<html" in body[:500].lower():
            raise VPNUIError("پنل به‌جای فایل OpenVPN، پاسخ نامعتبر برگرداند.")
        if b"client" not in body[:2048].lower() or b"auth-user-pass" not in body.lower():
            raise VPNUIError("فایل دریافتی از پنل، پروفایل OpenVPN معتبر یا دارای auth-user-pass نیست.")
        if "json" in content_type:
            raise VPNUIError("پنل به‌جای فایل .ovpn پاسخ JSON برگرداند.")
        return body

    async def get_generated_configs(self, inbound_id, kind, email):
        allowed = {"wgc", "awg", "gre", "ssh"}
        if kind not in allowed:
            raise VPNUIError("نوع تنظیمات درخواستی معتبر نیست.")
        data = await self.request(
            "GET", f"/panel/api/inbounds/{int(inbound_id)}/{kind}-configs",
            params={"email": str(email)},
        )
        obj = data.get("obj") if isinstance(data, dict) else None
        if not isinstance(obj, list):
            raise VPNUIError(f"ساختار تنظیمات {kind} از پنل نامعتبر است.")
        return obj

    async def get_client_traffic(self, identity):
        from urllib.parse import quote
        data = await self.request(
            "GET", f"/panel/api/inbounds/getClientTrafficsById/{quote(str(identity), safe='')}"
        )
        obj = data.get("obj") if isinstance(data, dict) else None
        if not isinstance(obj, dict):
            raise VPNUIError("ساختار اطلاعات مصرف حساب نامعتبر است.")
        return obj
