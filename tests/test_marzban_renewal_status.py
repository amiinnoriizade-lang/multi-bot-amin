import unittest
from unittest.mock import AsyncMock

from app.marzban_sales import MarzbanSalesAdapter


class TestMarzbanRenewalStatus(unittest.IsolatedAsyncioTestCase):
    async def _renew(self, status):
        current = {
            "username": "vpn_user",
            "status": status,
            "expire": 1_900_000_000,
            "data_limit": 20 * 1024**3,
            "used_traffic": 3 * 1024**3,
        }
        client = type("FakeMarzbanClient", (), {})()
        client.get_user = AsyncMock(return_value=current)

        async def modify(username, changes):
            self.assertEqual(username, "vpn_user")
            self.changes = dict(changes)
            return {**current, **changes}

        client.modify_user = AsyncMock(side_effect=modify)
        adapter = MarzbanSalesAdapter(client, {})
        await adapter.renew("vpn_user", 1)
        return client, self.changes

    async def test_renewal_does_not_reactivate_manually_disabled_user(self):
        client, changes = await self._renew("disabled")
        self.assertIn("expire", changes)
        self.assertNotIn("status", changes)
        client.modify_user.assert_awaited_once()

    async def test_renewal_reactivates_expired_user(self):
        _, changes = await self._renew("expired")
        self.assertEqual(changes["status"], "active")

    async def test_active_user_status_is_not_changed(self):
        _, changes = await self._renew("active")
        self.assertNotIn("status", changes)


if __name__ == "__main__":
    unittest.main()
