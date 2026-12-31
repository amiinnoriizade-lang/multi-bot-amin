import asyncio
import unittest
import httpx

from app.vpnui import VPNUIClient


class TestSanaeiBearerAPI(unittest.IsolatedAsyncioTestCase):
    async def test_token_auth_reads_inbounds_without_session_login(self):
        seen = []

        def handler(request):
            seen.append(request)
            if request.url.path.endswith("/panel/api/inbounds/list"):
                return httpx.Response(
                    200,
                    json={"success": True, "msg": "", "obj": [{"id": 1, "port": 14022, "protocol": "vless"}]},
                )
            return httpx.Response(404)

        client = VPNUIClient(
            "https://sanaei.example/MY_BASE", "", "",
            verify_tls=False, dry_run=False, api_token="test-token",
        )
        await client.http.aclose()
        client.http = httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            headers={
                "X-Requested-With": "XMLHttpRequest",
                "Accept": "application/json",
                "Authorization": "Bearer test-token",
            },
            follow_redirects=False,
        )
        try:
            rows = await client.list_inbounds()
            self.assertEqual(rows[0]["id"], 1)
            self.assertEqual(len(seen), 1)
            self.assertEqual(seen[0].headers["authorization"], "Bearer test-token")
            self.assertTrue(seen[0].url.path.endswith("/panel/api/inbounds/list"))
            self.assertFalse(any(request.url.path.endswith("/login") for request in seen))
        finally:
            await client.close()

    async def test_3x_ui_client_uses_the_same_documented_bearer_header(self):
        from app.panels.xui import ThreeXUIClient
        client = ThreeXUIClient(
            "https://3x-ui.example/base", "", "",
            verify_tls=False, dry_run=False, api_token="3x-token",
        )
        try:
            self.assertEqual(client.http.headers["Authorization"], "Bearer 3x-token")
            self.assertTrue(client._logged_in)
            result = await client.login()
            self.assertEqual(result["auth"], "bearer")
        finally:
            await client.close()

    async def test_token_is_attached_to_mutation_requests_too(self):
        seen = []

        def handler(request):
            seen.append(request)
            return httpx.Response(200, json={"success": True, "msg": "", "obj": None})

        client = VPNUIClient(
            "https://sanaei.example/base", "", "",
            verify_tls=False, dry_run=False, api_token="write-token",
        )
        await client.http.aclose()
        client.http = httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            headers={"Authorization": "Bearer write-token", "Accept": "application/json"},
        )
        try:
            result = await client.add_client(1, {"id": "uuid"})
            self.assertTrue(result["success"])
            self.assertEqual(len(seen), 1)
            self.assertEqual(seen[0].headers["authorization"], "Bearer write-token")
            self.assertTrue(seen[0].url.path.endswith("/panel/api/inbounds/addClient"))
        finally:
            await client.close()


if __name__ == "__main__":
    unittest.main()
