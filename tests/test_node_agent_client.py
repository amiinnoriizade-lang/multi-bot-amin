import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.node_agent import NodeAgentClient


class NodeAgentClientValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cert = Path(self.tmp.name) / "cert.pem"
        self.cert.write_text(
            "-----BEGIN CERTIFICATE-----\n"
            "MIIBszCCAVmgAwIBAgIUJ2JqQXo3a0d4cW5hR2Zha2VDZXJ0aWZpY2F0ZTAKBggqhkjOPQQDAjASMRAwDgYDVQQDDAd0ZXN0LWNhMB4XDTI2MDEwMTAwMDAwMFoXDTM2MDEwMTAwMDAwMFowEjEQMA4GA1UEAwwHdGVzdC1jYTBZMBMGByqGSM49AgEGCCqGSM49AwEHA0IABKQ0f0bJ7nY7VY9t8x4K7mQj7V2gQ7J0v7mG2s9p8k1v2m3n4b5c6d7e8f9g0h1i2j3k4l5m6n7o8p9q0r1s2jUzBRMB0GA1UdDgQWBBQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAfBgNVHSMEGDAWgBQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAwDwYDVR0TAQH/BAUwAwEB/zAKBggqhkjOPQQDAgNIADBFAiEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACIBAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA==\n"
            "-----END CERTIFICATE-----\n"
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_requires_https_and_long_token(self):
        with self.assertRaises(ValueError):
            NodeAgentClient("http://node.example", "x" * 40,
                            ca_cert=str(self.cert), certificate_sha256="0" * 64)
        with self.assertRaises(ValueError):
            NodeAgentClient("https://node.example", "short",
                            ca_cert=str(self.cert), certificate_sha256="0" * 64)

    def test_rejects_malformed_fingerprint(self):
        with self.assertRaises(ValueError):
            NodeAgentClient("https://node.example", "x" * 40,
                            ca_cert=str(self.cert), certificate_sha256="not-a-fingerprint")


if __name__ == "__main__":
    unittest.main()
