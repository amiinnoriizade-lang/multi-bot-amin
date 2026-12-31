import base64
import unittest

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from app.wireguard import generate_wireguard_keypair, render_wireguard_client_config


class WireGuardKeyAndConfigTests(unittest.TestCase):
    def test_keypair_is_x25519_compatible_and_32_bytes(self):
        private_key, public_key = generate_wireguard_keypair()
        private_raw = base64.b64decode(private_key, validate=True)
        public_raw = base64.b64decode(public_key, validate=True)
        derived = X25519PrivateKey.from_private_bytes(private_raw).public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
        self.assertEqual(len(private_raw), 32)
        self.assertEqual(len(public_raw), 32)
        self.assertEqual(public_raw, derived)

    def test_renders_valid_full_tunnel_config(self):
        private_key, public_key = generate_wireguard_keypair()
        config = render_wireguard_client_config(private_key, {
            "server_public_key": public_key,
            "address": "10.8.0.2/32",
            "endpoint": "vpn.example.test:51820",
            "dns": "1.1.1.1, 8.8.8.8",
        })
        self.assertIn(f"PrivateKey = {private_key}", config)
        self.assertIn(f"PublicKey = {public_key}", config)
        self.assertIn("AllowedIPs = 0.0.0.0/0, ::/0", config)
        self.assertIn("DNS = 1.1.1.1, 8.8.8.8", config)

    def test_rejects_invalid_or_injectable_config_fields(self):
        private_key, public_key = generate_wireguard_keypair()
        base = {
            "server_public_key": public_key,
            "address": "10.8.0.2/32",
            "endpoint": "vpn.example.test:51820",
            "dns": "1.1.1.1",
        }
        for change in (
            {"address": "10.8.0.2/24"},
            {"endpoint": "vpn.example.test:51820\nPostUp=evil"},
            {"dns": "1.1.1.1\nPostUp=evil"},
            {"server_public_key": "bad"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                render_wireguard_client_config(private_key, {**base, **change})


if __name__ == "__main__":
    unittest.main()


class WireGuardPublicKeyDerivationTests(unittest.TestCase):
    def test_public_key_can_be_rederived_from_private_key(self):
        from app.wireguard import generate_wireguard_keypair, wireguard_public_key
        private, public = generate_wireguard_keypair()
        self.assertEqual(wireguard_public_key(private), public)

    def test_public_key_derivation_rejects_invalid_private_key(self):
        from app.wireguard import wireguard_public_key
        with self.assertRaises(ValueError):
            wireguard_public_key("not-a-wireguard-key")
