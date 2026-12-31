import base64
import tempfile
import unittest
from unittest.mock import patch

from node_agent.server import AgentError, Settings, Store, WireGuard


class FakeSettings:
    interface = "wg0"


class NodeAgentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(self.tmp.name + "/agent.sqlite3")
        self.wg = WireGuard(FakeSettings(), self.store)
        self.wg.run = lambda *args: "server-public-key"

    def tearDown(self):
        self.tmp.cleanup()

    def public_key(self):
        return base64.b64encode(b"x" * 32).decode()

    def test_create_peer_is_idempotent(self):
        payload = {"name": "customer-1", "public_key": self.public_key(),
                   "allowed_ip": "10.8.0.2/32"}
        with patch.object(self.wg, "ensure_ready"):
            first, created = self.wg.create_peer(payload)
            second, created_again = self.wg.create_peer(payload)
        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(first["peer_id"], second["peer_id"])
        self.assertEqual(len(self.store.list()), 1)

    def test_reject_duplicate_ip_and_name(self):
        with patch.object(self.wg, "ensure_ready"):
            self.wg.create_peer({"name": "one", "public_key": self.public_key(),
                                 "allowed_ip": "10.8.0.2/32"})
            with self.assertRaises(AgentError):
                self.wg.create_peer({"name": "two",
                    "public_key": base64.b64encode(b"y" * 32).decode(),
                    "allowed_ip": "10.8.0.2/32"})

    def test_reject_non_host_prefix(self):
        with patch.object(self.wg, "ensure_ready"):
            with self.assertRaises(AgentError):
                self.wg.create_peer({"name": "one", "public_key": self.public_key(),
                                     "allowed_ip": "10.8.0.0/24"})

    def test_kernel_peer_removed_if_database_insert_fails(self):
        with patch.object(self.wg, "ensure_ready"), \
             patch.object(self.wg, "run") as run, \
             patch.object(self.store, "insert", side_effect=RuntimeError("disk full")):
            with self.assertRaises(RuntimeError):
                self.wg.create_peer({"name": "one", "public_key": self.public_key(),
                                     "allowed_ip": "10.8.0.2/32"})
        self.assertEqual(run.call_args_list[-1].args,
                         ("set", "wg0", "peer", self.public_key(), "remove"))

    def test_delete_is_safe_for_unknown_peer(self):
        with patch.object(self.wg, "ensure_ready"):
            self.assertFalse(self.wg.delete_peer("00000000-0000-0000-0000-000000000000"))


if __name__ == "__main__":
    unittest.main()
