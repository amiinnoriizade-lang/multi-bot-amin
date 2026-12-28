import unittest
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

    def test_native_panel_journal_helpers_are_available_to_workflows(self):
        self.assertIs(web_ops.begin_panel_operation, begin_panel_operation)
        self.assertIs(web_ops.finish_panel_operation, finish_panel_operation)
        self.assertIs(web_ops.get_panel_account_link, get_panel_account_link)


if __name__ == "__main__":
    unittest.main()
