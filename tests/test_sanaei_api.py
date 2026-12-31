import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from app.panels.xui import SanaeiClient
from app.vpnui import VPNUIError


class TestSanaeiClientsAPI(unittest.TestCase):
    def make_client(self):
        return SanaeiClient(
            "https://sanaei.example/base", "", "", verify_tls=True,
            dry_run=False, api_token="test-token",
        )

    def test_create_uses_clients_add_json_and_verifies_inbound_attachment(self):
        client = self.make_client()
        calls = []

        async def request(method, path, **kwargs):
            calls.append((method, path, kwargs))
            if path == "/panel/api/clients/add":
                return {"success": True, "obj": {"nodePending": False}}
            if path == "/panel/api/clients/get/alice":
                return {
                    "success": True,
                    "obj": {
                        "client": {"email": "alice", "id": "uuid-1"},
                        "inboundIds": [7],
                    },
                }
            raise AssertionError(path)

        with patch.object(client, "request", side_effect=request):
            result = asyncio.run(client.add_client(7, {
                "email": "alice", "id": "uuid-1", "enable": True,
            }))
        self.assertTrue(result["success"])
        self.assertEqual(calls[0][0:2], ("POST", "/panel/api/clients/add"))
        self.assertEqual(calls[0][2]["json"], {
            "client": {"email": "alice", "id": "uuid-1", "enable": True},
            "inboundIds": [7],
        })
        self.assertEqual(calls[1][0:2], ("GET", "/panel/api/clients/get/alice"))
        asyncio.run(client.close())

    def test_create_fails_closed_when_inbound_attachment_is_missing(self):
        client = self.make_client()

        async def request(method, path, **kwargs):
            if path == "/panel/api/clients/add":
                return {"success": True}
            return {"success": True, "obj": {
                "client": {"email": "alice", "id": "uuid-1"},
                "inboundIds": [8],
            }}

        with patch.object(client, "request", side_effect=request):
            with self.assertRaisesRegex(VPNUIError, "اتصال آن به Inbound"):
                asyncio.run(client.add_client(7, {"email": "alice", "id": "uuid-1"}))
        asyncio.run(client.close())

    def test_update_uses_email_addressed_clients_endpoint(self):
        client = self.make_client()
        seen = []

        async def request(method, path, **kwargs):
            seen.append((method, path, kwargs))
            if path == "/panel/api/clients/update/alice":
                return {"success": True}
            return {"success": True, "obj": {
                "client": {"email": "alice", "id": "uuid-1",
                           "totalGB": 1024},
                "inboundIds": [7],
            }}

        payload = {"email": "alice", "id": "uuid-1", "totalGB": 1024}
        with patch.object(client, "request", side_effect=request):
            result = asyncio.run(client.update_client(7, "uuid-1", payload))
        self.assertTrue(result["success"])
        self.assertEqual(seen[0][0:2], ("POST", "/panel/api/clients/update/alice"))
        self.assertEqual(seen[0][2]["json"], payload)
        asyncio.run(client.close())

    def test_delete_resolves_legacy_identity_to_email_and_inbound(self):
        client = self.make_client()
        seen = []

        async def request(method, path, **kwargs):
            seen.append((method, path, kwargs))
            if path == "/panel/api/clients/list":
                return {"success": True, "obj": [
                    {"email": "other", "uuid": "uuid-2", "inboundIds": [7]},
                    {"email": "alice", "uuid": "uuid-1", "inboundIds": [7]},
                ]}
            return {"success": True}

        with patch.object(client, "request", side_effect=request):
            result = asyncio.run(client.delete_client(7, "uuid-1"))
        self.assertTrue(result["success"])
        self.assertEqual(seen[-1][0:2], ("POST", "/panel/api/clients/del/alice"))
        asyncio.run(client.close())

    def test_delete_does_not_match_identity_on_another_inbound(self):
        client = self.make_client()

        async def request(method, path, **kwargs):
            return {"success": True, "obj": [
                {"email": "alice", "uuid": "uuid-1", "inboundIds": [8]},
            ]}

        with patch.object(client, "request", side_effect=request):
            with self.assertRaisesRegex(VPNUIError, "پیدا نشد"):
                asyncio.run(client.delete_client(7, "uuid-1"))
        asyncio.run(client.close())


if __name__ == "__main__":
    unittest.main()
