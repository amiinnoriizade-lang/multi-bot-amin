import asyncio
import hashlib
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from app.node_registry import (
    build_node_agent_client, get_node_agent, list_node_agents, save_node_agent,
    set_node_agent_enabled,
)


class NodeAgentRegistryTests(unittest.TestCase):
    def setUp(self):
        fd, self.db = tempfile.mkstemp(suffix=".sqlite3")
        os.close(fd)
        self.tmp = tempfile.TemporaryDirectory()
        self.key = Fernet.generate_key().decode()
        private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "node.test")])
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                .public_key(private.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(datetime.now(timezone.utc)-timedelta(minutes=1))
                .not_valid_after(datetime.now(timezone.utc)+timedelta(days=10))
                .add_extension(x509.SubjectAlternativeName([x509.DNSName("node.test")]),False)
                .sign(private, hashes.SHA256()))
        self.cert_path = Path(self.tmp.name) / "node.pem"
        self.cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        self.fingerprint = hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()

    def tearDown(self):
        os.unlink(self.db)
        self.tmp.cleanup()

    def save(self, **kw):
        values = dict(node_id="wg-eu", name="WireGuard EU",
            base_url="https://node.test:8787", token="t"*40,
            ca_cert_path=str(self.cert_path), certificate_sha256=self.fingerprint,
            protocols=["wireguard"], enabled=True)
        values.update(kw)
        return save_node_agent(self.db, self.key, **values)

    def test_secret_is_encrypted_and_not_listed(self):
        self.save()
        rows = list_node_agents(self.db)
        self.assertEqual(len(rows), 1)
        self.assertNotIn("token", rows[0])
        self.assertNotIn("t"*40, str(rows[0]))
        self.assertEqual(get_node_agent(self.db, self.key, "wg-eu")["token"], "t"*40)

    def test_exact_node_client_uses_pinned_certificate(self):
        self.save()
        row, client = build_node_agent_client(self.db, self.key, "wg-eu")
        self.assertEqual(row["node_id"], "wg-eu")
        self.assertEqual(client.fingerprint, self.fingerprint)
        asyncio.run(client.close())

    def test_rejects_plain_http_and_unsupported_protocol(self):
        with self.assertRaises(ValueError):
            self.save(base_url="http://node.test")
        with self.assertRaises(ValueError):
            self.save(protocols=["openvpn"])

    def test_disable_blocks_client_and_can_be_reenabled(self):
        self.save()
        self.assertTrue(set_node_agent_enabled(self.db, "wg-eu", False))
        with self.assertRaisesRegex(ValueError, "غیرفعال"):
            get_node_agent(self.db, self.key, "wg-eu")
        self.assertTrue(set_node_agent_enabled(self.db, "wg-eu", True))
        self.assertEqual(get_node_agent(self.db, self.key, "wg-eu")["node_id"], "wg-eu")

    def test_same_id_updates_record_without_duplicate(self):
        self.save()
        self.save(name="Updated WireGuard EU")
        self.assertEqual(len(list_node_agents(self.db)), 1)
        self.assertEqual(list_node_agents(self.db)[0]["name"], "Updated WireGuard EU")


if __name__ == "__main__":
    unittest.main()
