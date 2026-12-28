import asyncio
import unittest

import httpx

from app.panels.marzban import MarzbanClient, MarzbanError
from app.marzban_sales import (
    MarzbanSalesAdapter, load_marzban_plan_map,
)


PLAN_JSON = """{
  "vless-basic": {
    "protocol": "vless",
    "proxies": {"vless": {}},
    "inbounds": {"vless": ["VLESS TCP REALITY"]},
    "data_limit_reset_strategy": "no_reset"
  }
}"""


class FakeMarzban:
    def __init__(self, user):
        self.users = {str(user.get("username", "amin_user")): dict(user)}
        self.calls = []

    async def get_user(self, username):
        self.calls.append(("get", str(username)))
        return dict(self.users[str(username)])

    async def create_user(self, payload):
        self.calls.append(("create", payload))
        user = {
            **payload, "used_traffic": 0,
            "subscription_url": "https://sub.example/marzban/token",
        }
        self.users[str(payload["username"])] = user
        return dict(user)

    async def modify_user(self, username, changes):
        self.calls.append(("modify", str(username), dict(changes)))
        self.users[str(username)].update(changes)
        return dict(self.users[str(username)])

    async def set_user_enabled(self, username, enabled):
        return await self.modify_user(username, {"status": "active" if enabled else "disabled"})

    async def delete_user(self, username):
        self.calls.append(("delete", str(username)))
        return {"detail": "User successfully deleted"}


class TestMarzbanPlanMap(unittest.TestCase):
    def test_requires_explicit_proxy_and_inbound_mapping(self):
        plan = load_marzban_plan_map(PLAN_JSON)
        self.assertEqual(plan["vless-basic"]["protocol"], "vless")
        with self.assertRaises(ValueError):
            load_marzban_plan_map('{"bad":{"protocol":"vless","proxies":{},"inbounds":{}}}')

    def test_periodic_quota_reset_is_rejected_for_sales_topups(self):
        with self.assertRaisesRegex(ValueError, "invalid data limit reset strategy"):
            load_marzban_plan_map(PLAN_JSON.replace('"no_reset"', '"month"'))

    def test_protocol_mismatch_fails_before_remote_write(self):
        adapter = MarzbanSalesAdapter(FakeMarzban({}), load_marzban_plan_map(PLAN_JSON))
        with self.assertRaisesRegex(ValueError, "mapped to vless"):
            adapter.plan_for_order({"plan_code": "vless-basic", "protocol": "vmess"})


class TestMarzbanSalesLifecycle(unittest.TestCase):
    def test_create_topup_renew_and_account_actions(self):
        async def run():
            fake = FakeMarzban({
                "username": "amin_user", "expire": 2_000_000_000,
                "data_limit": 10 * 1024**3, "used_traffic": 3 * 1024**3,
                "status": "active",
            })
            adapter = MarzbanSalesAdapter(fake, load_marzban_plan_map(PLAN_JSON))
            made = await adapter.create_from_order({
                "id": 12, "plan_code": "vless-basic", "protocol": "vless",
                "username": "new_user", "volume_gb": 5, "months": 1,
            })
            self.assertEqual(made["provider_user_id"], "new_user")
            self.assertEqual(made["subscription_url"], "https://sub.example/marzban/token")
            self.assertEqual(fake.calls[0][0], "create")
            create_payload = fake.calls[0][1]
            self.assertEqual(create_payload["proxies"], {"vless": {}})
            self.assertEqual(create_payload["inbounds"], {"vless": ["VLESS TCP REALITY"]})
            self.assertEqual(create_payload["data_limit"], 5 * 1024**3)
            self.assertEqual(create_payload["data_limit_reset_strategy"], "no_reset")
            topup = await adapter.add_quota("amin_user", 2)
            self.assertEqual(topup["data_limit"], 12 * 1024**3)
            self.assertEqual(topup["used_traffic"], 3 * 1024**3)
            self.assertEqual(topup["expire"], 2_000_000_000)
            renewed = await adapter.renew("amin_user", 1)
            self.assertGreater(renewed["expire"], 2_000_000_000)
            self.assertEqual(renewed["data_limit"], 12 * 1024**3)
            self.assertEqual(renewed["used_traffic"], 3 * 1024**3)
            disabled = await adapter.set_user_enabled("amin_user", False)
            self.assertEqual(disabled["status"], "disabled")
            await adapter.delete_user("amin_user")
        asyncio.run(run())

    def test_unlimited_quota_topup_fails_closed(self):
        async def run():
            fake = FakeMarzban({
                "username": "amin_user", "expire": 2_000_000_000,
                "data_limit": 0, "used_traffic": 0,
            })
            adapter = MarzbanSalesAdapter(fake, load_marzban_plan_map(PLAN_JSON))
            with self.assertRaisesRegex(ValueError, "unlimited quota"):
                await adapter.add_quota("amin_user", 1)
            self.assertEqual([x[0] for x in fake.calls], ["get"])
        asyncio.run(run())


class TestMarzbanClient(unittest.TestCase):
    def test_oauth_and_documented_user_routes(self):
        async def run():
            calls = []
            user = {"username": "amin_user", "expire": 0, "data_limit": 0,
                    "used_traffic": 0, "status": "active"}
            def handler(request):
                calls.append((request.method, request.url.path))
                if request.url.path == "/api/admin/token":
                    return httpx.Response(200, json={"access_token": "test-token"})
                if request.url.path == "/api/user/amin_user" and request.method == "GET":
                    return httpx.Response(200, json=user)
                if request.url.path == "/api/user/amin_user" and request.method == "PUT":
                    user.update(__import__("json").loads(request.content.decode() or "{}"))
                    return httpx.Response(200, json=user)
                if request.url.path == "/api/user/amin_user" and request.method == "DELETE":
                    return httpx.Response(200, json={"detail": "deleted"})
                return httpx.Response(404, json={"detail": "not found"})
            client = MarzbanClient("https://marzban.example", "admin", "secret",
                                   transport=httpx.MockTransport(handler))
            try:
                self.assertEqual((await client.get_user("amin_user"))["username"], "amin_user")
                await client.modify_user("amin_user", {"status": "disabled"})
                await client.delete_user("amin_user")
                self.assertIn(("POST", "/api/admin/token"), calls)
                self.assertIn(("GET", "/api/user/amin_user"), calls)
                self.assertIn(("PUT", "/api/user/amin_user"), calls)
                self.assertIn(("DELETE", "/api/user/amin_user"), calls)
            finally:
                await client.close()
        asyncio.run(run())

    def test_rejects_non_https_and_invalid_username(self):
        with self.assertRaises(ValueError):
            MarzbanClient("http://marzban.example", "admin", "secret")
        async def run():
            client = MarzbanClient("https://marzban.example", "admin", "secret",
                                   transport=httpx.MockTransport(lambda req: httpx.Response(500)))
            try:
                with self.assertRaises(ValueError):
                    await client.get_user("../admin")
            finally:
                await client.close()
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
