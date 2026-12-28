import unittest
from datetime import datetime, timezone

from app.pasarguard_sales import (
    PasarGuardPlanError, PasarGuardSalesAdapter,
    _expiry_from_months, load_pasarguard_plan_map,
)


class FakePasarGuard:
    def __init__(self):
        self.created = []
        self.updated = []
        self.topups = []
    async def create_user(self, **kwargs):
        self.created.append(kwargs)
        return {"id": 73, "username": kwargs["username"]}
    async def get_subscription_url(self, user_id):
        return "https://sub.example/native-token"
    async def add_user_quota(self, user_id, amount):
        self.topups.append((user_id, amount))
        return {"id": user_id, "data_limit": 10 + amount}
    async def get_user(self, user_id):
        return {"id": user_id, "expire": "2027-01-31T12:00:00+00:00",
                "data_limit": 1000, "used_traffic": 250}
    async def modify_user(self, user_id, changes):
        self.updated.append((user_id, changes))
        return {"id": user_id, "expire": changes["expire"],
                "data_limit": 1000, "used_traffic": 250}


class TestPasarGuardSalesAdapter(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.plan_map = load_pasarguard_plan_map('''{
          "basic-vless": {
            "protocol": "vless", "group_ids": [7, 7, 9],
            "proxy_settings": {"vless": {"flow": ""}}, "hwid_limit": 2
          }
        }''')
        self.client = FakePasarGuard()
        self.adapter = PasarGuardSalesAdapter(self.client, self.plan_map)

    async def test_create_maps_plan_and_returns_panel_subscription(self):
        result = await self.adapter.create_from_order({
            "id": 123, "plan_code": "basic-vless", "protocol": "vless",
            "username": "customer_1", "volume_gb": 5, "months": 1,
        })
        sent = self.client.created[0]
        self.assertEqual(sent["group_ids"], [7, 9])
        self.assertEqual(sent["data_limit"], 5 * 1024**3)
        self.assertEqual(sent["hwid_limit"], 2)
        self.assertEqual(result["provider_user_id"], "73")
        self.assertEqual(result["subscription_url"], "https://sub.example/native-token")

    async def test_missing_plan_mapping_fails_before_remote_write(self):
        with self.assertRaises(PasarGuardPlanError):
            await self.adapter.create_from_order({
                "id": 1, "plan_code": "unmapped", "protocol": "vless",
                "username": "customer_2", "volume_gb": 1, "months": 1,
            })
        self.assertEqual(self.client.created, [])

    async def test_protocol_mismatch_fails_before_remote_write(self):
        with self.assertRaises(PasarGuardPlanError):
            await self.adapter.create_from_order({
                "id": 1, "plan_code": "basic-vless", "protocol": "vmess",
                "username": "customer_3", "volume_gb": 1, "months": 1,
            })
        self.assertEqual(self.client.created, [])

    async def test_topup_converts_gb_to_bytes(self):
        await self.adapter.add_quota("73", 3)
        self.assertEqual(self.client.topups, [(73, 3 * 1024**3)])

    async def test_renewal_uses_calendar_months_and_preserves_usage(self):
        result = await self.adapter.renew("73", 1)
        self.assertEqual(result["data_limit"], 1000)
        self.assertEqual(result["used_traffic"], 250)
        self.assertEqual(self.client.updated[0][0], 73)
        self.assertIn("expire", self.client.updated[0][1])


    async def test_topup_rejects_boolean_and_fractional_amounts_before_write(self):
        for invalid in (True, 1.5, 0, "1.5"):
            with self.subTest(value=invalid):
                with self.assertRaises(ValueError):
                    await self.adapter.add_quota("73", invalid)
        self.assertEqual(self.client.topups, [])

    async def test_renewal_rejects_boolean_fractional_and_over_limit_months(self):
        for invalid in (True, 1.5, 0, 121, "1.5"):
            with self.subTest(value=invalid):
                with self.assertRaises(ValueError):
                    await self.adapter.renew("73", invalid)
        self.assertEqual(self.client.updated, [])

    def test_expiry_calculation_clamps_end_of_month(self):
        # 2027-01-31 + one calendar month -> 2027-02-28.
        stamp = int(datetime(2027, 1, 31, tzinfo=timezone.utc).timestamp() * 1000)
        value = _expiry_from_months(1, stamp)
        self.assertEqual(value, "2027-02-28T00:00:00+00:00")

    def test_invalid_mapping_is_rejected(self):
        for raw in ('[]', '{}', '{"x":{"protocol":"vless","group_ids":[],"proxy_settings":{}}}'):
            with self.assertRaises(PasarGuardPlanError):
                load_pasarguard_plan_map(raw)


if __name__ == "__main__":
    unittest.main()


class TestPasarGuardPerPlanRouting:
    def test_only_explicitly_mapped_plans_use_pasarguard(self):
        from app.pasarguard_sales import order_uses_pasarguard
        adapter = PasarGuardSalesAdapter(object(), {
            "native-vless": PasarGuardPlan("native-vless", "vless", (3,), {"vless": {}})
        })
        assert order_uses_pasarguard({"plan_code": "native-vless", "protocol": "vless", "representative_id": None}, adapter) is True
        assert order_uses_pasarguard({"plan_code": "legacy-vless", "protocol": "vless", "representative_id": None}, adapter) is False

    def test_representative_cannot_use_manager_owned_pasarguard_route(self):
        from app.pasarguard_sales import order_uses_pasarguard, PasarGuardPlanError
        adapter = PasarGuardSalesAdapter(object(), {
            "native-vless": PasarGuardPlan("native-vless", "vless", (3,), {"vless": {}})
        })
        with pytest.raises(PasarGuardPlanError):
            order_uses_pasarguard({"plan_code": "native-vless", "protocol": "vless", "representative_id": 9}, adapter)

    def test_mapped_protocol_mismatch_fails_before_route(self):
        from app.pasarguard_sales import order_uses_pasarguard, PasarGuardPlanError
        adapter = PasarGuardSalesAdapter(object(), {
            "native-vless": PasarGuardPlan("native-vless", "vless", (3,), {"vless": {}})
        })
        with pytest.raises(PasarGuardPlanError):
            order_uses_pasarguard({"plan_code": "native-vless", "protocol": "vmess", "representative_id": None}, adapter)
