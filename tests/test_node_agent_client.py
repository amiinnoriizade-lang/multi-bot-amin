import hashlib
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from app.node_agent import NodeAgentClient, NodeAgentError


class FakeSSLObject:
    def __init__(self, certificate):
        self.certificate = certificate

    def getpeercert(self, binary_form=False):
        return self.certificate if binary_form else {}


class FakeNetworkStream:
    def __init__(self, certificate):
        self.ssl_object = FakeSSLObject(certificate)

    def get_extra_info(self, name):
        return self.ssl_object if name == "ssl_object" else None


class FakeResponse:
    def __init__(self, certificate):
        self.extensions = {"network_stream": FakeNetworkStream(certificate)}


class NodeAgentClientPinTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cert_path = Path(self.tmp.name) / "node-cert.pem"
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "node-agent.test")])
        self.cert = (
            x509.CertificateBuilder()
            .subject_name(name).issuer_name(name).public_key(self.key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(datetime.now(timezone.utc) - timedelta(minutes=1))
            .not_valid_after(datetime.now(timezone.utc) + timedelta(days=30))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("node-agent.test")]), critical=False)
            .sign(self.key, hashes.SHA256())
        )
        self.der = self.cert.public_bytes(serialization.Encoding.DER)
        self.cert_path.write_bytes(self.cert.public_bytes(serialization.Encoding.PEM))
        self.fingerprint = hashlib.sha256(self.der).hexdigest()

    def tearDown(self):
        self.tmp.cleanup()

    def make_client(self, url="https://node-agent.test", fingerprint=None):
        return NodeAgentClient(url, "t" * 40, ca_cert=str(self.cert_path),
                               certificate_sha256=fingerprint or self.fingerprint)

    def test_requires_https_and_long_token(self):
        with self.assertRaises(ValueError):
            NodeAgentClient("http://node-agent.test", "t" * 40,
                            ca_cert=str(self.cert_path), certificate_sha256=self.fingerprint)
        with self.assertRaises(ValueError):
            NodeAgentClient("https://node-agent.test", "short",
                            ca_cert=str(self.cert_path), certificate_sha256=self.fingerprint)

    def test_rejects_mismatched_configured_fingerprint(self):
        with self.assertRaises(ValueError):
            self.make_client(fingerprint="0" * 64)

    def test_pins_actual_peer_certificate(self):
        client = self.make_client()
        try:
            client._verify_response_certificate(FakeResponse(self.der))
            with self.assertRaises(NodeAgentError):
                client._verify_response_certificate(FakeResponse(b"other certificate"))
        finally:
            import asyncio
            asyncio.run(client.close())

    def test_fails_closed_when_transport_has_no_tls_peer(self):
        client = self.make_client()
        try:
            with self.assertRaises(NodeAgentError):
                client._verify_response_certificate(FakeResponse(b""))
        finally:
            import asyncio
            asyncio.run(client.close())


if __name__ == "__main__":
    unittest.main()
