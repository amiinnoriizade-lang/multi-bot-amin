import unittest
from unittest.mock import patch
from types import SimpleNamespace

from app import web_ops
from app.panel_accounts import (
    begin_panel_operation,
    finish_panel_operation,
    get_panel_account_link,
)


class _MappedAdapter:
    plan_map = {"manager-plan": object()}

    def plan_for_order(self, order):
        return object()


class WebOpsPanelAccountImportsTest(unittest.TestCase):
    def test_legacy_pasarguard_requires_explicit_plan_mapping(self):
        cfg = SimpleNamespace(pasarguard_enabled=True)
        self.assertTrue(web_ops._uses_legacy_pasarguard_order(
            {"plan_code": "manager-plan", "representative_id": None},
            cfg, _MappedAdapter()))
        self.assertFalse(web_ops._uses_legacy_pasarguard_order(
            {"plan_code": "vpnui-plan", "representative_id": None},
            cfg, _MappedAdapter()))

    def test_legacy_pasarguard_disabled_does_not_route_even_mapped_plan(self):
        cfg = SimpleNamespace(pasarguard_enabled=False)
        self.assertFalse(web_ops._uses_legacy_pasarguard_order(
            {"plan_code": "manager-plan", "representative_id": None},
            cfg, _MappedAdapter()))

    def test_missing_marzban_instance_never_falls_back_to_global_pasarguard(self):
        cfg = SimpleNamespace(
            database_path="unused", encryption_key="unused",
            pasarguard_enabled=True, pasarguard_instance_id="same-id",
        )
        link = {"panel_type": "marzban", "panel_instance_id": "same-id"}
        with patch.object(web_ops, "get_native_panel_instance", return_value=None):
            with self.assertRaisesRegex(ValueError, "refusing to use credentials"):
                web_ops._adapter_for_native_link(cfg, link)

    def test_duplicate_registry_and_legacy_plan_mapping_fails_closed(self):
        cfg = SimpleNamespace(pasarguard_enabled=True)
        adapter = _MappedAdapter()
        with self.assertRaisesRegex(ValueError, "both a native registry instance"):
            web_ops._reject_duplicate_legacy_native_mapping(
                {"plan_code": "manager-plan"}, cfg, adapter,
                {"instance_id": "marzban-east"})
        web_ops._reject_duplicate_legacy_native_mapping(
            {"plan_code": "other-plan"}, cfg, adapter,
            {"instance_id": "marzban-east"})

    def test_native_panel_journal_helpers_are_available_to_workflows(self):
        self.assertIs(web_ops.begin_panel_operation, begin_panel_operation)
        self.assertIs(web_ops.finish_panel_operation, finish_panel_operation)
        self.assertIs(web_ops.get_panel_account_link, get_panel_account_link)


if __name__ == "__main__":
    unittest.main()
