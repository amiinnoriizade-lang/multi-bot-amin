import base64
import tempfile
import unittest
from unittest.mock import patch

from node_agent.server import AgentError, Settings, Store, WireGuard


class FakeSettings:
    interface = "wg0"
    endpoint = "vpn.example.test:51820"
    server_address = "10.8.0.1/24"
    dns = "1.1.1.1"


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

    def test_list_peers_returns_connection_details_without_mutating_peer_state(self):
        public = self.public_key()
        with patch.object(self.wg, "ensure_ready"), patch.object(self.wg, "run") as run:
            peer, _ = self.wg.create_peer({
                "name": "read-only-client", "public_key": public,
                "allowed_ip": "10.8.0.2/32",
            })
            run.return_value = "server-public-key"
            listed = self.wg.list_peers()
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["peer_id"], peer["peer_id"])
        self.assertEqual(listed[0]["endpoint"], "vpn.example.test:51820")
        self.assertEqual(listed[0]["dns"], "1.1.1.1")
        self.assertEqual(listed[0]["server_public_key"], "server-public-key")
        self.assertEqual(len(self.store.list()), 1)
        self.assertEqual(run.call_args.args,
                         ("show", "wg0", "public-key"))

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

    def test_reconcile_does_not_restore_peer_already_expired_by_time(self):
        import time
        public_key = self.public_key()
        self.store.insert("expired-client", public_key, "10.8.0.2/32",
                          quota_bytes=0,
                          expires_at_ms=(time.time_ns() // 1_000_000) - 1000)
        calls = []
        def fake_run(*args):
            calls.append(args)
            if args == ("show", "wg0", "transfer"):
                return ""
            return "server-public-key"
        self.wg.run = fake_run
        self.wg.reconcile()
        peer = self.store.list()[0]
        self.assertFalse(peer["enabled"])
        self.assertTrue(peer["expired"])
        self.assertIn(("set", "wg0", "peer", public_key, "remove"), calls)
        self.assertNotIn(("set", "wg0", "peer", public_key,
                          "allowed-ips", "10.8.0.2/32",
                          "persistent-keepalive", "25"), calls)

    def test_enable_disable_updates_kernel_and_persistent_state(self):
        with patch.object(self.wg, "ensure_ready"), patch.object(self.wg, "run") as run:
            peer, _ = self.wg.create_peer({"name": "one", "public_key": self.public_key(),
                                           "allowed_ip": "10.8.0.2/32"})
            disabled = self.wg.set_peer_enabled(peer["peer_id"], False)
            self.assertEqual(disabled["enabled"], 0)
            self.assertEqual(self.store.list()[0]["enabled"], 0)
            enabled = self.wg.set_peer_enabled(peer["peer_id"], True)
            self.assertEqual(enabled["enabled"], 1)
            self.assertEqual(self.store.list()[0]["enabled"], 1)
        self.assertIn(("set", "wg0", "peer", self.public_key(), "remove"), [c.args for c in run.call_args_list])
        self.assertIn(("set", "wg0", "peer", self.public_key(), "allowed-ips", "10.8.0.2/32", "persistent-keepalive", "25"), [c.args for c in run.call_args_list])

    def test_disabled_peer_is_not_reapplied_during_reconcile(self):
        with patch.object(self.wg, "ensure_ready"), patch.object(self.wg, "run") as run:
            peer, _ = self.wg.create_peer({"name": "one", "public_key": self.public_key(),
                                           "allowed_ip": "10.8.0.2/32"})
            self.wg.set_peer_enabled(peer["peer_id"], False)
            run.reset_mock()
            self.wg.reconcile()
        self.assertIn(("set", "wg0", "peer", self.public_key(), "remove"), [c.args for c in run.call_args_list])
        self.assertFalse(any("allowed-ips" in c.args for c in run.call_args_list))

    def test_ip_allocator_skips_server_and_existing_peer_addresses(self):
        with patch.object(self.wg, "ensure_ready"):
            self.wg.create_peer({"name": "one", "public_key": self.public_key(),
                                 "allowed_ip": "10.8.0.2/32"})
            self.assertEqual(self.wg._allocate_client_ip(), "10.8.0.3/32")

    def test_ip_allocator_rejects_exhausted_subnet(self):
        self.wg.settings.server_address = "192.0.2.1/30"
        with patch.object(self.wg, "ensure_ready"):
            self.wg.create_peer({"name": "one", "public_key": self.public_key(),
                                 "allowed_ip": "192.0.2.2/32"})
            with self.assertRaises(AgentError):
                self.wg._allocate_client_ip()

    def test_provision_peer_is_idempotent_and_never_handles_private_key(self):
        public = self.public_key()
        with patch.object(self.wg, "ensure_ready"), patch.object(self.wg, "run") as run:
            first = self.wg.provision_peer("customer-1", public, expires_at_ms=2_000_000_000_000)
            second = self.wg.provision_peer("customer-1", public, expires_at_ms=2_000_000_000_000)
        self.assertEqual(first["peer_id"], second["peer_id"])
        self.assertEqual(first["address"], second["address"])
        self.assertEqual(first["public_key"], public)
        self.assertNotIn("private_key", first)
        self.assertEqual(len(self.store.list()), 1)
        adds = [call for call in run.call_args_list
                if call.args[:3] == ("set", "wg0", "peer")]
        self.assertEqual(len(adds), 1)

    def test_provision_peer_rejects_reusing_public_key_with_different_name(self):
        public = self.public_key()
        with patch.object(self.wg, "ensure_ready"), patch.object(self.wg, "run"):
            self.wg.provision_peer("customer-1", public, expires_at_ms=2_000_000_000_000)
            with self.assertRaisesRegex(AgentError, "different peer name"):
                self.wg.provision_peer("customer-2", public, expires_at_ms=2_000_000_000_000)

    def test_provision_peer_rejects_invalid_public_key(self):
        with patch.object(self.wg, "ensure_ready"):
            with self.assertRaises(AgentError):
                self.wg.provision_peer("customer-1", "invalid")


    def test_provision_peer_persists_quota_and_expiry_limits(self):
        public = self.public_key()
        expiry = 2_000_000_000_000
        with patch.object(self.wg, "ensure_ready"), patch.object(self.wg, "run"):
            peer = self.wg.provision_peer(
                "customer-limit", public, quota_bytes=5 * 1024**3,
                expires_at_ms=expiry,
            )
        self.assertEqual(peer["quota_bytes"], 5 * 1024**3)
        self.assertEqual(peer["expires_at_ms"], expiry)
        self.assertEqual(self.store.list()[0]["quota_bytes"], 5 * 1024**3)

    def test_usage_monitor_disables_peer_when_quota_is_reached(self):
        public = self.public_key()
        with patch.object(self.wg, "ensure_ready"), patch.object(self.wg, "run") as run:
            peer, _ = self.wg.create_peer({
                "name": "quota-user", "public_key": public,
                "allowed_ip": "10.8.0.2/32",
                "quota_bytes": 100, "expires_at_ms": 2_000_000_000_000,
            })
            run.side_effect = lambda *args: (
                f"{public}\t60\t50" if args[-1:] == ("transfer",)
                else "server-public-key"
            )
            changed = self.wg.enforce_limits(now_ms=1_900_000_000_000)
        saved = self.store.by_id(peer["peer_id"])
        self.assertEqual(changed, [peer["peer_id"]])
        self.assertEqual(saved["enabled"], 0)
        self.assertEqual(saved["expired"], 1)
        self.assertEqual(saved["rx_bytes_total"] + saved["tx_bytes_total"], 110)

    def test_usage_monitor_disables_peer_at_expiry(self):
        public = self.public_key()
        with patch.object(self.wg, "ensure_ready"), patch.object(self.wg, "run") as run:
            peer, _ = self.wg.create_peer({
                "name": "expiry-user", "public_key": public,
                "allowed_ip": "10.8.0.2/32",
                "quota_bytes": 0, "expires_at_ms": 1_000,
            })
            run.side_effect = lambda *args: (
                f"{public}\t0\t0" if args[-1:] == ("transfer",)
                else "server-public-key"
            )
            changed = self.wg.enforce_limits(now_ms=1_000)
        self.assertEqual(changed, [peer["peer_id"]])
        self.assertTrue(self.store.by_id(peer["peer_id"])["expired"])

    def test_update_peer_limits_can_restore_expired_peer_and_reset_usage(self):
        public = self.public_key()
        with patch.object(self.wg, "ensure_ready"), patch.object(self.wg, "run") as run:
            peer, _ = self.wg.create_peer({
                "name": "renew-user", "public_key": public,
                "allowed_ip": "10.8.0.2/32",
            })
            self.store.mark_expired(peer["peer_id"])
            run.side_effect = lambda *args: (
                f"{public}\t120\t80" if args[-1:] == ("transfer",)
                else "server-public-key"
            )
            updated = self.wg.update_peer_limits(
                peer["peer_id"], 5 * 1024**3, 2_000_000_000_000,
                reset_usage=True,
            )
        self.assertEqual(updated["enabled"], 1)
        self.assertEqual(updated["expired"], 0)
        self.assertEqual(updated["quota_bytes"], 5 * 1024**3)
        self.assertEqual(updated["rx_bytes_total"], 0)
        self.assertEqual(updated["tx_bytes_total"], 0)
        self.assertEqual(updated["last_rx_bytes"], 120)
        self.assertEqual(updated["last_tx_bytes"], 80)

    def test_expired_peer_cannot_be_enabled(self):
        public = self.public_key()
        with patch.object(self.wg, "ensure_ready"), patch.object(self.wg, "run"):
            peer, _ = self.wg.create_peer({
                "name": "expired-user", "public_key": public,
                "allowed_ip": "10.8.0.2/32",
            })
            self.store.mark_expired(peer["peer_id"])
            with self.assertRaisesRegex(AgentError, "Expired WireGuard"):
                self.wg.set_peer_enabled(peer["peer_id"], True)

    def test_delete_is_safe_for_unknown_peer(self):
        with patch.object(self.wg, "ensure_ready"):
            self.assertFalse(self.wg.delete_peer("00000000-0000-0000-0000-000000000000"))


if __name__ == "__main__":
    unittest.main()
