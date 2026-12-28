import unittest
from datetime import datetime, timezone

from app.native_expiry import native_user_expiry_ms


class NativeExpiryTests(unittest.TestCase):
    def test_epoch_seconds_and_milliseconds(self):
        self.assertEqual(native_user_expiry_ms({"expire": 1_900_000_000}), 1_900_000_000_000)
        self.assertEqual(native_user_expiry_ms({"expire": 1_900_000_000_000}), 1_900_000_000_000)

    def test_iso_fields_for_marzneshin_and_remnawave(self):
        expected = int(datetime(2031, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
        self.assertEqual(native_user_expiry_ms({"expire_date": "2031-01-01T00:00:00Z"}), expected)
        self.assertEqual(native_user_expiry_ms({"expireAt": "2031-01-01T00:00:00.000Z"}), expected)

    def test_timezone_is_normalized_to_utc(self):
        expected = int(datetime(2030, 12, 31, 22, 0, tzinfo=timezone.utc).timestamp() * 1000)
        self.assertEqual(native_user_expiry_ms({"expire_date": "2031-01-01T00:00:00+02:00"}), expected)

    def test_zero_and_missing_mean_unlimited(self):
        self.assertEqual(native_user_expiry_ms({"expire": 0}), 0)
        self.assertEqual(native_user_expiry_ms({"expireAt": None}), 0)
        self.assertEqual(native_user_expiry_ms({}), 0)

    def test_malformed_nonempty_expiry_fails_closed(self):
        for value in ("not-a-date", -1, True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                native_user_expiry_ms({"expireAt": value})

    def test_provider_field_priority_skips_empty_values(self):
        expected = 1_900_000_000_000
        self.assertEqual(native_user_expiry_ms({
            "expireAt": None, "expire_date": "", "expire": 1_900_000_000,
        }), expected)


if __name__ == "__main__":
    unittest.main()
