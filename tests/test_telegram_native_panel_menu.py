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


    def test_native_sales_plan_can_be_added_to_catalog_from_telegram(self):
        source = Path("app/main.py").read_text(encoding="utf-8")
        self.assertIn("admin:nativecatalog:", source)
        self.assertIn("@dp.message(Flow.native_catalog_plan)", source)
        self.assertIn("resolve_native_plan(cfg.database_path,cfg.encryption_key,native_code,protocol,instance_id=instance_id)", source)
        self.assertIn("INSERT INTO plans(code,protocol,inbound_id,panel_id,native_panel_instance_id,native_plan_code,volume_gb,months,price,enabled,transport,description,show_description)", source)

    def test_native_panel_plan_mapping_can_be_edited_from_telegram(self):
        source = Path("app/main.py").read_text(encoding="utf-8")
        self.assertIn("admin:nativepanelmap:{row_id}", source)
        self.assertIn("if action.startswith('nativepanelmap:'):", source)
        self.assertIn("@dp.message(Flow.native_panel_map)", source)
        self.assertIn("update_native_panel_plan_map", source)

    def test_vpnui_panel_registry_is_reachable_and_operable_from_admin_menu(self):
        source = Path("app/main.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        menu_functions = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "admin_home_kb"
        ]
        self.assertEqual(len(menu_functions), 1)
        menu_source = ast.get_source_segment(source, menu_functions[0]) or ""
        self.assertIn("مدیریت چند اتصال VPN-UI", menu_source)
        self.assertIn("admin:vpnui_panels", menu_source)
        self.assertIn("if action=='vpnui_panels':", source)
        self.assertIn("if action.startswith('vpnui_panel:'):", source)
        self.assertIn("if action.startswith('vpnui_paneltoggle:'):", source)
        self.assertIn("if action.startswith('vpnui_paneltest:'):", source)
        self.assertIn("vpnui_panelhelp", source)

    def test_telegram_sales_catalogs_and_trial_support_exact_multi_panel_routes(self):
        source = Path("app/main.py").read_text(encoding="utf-8")
        self.assertIn("admin:svcproto:{pid}:{x.get('id')}:{proto}", source)
        self.assertIn("admin:staticproto:{pid}:{entry.get('id')}:{proto}", source)
        self.assertIn("admin:svcsetinbound:{code}:{pid}:{entry.get('id')}:{proto}", source)
        self.assertIn("admin:plansetinbound:{code}:{pid}:{entry.get('id')}:{proto}", source)
        self.assertIn("trial_vless_panel_id", source)
        self.assertIn("INSERT INTO accounts(telegram_id,username,protocol,inbound_id,panel_identity,credential_enc,email,volume_gb,expiry_ms,status,order_id,panel_id)", source)
        self.assertIn("existing_usernames_for_route", source)

    def test_native_sales_checks_duplicate_usernames_on_the_exact_provider(self):
        source = Path("app/main.py").read_text(encoding="utf-8")
        self.assertIn("await native_user_exists(", source)
        self.assertIn("selected['native_panel_instance_id']", source)
        self.assertIn("native_route['instance_id']", source)
        self.assertIn("این نام کاربری از قبل در همین پنل Native وجود دارد", source)

    def test_pasarguard_telegram_connection_test_checks_read_permissions(self):
        source = Path("app/main.py").read_text(encoding="utf-8")
        self.assertIn("if row['panel_type']=='pasarguard':", source)
        self.assertIn("result=await client.verify_compatibility()", source)
        self.assertIn("result['groups']", source)
        self.assertIn("result['users']", source)

    def test_remnawave_telegram_connection_test_checks_real_api_access(self):
        source = Path("app/main.py").read_text(encoding="utf-8")
        self.assertIn("elif row['panel_type']=='remnawave':", source)
        self.assertIn('await client.request("GET", "/api/users")', source)
        self.assertIn("دسترسی خواندن API کاربران نیز تأیید شد", source)

    def test_customer_account_menu_shows_topup_for_active_unexpired_quota_accounts(self):
        source = Path("app/main.py").read_text(encoding="utf-8")
        handler = source.split("@dp.callback_query(F.data=='account')", 1)[1].split("@dp.callback_query(F.data.startswith('getconfig:'))", 1)[0]
        self.assertIn("topup_eligible=(a['status']=='active' and int(a['volume_gb'] or 0)>0", handler)
        self.assertIn("if topup_eligible:", handler)
        self.assertIn("('➕ افزایش حجم',f'topup:{a[\"id\"]}')", handler)
        self.assertNotIn("used>=quota", handler)
        self.assertNotIn("used>=int(a['volume_gb'])*1024**3", handler)

    def test_customer_topup_preflights_exact_provider_without_exhaustion_gate(self):
        source = Path("app/main.py").read_text(encoding="utf-8")
        helper = source.split("async def _verify_topup_target", 1)[1].split("async def main", 1)[0]
        handler = source.split("@dp.message(Flow.topup_gb)", 1)[1].split("@dp.message(Flow.topup_price)", 1)[0]
        self.assertIn("get_panel_account_link(cfg.database_path,int(account['id']))", helper)
        self.assertIn("build_native_panel_adapter(", helper)
        self.assertIn("native_adapter.get_user(native_link['provider_user_id'])", helper)
        self.assertIn("normalize_native_account_status(native_link['panel_type'],provider_user)", helper)
        self.assertIn("پنل Native مصرف را گزارش نکرد", helper)
        self.assertIn("get_client_record_by_identity", helper)
        self.assertIn("await _verify_topup_target(cfg,pre)", handler)
        self.assertNotIn("حجم اکانت هنوز تمام نشده", handler)

    def test_representative_native_renewal_uses_native_instance_before_xui_catalog(self):
        source = Path("app/main.py").read_text(encoding="utf-8")
        handler = source.split("@dp.callback_query(F.data.startswith('renew:'))", 1)[1].split("@dp.callback_query(F.data.startswith('renewplan:'))", 1)[0]
        self.assertLess(handler.index("if native_link and a['representative_id'] is not None:"), handler.index("elif native_link:"))
        self.assertLess(handler.index("elif native_link:"), handler.index("elif a['representative_id'] is not None:"))
        self.assertIn("p.get('native_panel_instance_id')", handler)
        self.assertIn("renewrepplan:{aid}:{p['id']}", handler)
        self.assertIn("route['instance_id']==native_link['panel_instance_id']", handler)
        self.assertIn("renewplan:{aid}:{p['code']}", handler)

    def test_native_renewal_and_topup_checkout_offer_configured_online_gateways(self):
        source = Path("app/main.py").read_text(encoding="utf-8")
        self.assertIn("reppay:gateway:{oid}:{provider}", source)
        self.assertIn("paygateway:{oid}:{provider}", source)
        self.assertIn("owner_type='representative' AND owner_id=? AND enabled=1", source)
        self.assertIn("owner_type='manager' AND owner_id=0 AND enabled=1", source)
        self.assertIn("پرداخت آنلاین · {gateway_labels.get(provider,provider)}", source)

    def test_native_panel_callback_handler_exists(self):
        source = Path("app/main.py").read_text(encoding="utf-8")
        self.assertIn("if action=='nativepanels':", source)
        self.assertIn("if action.startswith('nativepanel:'):", source)
        self.assertIn("if action.startswith('nativepaneltoggle:'):", source)
        self.assertIn("if action.startswith('nativepaneltest:'):", source)


if __name__ == "__main__":
    unittest.main()
