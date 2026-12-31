import unittest
from unittest.mock import patch

from app.native_panels import native_user_exists
from app.panels.marzban import MarzbanError


class FakeNativeClient:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.closed = False
        self.looked_up = None

    async def get_user(self, username):
        self.looked_up = ("get_user", username)
        if self.error:
            raise self.error
        return self.result

    async def get_user_by_username(self, username):
        self.looked_up = ("get_user_by_username", username)
        if self.error:
            raise self.error
        return self.result

    async def close(self):
        self.closed = True


class TestNativeUsernameLookup(unittest.IsolatedAsyncioTestCase):
    async def test_not_found_is_available_and_client_is_closed(self):
        client = FakeNativeClient(error=MarzbanError("Marzban API HTTP 404"))
        with patch("app.native_panels.build_native_panel_adapter",
                   return_value=({"panel_type": "marzban"}, client, object())):
            exists = await native_user_exists("db.sqlite", "key", "marz-east", "newuser")
        self.assertFalse(exists)
        self.assertEqual(client.looked_up, ("get_user", "newuser"))
        self.assertTrue(client.closed)

    async def test_existing_user_is_detected_on_exact_provider(self):
        client = FakeNativeClient(result={"username": "buyer"})
        with patch("app.native_panels.build_native_panel_adapter",
                   return_value=({"panel_type": "pasarguard"}, client, object())):
            exists = await native_user_exists("db.sqlite", "key", "pg-east", "buyer")
        self.assertTrue(exists)
        self.assertEqual(client.looked_up, ("get_user_by_username", "buyer"))
        self.assertTrue(client.closed)

    async def test_permission_error_is_not_treated_as_free_username(self):
        client = FakeNativeClient(error=MarzbanError("Marzban API HTTP 403"))
        with patch("app.native_panels.build_native_panel_adapter",
                   return_value=({"panel_type": "marzban"}, client, object())):
            with self.assertRaisesRegex(MarzbanError, "403"):
                await native_user_exists("db.sqlite", "key", "marz-east", "buyer")
        self.assertTrue(client.closed)

    async def test_mismatched_provider_response_fails_closed(self):
        client = FakeNativeClient(result={"username": "someone-else"})
        with patch("app.native_panels.build_native_panel_adapter",
                   return_value=({"panel_type": "marzban"}, client, object())):
            with self.assertRaisesRegex(RuntimeError, "different username"):
                await native_user_exists("db.sqlite", "key", "marz-east", "buyer")
        self.assertTrue(client.closed)


if __name__ == "__main__":
    unittest.main()
