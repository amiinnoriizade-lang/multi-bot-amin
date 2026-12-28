import os
import unittest
from unittest.mock import patch

os.environ.setdefault("WEB_ADMIN_PASSWORD", "test-only-password")

from app import web


class PanelOperationsPageTest(unittest.TestCase):
    def test_admin_page_renders_safe_unresolved_summary_without_provider_mutation(self):
        rows = [{
            "id": 31,
            "account_id": 8,
            "order_id": None,
            "operation_type": "topup",
            "status": "unknown",
            "error": "provider request timed out",
            "created_at": "2026-12-28 10:00:00",
            "updated_at": "2026-12-28 10:01:00",
            "account_username": "safe_user",
            "order_username": None,
            "panel_type": "marzban",
            "panel_instance_id": "west-1",
            "provider_user_id": "safe_user",
        }]

        async def fake_list(path, *, limit):
            self.assertEqual(limit, 200)
            return rows

        client = web.app.test_client()
        with client.session_transaction() as session:
            session["ok"] = True
            session["role"] = "admin"
        with patch.object(web, "list_unresolved_panel_operations", fake_list):
            response = client.get("/panel-operations")

        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("تطبیق عملیات پنل", body)
        self.assertIn("safe_user", body)
        self.assertIn("marzban / west-1", body)
        self.assertIn("provider request timed out", body)
        self.assertIn("هیچ درخواست تغییری ارسال نمی‌شود", body)
        self.assertIn("بررسی فقط‌خواندنی", body)
        self.assertIn("/panel-operations/31/inspect", body)
        self.assertNotIn("idempotency_key", body)
        self.assertNotIn("request_json", body)

    def test_page_requires_admin_session(self):
        response = web.app.test_client().get("/panel-operations")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_staff_cannot_open_provider_reconciliation_page(self):
        client = web.app.test_client()
        with client.session_transaction() as session:
            session["ok"] = True
            session["role"] = "representative"
            session["permissions"] = ["admin.manage"]
        response = client.get("/panel-operations")
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
