import asyncio
import json
import tempfile
import unittest
from pathlib import Path

import httpx
from cryptography.fernet import Fernet

from app.marzneshin_sales import (
    MarzneshinSalesAdapter, load_marzneshin_plan_map,
)
from app.native_panels import (
    build_native_panel_adapter, resolve_native_plan, save_native_panel_instance,
)
from app.panels.marzneshin import MarzneshinClient, MarzneshinError


PLAN = json.dumps({
    "vless-basic": {
        "protocol": "vless", "service_ids": [2, 5],
        "expire_strategy": "fixed_date",
        "data_limit_reset_strategy": "no_reset",
    }
})


class FakeMarzneshin:
    def __init__(self, user):
        self.users = {user["username"]: dict(user)}
        self.calls = []

    async def get_user(self, username):
        self.calls.append(("get", username))
        return dict(self.users[username])

    async def create_user(self, payload):
        self.calls.append(("create", dict(payload)))
        user = {**payload, "used_traffic": 0,
                "subscription_url": "https://sub.example/mz/user-key",
                "enabled": True}
        self.users[payload["username"]] = user
        return dict(user)

    async def modify_user(self, username, changes):
        self.calls.append(("modify", username, dict(changes)))
        self.users[username].update(changes)
        return dict(self.users[username])

    async def set_user_enabled(self, username, enabled):
        self.users[username]["enabled"] = bool(enabled)
        return dict(self.users[username])

    async def delete_user(self, username):
        self.calls.append(("delete", username))
        self.users.pop(username, None)
        return {}


class TestMarzneshinPlanAndSales(unittest.TestCase):
    def test_plan_map_requires_services_and_cumulative_quota(self):
        plan = load_marzneshin_plan_map(PLAN)
        self.assertEqual(plan["vless-basic"]["service_ids"], [2, 5])
        with self.assertRaises(ValueError):
            load_marzneshin_plan_map(json.dumps({"x": {"protocol": "vless", "service_ids": []}}))
        with self.assertRaisesRegex(ValueError, "no_reset"):
            load_marzneshin_plan_map(PLAN.replace('"no_reset"', '"month"'))

    def test_lifecycle_create_topup_renew_and_actions(self):
        async def run():
            fake = FakeMarzneshin({
                "username": "amin_user", "expire_strategy": "fixed_date",
                "expire_date": "2033-01-31T00:00:00+00:00",
                "data_limit": 10 * 1024**3, "used_traffic": 3 * 1024**3,
                "enabled": True,
            })
            adapter = MarzneshinSalesAdapter(fake, load_marzneshin_plan_map(PLAN))
            made = await adapter.create_from_order({
                "id": 20, "plan_code": "vless-basic", "protocol": "vless",
                "username": "new_user", "volume_gb": 5, "months": 1,
            })
            self.assertEqual(made["provider_user_id"], "new_user")
            self.assertEqual(made["subscription_url"], "https://sub.example/mz/user-key")
            payload = fake.calls[0][1]
            self.assertEqual(payload["service_ids"], [2, 5])
            self.assertEqual(payload["data_limit"], 5 * 1024**3)
            self.assertEqual(payload["expire_strategy"], "fixed_date")
            topup = await adapter.add_quota("amin_user", 2)
            self.assertEqual(topup["data_limit"], 12 * 1024**3)
            self.assertEqual(topup["used_traffic"], 3 * 1024**3)
            self.assertEqual(topup["expire_date"], "2033-01-31T00:00:00+00:00")
            renewed = await adapter.renew("amin_user", 1)
            self.assertEqual(renewed["data_limit"], 12 * 1024**3)
            self.assertEqual(renewed["used_traffic"], 3 * 1024**3)
            self.assertEqual(renewed["expire_date"], "2033-02-28T00:00:00+00:00")
            self.assertFalse((await adapter.set_user_enabled("amin_user", False))["enabled"])
            await adapter.delete_user("amin_user")
            self.assertNotIn("amin_user", fake.users)
        asyncio.run(run())

    def test_unlimited_quota_and_invalid_numbers_fail_closed(self):
        async def run():
            fake = FakeMarzneshin({"username": "amin_user", "data_limit": 0,
                                   "used_traffic": 0, "expire_strategy": "never"})
            adapter = MarzneshinSalesAdapter(fake, load_marzneshin_plan_map(PLAN))
            with self.assertRaisesRegex(ValueError, "unlimited quota"):
                await adapter.add_quota("amin_user", 1)
            with self.assertRaises(ValueError):
                await adapter.add_quota("amin_user", 1.5)
            with self.assertRaisesRegex(ValueError, "fixed-date"):
                await adapter.renew("amin_user", 1)
        asyncio.run(run())


