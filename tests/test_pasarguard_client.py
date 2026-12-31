import unittest
from datetime import datetime

import httpx

from app.panels.pasarguard import PasarGuardClient, PasarGuardError


class TestPasarGuardClient(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []

        def handler(request):
            self.calls.append(request)
            path = request.url.path
            if path == "/api/admin/token":
                return httpx.Response(200, json={"access_token": "test-token", "token_type": "bearer"})
            if path == "/api/groups":
                return httpx.Response(200, json={"groups": [{"id": 7, "name": "default"}]})
            if path == "/api/users":
                return httpx.Response(200, json={"users": [], "total": 0})
            if path == "/api/user":
                return httpx.Response(201, json={"id": 42, "username": "customer"})
            if path == "/api/user/by-username/customer" and request.method == "GET":
                return httpx.Response(200, json={"id": 42, "username": "customer", "subscription_url": "https://sub.example/token"})
            if path == "/api/user/by-id/42" and request.method == "GET":
                return httpx.Response(200, json={"id": 42, "username": "customer", "subscription_url": "https://sub.example/token", "data_limit": 1000, "used_traffic": 300, "expire": "2027-01-27T00:00:00+00:00"})
            if path == "/api/user/by-id/42" and request.method == "PUT":
                import json
                changes = json.loads(request.read() or b"{}")
                return httpx.Response(200, json={
                    "id": 42, "username": "customer", "status": changes.get("status", "active"),
                    "data_limit": changes.get("data_limit", 1000), "used_traffic": 300,
                    "expire": changes.get("expire", "2027-01-27T00:00:00+00:00")
                })
            if path == "/api/user/by-id/42/disabled" and request.method == "PUT":
                import json
                disabled = json.loads(request.read() or b"{}").get("disabled")
                return httpx.Response(200, json={"id": 42, "username": "customer", "status": "disabled" if disabled else "active"})
            if path == "/api/user/by-id/42" and request.method == "DELETE":
                return httpx.Response(204)
            return httpx.Response(404, json={"detail": "not found"})

        self.client = PasarGuardClient(
            "https://pasar.example",
            "admin",
            "secret",
            transport=httpx.MockTransport(handler),
        )

    async def asyncTearDown(self):
        await self.client.close()

    async def test_verify_compatibility_is_read_only(self):
        result = await self.client.verify_compatibility()
        self.assertEqual(result, {"ok": True, "panel": "PasarGuard", "groups": 1, "users_total": 0})
        self.assertEqual([call.method for call in self.calls], ["POST", "GET", "GET"])
        self.assertTrue(all(call.method != "POST" or call.url.path == "/api/admin/token" for call in self.calls))

    async def test_native_api_key_auth_uses_x_api_key_without_password_login(self):
        calls = []
        def handler(request):
            calls.append(request)
            if request.url.path == "/api/groups":
                return httpx.Response(200, json={"groups": [{"id": 7, "name": "default"}]})
            if request.url.path == "/api/users":
                return httpx.Response(200, json={"users": [], "total": 0})
            return httpx.Response(404, json={"detail": "not found"})
        client = PasarGuardClient(
            "https://pasar.example", api_key="pg_key_test",
            transport=httpx.MockTransport(handler),
        )
        try:
            result = await client.verify_compatibility()
            self.assertTrue(result["ok"])
            self.assertEqual([(r.method, r.url.path) for r in calls], [
                ("GET", "/api/groups"), ("GET", "/api/users")
            ])
            self.assertTrue(all(r.headers.get("X-Api-Key") == "pg_key_test" for r in calls))
            self.assertTrue(all("Authorization" not in r.headers for r in calls))
        finally:
            await client.close()

    async def test_native_user_lifecycle_uses_id_based_mutations(self):
        created = await self.client.create_user(
            username="customer",
            group_ids=[7],
            data_limit=1024**3,
            expire="2027-01-27T00:00:00+00:00",
        )
        self.assertEqual(created["id"], 42)
        updated = await self.client.modify_user(42, {"status": "disabled"})
        self.assertEqual(updated["status"], "disabled")
        await self.client.delete_user(42)
        self.assertEqual(
            [(call.method, call.url.path) for call in self.calls if call.url.path.startswith("/api/user")],
            [
                ("POST", "/api/user"),
                ("PUT", "/api/user/by-id/42"),
                ("DELETE", "/api/user/by-id/42"),
            ],
        )

    async def test_get_user_by_username_uses_explicit_documented_route(self):
        user = await self.client.get_user_by_username("customer")
        self.assertEqual(user["id"], 42)
        self.assertEqual(self.calls[-1].url.path, "/api/user/by-username/customer")

    async def test_subscription_url_is_read_from_panel_response(self):
        url = await self.client.get_subscription_url(42)
        self.assertEqual(url, "https://sub.example/token")

    async def test_unlimited_quota_is_valid(self):
        created = await self.client.create_user(
            username="customer", group_ids=[7], data_limit=0, expire=0
        )
        self.assertEqual(created["id"], 42)

    async def test_quota_topup_preserves_expiry_and_used_traffic(self):
        updated = await self.client.add_user_quota(42, 500)
        self.assertEqual(updated["data_limit"], 1500)
        self.assertEqual(updated["used_traffic"], 300)
        self.assertEqual(updated["expire"], "2027-01-27T00:00:00+00:00")

    async def test_renewal_preserves_quota_and_used_traffic(self):
        updated = await self.client.extend_user_expiry(42, 86400)
        old_expire = datetime.fromisoformat("2027-01-27T00:00:00+00:00")
        new_expire = datetime.fromisoformat(updated["expire"])
        self.assertGreater(new_expire, old_expire)
        self.assertEqual(updated["data_limit"], 1000)
        self.assertEqual(updated["used_traffic"], 300)

    async def test_enable_disable_uses_documented_disabled_endpoint(self):
        disabled = await self.client.set_user_enabled(42, False)
        self.assertEqual(disabled["status"], "disabled")
        enabled = await self.client.set_user_enabled(42, True)
        self.assertEqual(enabled["status"], "active")

    async def test_invalid_group_selection_is_rejected_before_api_write(self):
        with self.assertRaises(ValueError):
            await self.client.create_user(
                username="customer", group_ids=[], data_limit=1024, expire="2027-01-27T00:00:00+00:00"
            )
        self.assertEqual(self.calls, [])

    async def test_api_errors_are_not_reported_as_success(self):
        def handler(request):
            if request.url.path == "/api/admin/token":
                return httpx.Response(200, json={"access_token": "test-token"})
            return httpx.Response(403, json={"detail": "permission denied"})
        await self.client.close()
        self.client = PasarGuardClient(
            "https://pasar.example", "admin", "secret", transport=httpx.MockTransport(handler)
        )
        with self.assertRaisesRegex(PasarGuardError, "403"):
            await self.client.list_groups()


if __name__ == "__main__":
    unittest.main()
