import asyncio
import json
import tempfile
import unittest
from pathlib import Path

import httpx
from cryptography.fernet import Fernet

from app.native_panels import (
    build_native_panel_adapter, resolve_native_plan, save_native_panel_instance,
)
from app.panels.remnawave import RemnawaveClient, RemnawaveError
from app.remnawave_sales import (
    RemnawaveSalesAdapter, load_remnawave_plan_map,
)


SQUAD = "00000000-0000-4000-8000-000000000001"
PLAN = json.dumps({
    "vless-basic": {
        "protocol": "vless", "active_internal_squads": [SQUAD],
        "traffic_limit_strategy": "NO_RESET",
    }
})


class FakeRemnawave:
    def __init__(self):
        self.users = {}
        self.next_id = 100
        self.calls = []

    async def create_user(self, payload):
        self.calls.append(("create", dict(payload)))
        self.next_id += 1
        user = {
            "id": self.next_id, "username": payload["username"],
            "status": payload["status"], "expireAt": payload["expireAt"],
            "trafficLimitBytes": payload["trafficLimitBytes"],
            "trafficLimitStrategy": payload["trafficLimitStrategy"],
            "subscriptionUrl": f"https://sub.example/{self.next_id}",
            "userTraffic": {"usedTrafficBytes": 0, "onlineAt": None},
        }
        self.users[user["id"]] = user
        return dict(user)

    async def get_user(self, user_id):
        return dict(self.users[int(user_id)])

    async def update_user(self, username, changes):
        user = next(x for x in self.users.values() if x["username"] == username)
        user.update(changes)
        return dict(user)

    async def set_user_enabled(self, user_id, enabled):
        user = self.users[int(user_id)]
        user["status"] = "ACTIVE" if enabled else "DISABLED"
        return dict(user)

    async def delete_user(self, user_id):
        self.users.pop(int(user_id), None)


