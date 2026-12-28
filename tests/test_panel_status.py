import unittest
from datetime import datetime, timezone

from app.panel_status import (
    native_online_label_fa, native_status_label_fa,
    normalize_native_account_status,
)


class TestNativePanelStatus(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2030, 1, 1, tzinfo=timezone.utc)

    def test_marzban_epoch_seconds_and_usage_are_normalized(self):
        result = normalize_native_account_status("marzban", {
            "username": "amin", "status": "active",
            "expire": 1_900_000_000, "data_limit": 10_000,
            "used_traffic": 4_000,
        }, now=self.now)
        self.assertEqual(result["status"], "active")
        self.assertEqual(result["used_bytes"], 4_000)
        self.assertEqual(result["limit_bytes"], 10_000)
        self.assertEqual(result["remaining_bytes"], 6_000)
        self.assertIsNone(result["online"])

    def test_milliseconds_and_iso_expiry(self):
        future_ms = int(datetime(2031, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
        ms = normalize_native_account_status("provider", {"expire": future_ms}, now=self.now)
        iso = normalize_native_account_status("marzneshin", {
            "expire_date": "2029-12-31T23:59:59Z"
        }, now=self.now)
        self.assertEqual(ms["status"], "unknown")
        self.assertEqual(iso["status"], "expired")

    def test_explicit_disabled_takes_precedence_over_future_expiry(self):
        result = normalize_native_account_status("marzneshin", {
            "enabled": False, "expire_strategy": "fixed_date",
            "expire_date": "2035-01-01T00:00:00Z",
        }, now=self.now)
        self.assertEqual(result["status"], "disabled")
        self.assertFalse(result["enabled"])

    def test_quota_exhausted_and_unlimited_quota(self):
        exhausted = normalize_native_account_status("marzban", {
            "status": "active", "data_limit": 100, "used_traffic": 100,
        }, now=self.now)
        unlimited = normalize_native_account_status("marzneshin", {
            "data_limit": 0, "used_traffic": 100,
        }, now=self.now)
        self.assertEqual(exhausted["status"], "quota_exhausted")
        self.assertEqual(exhausted["remaining_bytes"], 0)
        self.assertTrue(unlimited["unlimited_quota"])
        self.assertIsNone(unlimited["remaining_bytes"])

    def test_remnawave_nested_traffic_and_status_fields(self):
        result = normalize_native_account_status("remnawave", {
            "username": "remna_user", "status": "LIMITED",
            "trafficLimitBytes": 5000,
            "expireAt": "2031-01-01T00:00:00.000Z",
            "userTraffic": {"usedTrafficBytes": 4500, "onlineAt": "2030-12-31T23:59:00Z"},
        }, now=self.now)
        self.assertEqual(result["status"], "quota_exhausted")
        self.assertEqual(result["used_bytes"], 4500)
        self.assertEqual(result["limit_bytes"], 5000)
        self.assertEqual(result["remaining_bytes"], 500)
        self.assertIsNone(result["online"])

    def test_explicit_online_boolean_only(self):
        online = normalize_native_account_status("x", {"online": True}, now=self.now)
        string = normalize_native_account_status("x", {"online": "true"}, now=self.now)
        self.assertIs(online["online"], True)
        self.assertIsNone(string["online"])
        self.assertEqual(native_online_label_fa(None), "وضعیت اتصال نامشخص")

    def test_invalid_or_negative_usage_is_not_trusted(self):
        result = normalize_native_account_status("x", {
            "used_traffic": -1, "data_limit": "not-a-number",
            "expire_date": "invalid",
        }, now=self.now)
        self.assertIsNone(result["used_bytes"])
        self.assertIsNone(result["limit_bytes"])
        self.assertIsNone(result["expires_at"])
        self.assertEqual(result["status"], "unknown")

    def test_status_labels(self):
        self.assertEqual(native_status_label_fa("active"), "فعال")
        self.assertEqual(native_status_label_fa("quota_exhausted"), "اتمام حجم")
        self.assertEqual(native_status_label_fa("other"), "نامشخص")

    def test_rejects_non_object_user(self):
        with self.assertRaises(TypeError):
            normalize_native_account_status("x", [], now=self.now)


if __name__ == "__main__":
    unittest.main()
