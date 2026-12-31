import unittest

from app.panels.xui import SanaeiClient
from app.service import gb_bytes, renew_panel_account, topup_panel_account


class FakeSanaeiClient(SanaeiClient):
    def __init__(self):
        self.dry_run = False
        self.client = {
            "email": "buyer@example.invalid",
            "id": "client-uuid",
            "totalGB": gb_bytes(10),
            "expiryTime": 1900000000000,
            "enable": True,
        }
        self.inbound_ids = [3]
        self.traffic = {"up": gb_bytes(1), "down": gb_bytes(2), "total": gb_bytes(3)}
        self.calls = []

    async def request(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        if method == "GET" and path == "/panel/api/clients/list":
            return {"success": True, "obj": [{
                **self.client, "inboundIds": list(self.inbound_ids)
            }]}
        if method == "GET" and path == "/panel/api/clients/get/buyer%40example.invalid":
            return {"success": True, "obj": {
                "client": dict(self.client), "inboundIds": list(self.inbound_ids)
            }}
        if method == "GET" and path == "/panel/api/clients/traffic/buyer%40example.invalid":
            return {"success": True, "obj": dict(self.traffic)}
        if method == "POST" and path == "/panel/api/clients/update/buyer%40example.invalid":
            self.client.update(kwargs.get("json") or {})
            return {"success": True}
        if method == "POST" and path == "/panel/api/clients/resetTraffic/buyer%40example.invalid":
            self.traffic.update({"up": 0, "down": 0, "total": 0})
            return {"success": True}
        raise AssertionError(f"Unexpected Sanaei API call: {method} {path}")


class TestSanaeiClientLifecycle(unittest.IsolatedAsyncioTestCase):
    async def test_resolves_legacy_identity_to_email_and_reads_traffic(self):
        panel = FakeSanaeiClient()
        client, inbounds = await panel.get_client_record_by_identity(3, "client-uuid")
        traffic = await panel.get_client_traffic("client-uuid")
        self.assertEqual(client["email"], "buyer@example.invalid")
        self.assertEqual(inbounds, [3])
        self.assertEqual((traffic["up"], traffic["down"]), (gb_bytes(1), gb_bytes(2)))

    async def test_rejects_identity_not_attached_to_requested_inbound(self):
        panel = FakeSanaeiClient()
        with self.assertRaisesRegex(Exception, "به Inbound"):
            await panel.get_client_record_by_identity(9, "client-uuid")

    async def test_topup_increases_quota_and_preserves_expiry_and_usage(self):
        panel = FakeSanaeiClient()
        account = {
            "inbound_id": 3, "protocol": "vless", "panel_identity": "client-uuid",
            "volume_gb": 10, "expiry_ms": 1900000000000,
        }
        result = await topup_panel_account(panel, account, 5)
        self.assertEqual(result, 15)
        self.assertEqual(panel.client["totalGB"], gb_bytes(15))
        self.assertEqual(panel.client["expiryTime"], 1900000000000)
        self.assertEqual((panel.traffic["up"], panel.traffic["down"]),
                         (gb_bytes(1), gb_bytes(2)))
        self.assertFalse(any("resetTraffic" in path for _, path, _ in panel.calls))

    async def test_renewal_updates_expiry_quota_and_resets_traffic(self):
        panel = FakeSanaeiClient()
        account = {
            "inbound_id": 3, "protocol": "vless", "panel_identity": "client-uuid",
            "volume_gb": 10, "expiry_ms": 1900000000000,
        }
        expiry = await renew_panel_account(panel, account, 2, 20)
        self.assertGreater(expiry, 1900000000000)
        self.assertEqual(panel.client["expiryTime"], expiry)
        self.assertEqual(panel.client["totalGB"], gb_bytes(20))
        self.assertEqual((panel.traffic["up"], panel.traffic["down"]), (0, 0))
        self.assertTrue(any("resetTraffic" in path for _, path, _ in panel.calls))


if __name__ == "__main__":
    unittest.main()