class TestRemnawavePlanAndSales(unittest.TestCase):
    def test_plan_map_requires_supported_protocol_and_squad(self):
        plan = load_remnawave_plan_map(PLAN)
        self.assertEqual(plan["vless-basic"]["active_internal_squads"], [SQUAD])
        for bad in (
            {"x": {"protocol": "vless"}},
            {"x": {"protocol": "vmess", "active_internal_squads": [SQUAD]}},
            {"x": {"protocol": "vless", "active_internal_squads": ["not-a-uuid"]}},
            {"x": {"protocol": "vless", "active_internal_squads": [SQUAD],
                   "traffic_limit_strategy": "MONTH"}},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                load_remnawave_plan_map(json.dumps(bad))

    def test_create_topup_renew_enable_disable_delete(self):
        async def run():
            fake = FakeRemnawave()
            adapter = RemnawaveSalesAdapter(fake, load_remnawave_plan_map(PLAN))
            made = await adapter.create_from_order({
                "id": 9, "plan_code": "vless-basic", "protocol": "vless",
                "username": "amin_user", "volume_gb": 5, "months": 1,
            })
            uid = made["provider_user_id"]
            self.assertEqual(made["subscription_url"], f"https://sub.example/{uid}")
            payload = fake.calls[0][1]
            self.assertEqual(payload["activeInternalSquads"], [SQUAD])
            self.assertEqual(payload["trafficLimitBytes"], 5 * 1024**3)
            self.assertEqual(payload["trafficLimitStrategy"], "NO_RESET")
            self.assertEqual(payload["status"], "ACTIVE")

            fake.users[int(uid)]["userTraffic"]["usedTrafficBytes"] = 5 * 1024**3
            fake.users[int(uid)]["status"] = "LIMITED"
            topup = await adapter.add_quota(uid, 3)
            self.assertEqual(topup["trafficLimitBytes"], 8 * 1024**3)
            self.assertEqual(topup["userTraffic"]["usedTrafficBytes"], 5 * 1024**3)
            self.assertEqual(topup["status"], "ACTIVE")

            renewed = await adapter.renew(uid, 1)
            self.assertEqual(renewed["trafficLimitBytes"], 8 * 1024**3)
            self.assertEqual(renewed["userTraffic"]["usedTrafficBytes"], 5 * 1024**3)
            self.assertGreater(renewed["expireAt"], made["user"]["expireAt"])

            self.assertEqual((await adapter.set_user_enabled(uid, False))["status"], "DISABLED")
            self.assertEqual((await adapter.set_user_enabled(uid, True))["status"], "ACTIVE")
            await adapter.delete_user(uid)
            self.assertNotIn(int(uid), fake.users)
        asyncio.run(run())

    def test_expired_user_renewal_activates_and_keeps_quota(self):
        async def run():
            fake = FakeRemnawave()
            adapter = RemnawaveSalesAdapter(fake, load_remnawave_plan_map(PLAN))
            made = await adapter.create_from_order({
                "id": 10, "plan_code": "vless-basic", "protocol": "vless",
                "username": "expired_user", "volume_gb": 7, "months": 1,
            })
            uid = int(made["provider_user_id"])
            fake.users[uid]["status"] = "EXPIRED"
            fake.users[uid]["expireAt"] = "2020-01-01T00:00:00.000Z"
            fake.users[uid]["userTraffic"]["usedTrafficBytes"] = 12345
            updated = await adapter.renew(uid, 2)
            self.assertEqual(updated["status"], "ACTIVE")
            self.assertEqual(updated["trafficLimitBytes"], 7 * 1024**3)
            self.assertEqual(updated["userTraffic"]["usedTrafficBytes"], 12345)
        asyncio.run(run())

    def test_unlimited_quota_and_invalid_numbers_fail_closed(self):
        async def run():
            fake = FakeRemnawave()
            adapter = RemnawaveSalesAdapter(fake, load_remnawave_plan_map(PLAN))
            made = await adapter.create_from_order({
                "id": 11, "plan_code": "vless-basic", "protocol": "vless",
                "username": "unlimited_user", "volume_gb": 0, "months": 1,
            })
            with self.assertRaisesRegex(ValueError, "unlimited quota"):
                await adapter.add_quota(made["provider_user_id"], 1)
            with self.assertRaises(ValueError):
                await adapter.add_quota(made["provider_user_id"], 1.5)
            with self.assertRaises(ValueError):
                await adapter.create_from_order({
                    "id": 12, "plan_code": "vless-basic", "protocol": "vless",
                    "username": "bad_user", "volume_gb": 1, "months": 0,
                })
        asyncio.run(run())

    def test_protocol_mismatch_rejected_before_provider_write(self):
        async def run():
            fake = FakeRemnawave()
            adapter = RemnawaveSalesAdapter(fake, load_remnawave_plan_map(PLAN))
            with self.assertRaisesRegex(ValueError, "not vmess"):
                await adapter.create_from_order({
                    "id": 13, "plan_code": "vless-basic", "protocol": "vmess",
                    "username": "wrong_proto", "volume_gb": 1, "months": 1,
                })
            self.assertEqual(fake.calls, [])
        asyncio.run(run())


class TestRemnawaveClient(unittest.TestCase):
    def test_jwt_login_and_v3_user_routes(self):
        async def run():
            calls = []
            user = {
                "id": 7, "username": "amin_user", "status": "ACTIVE",
                "expireAt": "2035-01-01T00:00:00.000Z",
                "trafficLimitBytes": 100, "subscriptionUrl": "https://sub.example/x",
                "userTraffic": {"usedTrafficBytes": 0},
            }
            def handler(request):
                calls.append((request.method, request.url.path, request.headers.get("authorization")))
                if request.url.path == "/api/auth/login":
                    return httpx.Response(200, json={"response": {"accessToken": "jwt-token"}})
                if request.url.path == "/api/users" and request.method == "POST":
                    return httpx.Response(201, json={"response": user})
                if request.url.path == "/api/users/by-username/amin_user":
                    return httpx.Response(200, json={"response": user})
                if request.url.path == "/api/users/7" and request.method == "GET":
                    return httpx.Response(200, json={"response": user})
                if request.url.path == "/api/users" and request.method == "PATCH":
                    user.update(json.loads(request.content))
                    return httpx.Response(200, json={"response": user})
                if request.url.path == "/api/users/7/actions/disable":
                    user["status"] = "DISABLED"
                    return httpx.Response(200, json={"response": user})
                if request.url.path == "/api/users/7" and request.method == "DELETE":
                    return httpx.Response(204)
                return httpx.Response(404, json={"message": "not found"})
            client = RemnawaveClient("https://rw.example", "admin", "secret",
                                     transport=httpx.MockTransport(handler))
            try:
                await client.create_user({"username": "amin_user"})
                await client.get_user_by_username("amin_user")
                await client.get_user("7")
                await client.update_user("amin_user", {"trafficLimitBytes": 200})
                await client.set_user_enabled(7, False)
                await client.delete_user(7)
                self.assertIn(("POST", "/api/auth/login", None), calls)
                self.assertTrue(any(x[0] == "POST" and x[1] == "/api/users" and x[2] == "Bearer jwt-token" for x in calls))
                self.assertTrue(any(x[0] == "PATCH" and x[1] == "/api/users" for x in calls))
                self.assertTrue(any(x[1] == "/api/users/7/actions/disable" for x in calls))
                self.assertTrue(any(x[0] == "DELETE" and x[1] == "/api/users/7" for x in calls))
            finally:
                await client.close()
        asyncio.run(run())

    def test_api_token_is_used_as_bearer_without_admin_jwt_login(self):
        async def run():
            calls = []
            user = {"id": 7, "username": "amin_user"}
            def handler(request):
                calls.append((request.method, request.url.path,
                              request.headers.get("authorization"),
                              request.headers.get("x-api-key")))
                if request.url.path == "/api/users/7":
                    return httpx.Response(200, json={"response": user})
                return httpx.Response(404, json={"message": "not found"})
            client = RemnawaveClient(
                "https://rw.example", api_token="rw_api_secret",
                caddy_auth_key="caddy-secret",
                transport=httpx.MockTransport(handler),
            )
            try:
                await client.get_user(7)
                self.assertEqual(calls, [("GET", "/api/users/7",
                    "Bearer rw_api_secret", "caddy-secret")])
            finally:
                await client.close()
        asyncio.run(run())

    def test_api_token_401_does_not_fallback_to_admin_password(self):
        async def run():
            calls = []
            def handler(request):
                calls.append(request.url.path)
                return httpx.Response(401, json={"message": "invalid token"})
            client = RemnawaveClient(
                "https://rw.example", api_token="invalid-token",
                transport=httpx.MockTransport(handler),
            )
            try:
                with self.assertRaisesRegex(RemnawaveError, "HTTP 401"):
                    await client.get_user(7)
                self.assertEqual(calls, ["/api/users/7"])
            finally:
                await client.close()
        asyncio.run(run())

    def test_caddy_auth_key_is_sent_alongside_jwt(self):
        async def run():
            calls = []
            user = {"id": 7, "username": "amin_user"}
            def handler(request):
                calls.append((request.url.path, request.headers.get("x-api-key"), request.headers.get("authorization")))
                if request.url.path == "/api/auth/login":
                    return httpx.Response(200, json={"response": {"accessToken": "jwt-token"}})
                if request.url.path == "/api/users/7":
                    return httpx.Response(200, json={"response": user})
                return httpx.Response(404, json={"message": "not found"})
            client = RemnawaveClient(
                "https://rw.example", "admin", "secret",
                caddy_auth_key="caddy-gate-secret",
                transport=httpx.MockTransport(handler),
            )
            try:
                await client.get_user(7)
                self.assertEqual(calls[0], ("/api/auth/login", "caddy-gate-secret", None))
                self.assertEqual(calls[1], ("/api/users/7", "caddy-gate-secret", "Bearer jwt-token"))
            finally:
                await client.close()
        asyncio.run(run())

    def test_rejects_http_invalid_usernames_and_ids(self):
        with self.assertRaises(ValueError):
            RemnawaveClient("http://rw.example", "admin", "secret")
        async def run():
            client = RemnawaveClient("https://rw.example", "admin", "secret",
                transport=httpx.MockTransport(lambda req: httpx.Response(500)))
            try:
                with self.assertRaises(ValueError):
                    await client.get_user("not-an-id")
                with self.assertRaises(ValueError):
                    await client.get_user_by_username("../admin")
            finally:
                await client.close()
        asyncio.run(run())


class TestRemnawaveNativeRegistry(unittest.TestCase):
    def test_registry_routes_exact_instance_to_remnawave(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "panels.sqlite")
            key = Fernet.generate_key().decode()
            save_native_panel_instance(
                db, key, instance_id="remna-prod", name="Remnawave production",
                panel_type="remnawave", base_url="https://rw.example",
                username="admin", password="secret",
                plan_map=load_remnawave_plan_map(PLAN),
            )
            found = resolve_native_plan(db, key, "vless-basic", "vless")
            self.assertEqual(found["panel_type"], "remnawave")
            instance, client, adapter = build_native_panel_adapter(db, key, "remna-prod")
            try:
                self.assertEqual(instance["panel_type"], "remnawave")
                self.assertIsInstance(client, RemnawaveClient)
                self.assertIsInstance(adapter, RemnawaveSalesAdapter)
            finally:
                asyncio.run(client.close())
 
    def test_native_registry_encrypts_and_routes_remnawave_api_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "panels.sqlite")
            key = Fernet.generate_key().decode()
            save_native_panel_instance(
                db, key, instance_id="remna-token", name="Remnawave token",
                panel_type="remnawave", base_url="https://rw.example",
                auth_mode="api_key", api_key="rw_secret_token", caddy_auth_key="caddy-secret",
                plan_map=load_remnawave_plan_map(PLAN),
            )
            from app.native_panels import get_native_panel_instance, list_native_panel_instances
            listed = list_native_panel_instances(db)
            self.assertEqual(listed[0]["auth_mode"], "api_key")
            self.assertNotIn("rw_secret_token", str(listed))
            instance = get_native_panel_instance(db, key, "remna-token", include_secret=True)
            self.assertEqual(instance["api_key"], "rw_secret_token")
            self.assertEqual(instance["password"], "")
            _instance, client, adapter = build_native_panel_adapter(db, key, "remna-token")
            try:
                self.assertEqual(client.api_token, "rw_secret_token")
                self.assertEqual(client.caddy_auth_key, "caddy-secret")
                self.assertIsInstance(adapter, RemnawaveSalesAdapter)
            finally:
                asyncio.run(client.close())


if __name__ == "__main__":
    unittest.main()