class TestMarzneshinClient(unittest.TestCase):
    def test_documented_auth_and_user_routes(self):
        async def run():
            calls = []
            user = {"username": "amin_user", "expire_strategy": "never",
                    "data_limit": 0, "used_traffic": 0}
            def handler(request):
                calls.append((request.method, request.url.path))
                if request.url.path == "/api/admins/token":
                    return httpx.Response(200, json={"access_token": "mz-token"})
                if request.url.path == "/api/users" and request.method == "POST":
                    data = json.loads(request.content)
                    user.update(data)
                    user["subscription_url"] = "https://sub.example/token"
                    return httpx.Response(200, json=user)
                if request.url.path == "/api/users/amin_user" and request.method == "GET":
                    return httpx.Response(200, json=user)
                if request.url.path == "/api/users/amin_user" and request.method == "PUT":
                    user.update(json.loads(request.content))
                    return httpx.Response(200, json=user)
                if request.url.path == "/api/users/amin_user/disable":
                    user["enabled"] = False
                    return httpx.Response(200, json=user)
                if request.url.path == "/api/users/amin_user" and request.method == "DELETE":
                    return httpx.Response(200, json={})
                return httpx.Response(404, json={"detail": "not found"})
            client = MarzneshinClient("https://mz.example", "admin", "secret",
                                      transport=httpx.MockTransport(handler))
            try:
                await client.create_user({"username": "amin_user"})
                await client.get_user("amin_user")
                await client.modify_user("amin_user", {"data_limit": 10})
                await client.set_user_enabled("amin_user", False)
                await client.delete_user("amin_user")
                self.assertIn(("POST", "/api/admins/token"), calls)
                self.assertIn(("POST", "/api/users"), calls)
                self.assertIn(("GET", "/api/users/amin_user"), calls)
                self.assertIn(("PUT", "/api/users/amin_user"), calls)
                self.assertIn(("POST", "/api/users/amin_user/disable"), calls)
                self.assertIn(("DELETE", "/api/users/amin_user"), calls)
            finally:
                await client.close()
        asyncio.run(run())

    def test_rejects_http_and_bad_usernames(self):
        with self.assertRaises(ValueError):
            MarzneshinClient("http://mz.example", "admin", "secret")
        async def run():
            client = MarzneshinClient("https://mz.example", "admin", "secret",
                transport=httpx.MockTransport(lambda req: httpx.Response(500)))
            try:
                with self.assertRaises(ValueError):
                    await client.get_user("../admin")
            finally:
                await client.close()
        asyncio.run(run())


class TestMarzneshinNativeRegistry(unittest.TestCase):
    def test_registry_routes_exact_instance_to_marzneshin(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "panels.sqlite")
            key = Fernet.generate_key().decode()
            save_native_panel_instance(
                db, key, instance_id="mz-prod-test", name="Marzneshin test",
                panel_type="marzneshin", base_url="https://mz.example",
                username="admin", password="secret",
                plan_map=load_marzneshin_plan_map(PLAN),
            )
            found = resolve_native_plan(db, key, "vless-basic", "vless")
            self.assertEqual(found["panel_type"], "marzneshin")
            instance, client, adapter = build_native_panel_adapter(db, key, "mz-prod-test")
            try:
                self.assertEqual(instance["panel_type"], "marzneshin")
                self.assertIsInstance(client, MarzneshinClient)
                self.assertIsInstance(adapter, MarzneshinSalesAdapter)
            finally:
                asyncio.run(client.close())


if __name__ == "__main__":
    unittest.main()
