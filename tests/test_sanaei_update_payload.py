import unittest
from unittest.mock import AsyncMock

from app.panels.xui import SanaeiClient
from app.vpnui import VPNUIError


class TestSanaeiUpdatePayload(unittest.IsolatedAsyncioTestCase):
    def make_client(self, client_id):
        panel = object.__new__(SanaeiClient)
        panel.dry_run = False
        panel.request = AsyncMock(return_value={"success": True})
        panel._get_client_record = AsyncMock(return_value=(
            {"totalGB": 15 * 1024**3, "expiryTime": 1801389854338, "enable": True},
            [1],
        ))
        payload = {
            "id": client_id,
            "email": "sample-user",
            "totalGB": 15 * 1024**3,
            "expiryTime": 1801389854338,
            "enable": True,
            "up": 1843,
            "down": 5606,
            "reset": 0,
        }
        return panel, payload

    async def test_numeric_get_id_is_stringified_only_in_update_payload(self):
        panel, client = self.make_client(12345)
        original = dict(client)

        await panel.update_client(1, "identity", client)

        args = panel.request.await_args
        self.assertEqual(args.args, (
            "POST", "/panel/api/clients/update/sample-user"
        ))
        sent = args.kwargs["json"]
        self.assertEqual(sent["id"], "12345")
        self.assertIsInstance(sent["id"], str)
        self.assertEqual({k: v for k, v in sent.items() if k != "id"},
                         {k: v for k, v in original.items() if k != "id"})
        self.assertEqual(client, original)
        panel._get_client_record.assert_awaited_once_with("sample-user")

    async def test_string_id_remains_unchanged(self):
        panel, client = self.make_client("uuid-as-string")

        await panel.update_client(1, "identity", client)

        self.assertEqual(panel.request.await_args.kwargs["json"]["id"],
                         "uuid-as-string")

    async def test_boolean_id_is_rejected_before_remote_write(self):
        panel, client = self.make_client(True)

        with self.assertRaises(VPNUIError):
            await panel.update_client(1, "identity", client)

        panel.request.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
