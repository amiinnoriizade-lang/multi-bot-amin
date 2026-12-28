import unittest

from app import web_ops
from app.panel_accounts import (
    begin_panel_operation,
    finish_panel_operation,
    get_panel_account_link,
)


class WebOpsPanelAccountImportsTest(unittest.TestCase):
    def test_native_panel_journal_helpers_are_available_to_workflows(self):
        self.assertIs(web_ops.begin_panel_operation, begin_panel_operation)
        self.assertIs(web_ops.finish_panel_operation, finish_panel_operation)
        self.assertIs(web_ops.get_panel_account_link, get_panel_account_link)


if __name__ == "__main__":
    unittest.main()
