import ast
from pathlib import Path
import unittest


class TestTelegramNativePanelMenu(unittest.TestCase):
    def test_native_panel_registry_is_reachable_from_admin_home(self):
        source = Path("app/main.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        menu_functions = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "admin_home_kb"
        ]
        self.assertEqual(len(menu_functions), 1)
        menu_source = ast.get_source_segment(source, menu_functions[0]) or ""
        self.assertIn("مدیریت اتصال‌های پنل بومی", menu_source)
        self.assertIn("admin:nativepanels", menu_source)

    def test_native_panel_callback_handler_exists(self):
        source = Path("app/main.py").read_text(encoding="utf-8")
        self.assertIn("if action=='nativepanels':", source)
        self.assertIn("if action.startswith('nativepanel:'):", source)
        self.assertIn("if action.startswith('nativepaneltoggle:'):", source)
        self.assertIn("if action.startswith('nativepaneltest:'):", source)


if __name__ == "__main__":
    unittest.main()
