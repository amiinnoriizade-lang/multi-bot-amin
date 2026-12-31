import os
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("WEB_ADMIN_PASSWORD", "test-only-password")

from app import web


class NodeAgentWebPageTests(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".sqlite3")
        os.close(fd)
        self.client = web.app.test_client()

    def tearDown(self):
        os.unlink(self.db_path)

    def login(self, role="admin"):
        with self.client.session_transaction() as session:
            session["ok"] = True
            session["role"] = role

    def test_admin_page_lists_nodes_without_secrets(self):
        self.login()
        with patch.object(web, "dbpath", return_value=self.db_path):
            response = self.client.get("/node-agents")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("ثبت نود مستقل لینوکس", body)
        self.assertIn("Bearer Token", body)
        self.assertIn("اثر انگشت SHA-256", body)

    def test_page_rejects_non_admin_role(self):
        self.login("representative")
        with patch.object(web, "dbpath", return_value=self.db_path):
            response = self.client.get("/node-agents")
        self.assertEqual(response.status_code, 403)

    def test_post_requires_csrf(self):
        self.login()
        with patch.object(web, "dbpath", return_value=self.db_path):
            response = self.client.post("/node-agents", data={"node_id": "node-1"})
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
