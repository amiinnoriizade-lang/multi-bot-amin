import os
import tempfile
import unittest

from cryptography.fernet import Fernet

from app.native_panels import (
    build_native_panel_adapter, get_native_panel_instance, list_native_panel_instances,
    resolve_native_plan, resolve_catalog_native_plan, save_native_panel_instance,
    set_native_panel_instance_enabled, update_native_panel_plan_map,
)


class TestNativePanelRegistry(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".sqlite3")
        os.close(fd)
        self.key = Fernet.generate_key().decode()
        self.plan = {
            "native-vless": {
                "protocol": "vless", "group_ids": [4],
                "proxy_settings": {"vless": {}},
            }
        }

    def tearDown(self):
        os.unlink(self.path)

    def save(self, instance_id="pg-east", name="PasarGuard East", plan=None):
        return save_native_panel_instance(
            self.path, self.key, instance_id=instance_id, name=name,
            panel_type="pasarguard", base_url=f"https://{instance_id}.example",
            username="api-user", password="do-not-store-plain",
            plan_map=plan or self.plan,
        )

    def test_password_is_encrypted_and_not_returned_by_listing(self):
        row_id = self.save()
        row = list_native_panel_instances(self.path)[0]
        self.assertEqual(row["id"], row_id)
        self.assertNotIn("password", row)
        self.assertNotIn("do-not-store-plain", str(row))
        full = get_native_panel_instance(self.path, self.key, "pg-east", include_secret=True)
        self.assertEqual(full["password"], "do-not-store-plain")

    def test_pasarguard_api_key_is_encrypted_and_plan_map_update_keeps_it(self):
        row_id = save_native_panel_instance(
            self.path, self.key, instance_id="pg-key-east", name="PasarGuard API Key",
            panel_type="pasarguard", base_url="https://pg-key.example",
            username="", password="", auth_mode="api_key",
            api_key="pg_key_super_secret", plan_map=self.plan,
        )
        listed = list_native_panel_instances(self.path)[0]
        self.assertEqual(listed["id"], row_id)
        self.assertEqual(listed["auth_mode"], "api_key")
        self.assertNotIn("pg_key_super_secret", str(listed))
        full = get_native_panel_instance(
            self.path, self.key, "pg-key-east", include_secret=True)
        self.assertEqual(full["api_key"], "pg_key_super_secret")
        self.assertEqual(full["password"], "")
        self.assertTrue(update_native_panel_plan_map(
            self.path, self.key, "pg-key-east", self.plan))
        full_after = get_native_panel_instance(
            self.path, self.key, "pg-key-east", include_secret=True)
        self.assertEqual(full_after["api_key"], "pg_key_super_secret")

    def test_plan_routes_to_exact_instance(self):
        self.save()
        row = resolve_native_plan(self.path, self.key, "native-vless", "vless")
        self.assertEqual(row["instance_id"], "pg-east")
        self.assertEqual(row["base_url"], "https://pg-east.example")

    def test_duplicate_plan_mapping_fails_closed(self):
        self.save()
        self.save("pg-west", "PasarGuard West")
        with self.assertRaisesRegex(ValueError, "more than one"):
            resolve_native_plan(self.path, self.key, "native-vless", "vless")

    def test_duplicate_provider_mapping_resolves_when_instance_is_explicit(self):
        self.save()
        self.save("pg-west", "PasarGuard West")
        resolved = resolve_native_plan(
            self.path, self.key, "native-vless", "vless", instance_id="pg-west"
        )
        self.assertEqual(resolved["instance_id"], "pg-west")

    def test_catalog_plan_uses_stored_native_instance_and_provider_code(self):
        self.save()
        self.save("pg-west", "PasarGuard West")
        plan = {
            "code": "west-vless-store",
            "protocol": "vless",
            "native_panel_instance_id": "pg-west",
            "native_plan_code": "native-vless",
        }
        resolved = resolve_catalog_native_plan(self.path, self.key, plan)
        self.assertEqual(resolved["instance_id"], "pg-west")

    def test_catalog_plan_never_falls_back_when_exact_native_instance_is_disabled(self):
        self.save()
        self.assertTrue(set_native_panel_instance_enabled(self.path, "pg-east", False))
        plan = {
            "code": "east-vless-store",
            "protocol": "vless",
            "native_panel_instance_id": "pg-east",
            "native_plan_code": "native-vless",
        }
        with self.assertRaisesRegex(ValueError, "refusing fallback"):
            resolve_catalog_native_plan(self.path, self.key, plan)


    def test_protocol_mismatch_fails_closed(self):
        self.save()
        with self.assertRaisesRegex(ValueError, "protocol"):
            resolve_native_plan(self.path, self.key, "native-vless", "vmess")

    def test_disable_removes_instance_from_routing(self):
        self.save()
        self.assertTrue(set_native_panel_instance_enabled(self.path, "pg-east", False))
        self.assertIsNone(resolve_native_plan(self.path, self.key, "native-vless", "vless"))
        with self.assertRaisesRegex(ValueError, "disabled"):
            get_native_panel_instance(self.path, self.key, "pg-east", include_secret=True)

    def test_plan_map_can_be_updated_without_changing_api_credentials(self):
        self.save()
        changed = {
            "native-vless-20g": {
                "protocol": "vless", "group_ids": [7],
                "proxy_settings": {"vless": {}},
            }
        }
        self.assertTrue(update_native_panel_plan_map(
            self.path, self.key, "pg-east", changed))
        row = get_native_panel_instance(
            self.path, self.key, "pg-east", include_secret=True)
        self.assertEqual(row["plan_map"], changed)
        self.assertEqual(row["password"], "do-not-store-plain")
        self.assertNotIn("do-not-store-plain", str(list_native_panel_instances(self.path)))

    def test_native_renewal_requires_plan_from_same_native_instance(self):
        import asyncio
        from app.db import add_renewal_order, connect, init_db

        async def go():
            await init_db(self.path, [{
                "code": "native-renew", "protocol": "vless",
                "volume_gb": 5, "months": 1, "price": 100,
            }])
            self.save("pg-east", "PasarGuard East", {
                "native-renew": {
                    "protocol": "vless", "group_ids": [4],
                    "proxy_settings": {"vless": {}},
                }
            })
            self.save("pg-west", "PasarGuard West", {
                "other-native": {
                    "protocol": "vless", "group_ids": [5],
                    "proxy_settings": {"vless": {}},
                }
            })
            async with connect(self.path) as db:
                cur = await db.execute("""
                    INSERT INTO accounts
                    (telegram_id,username,protocol,inbound_id,panel_identity,credential_enc,email,
                     volume_gb,expiry_ms,status)
                    VALUES(50,'native-user','vless',0,'provider-id','enc','native-user@example.invalid',
                           5,9999999999999,'active')
                """)
                account_id = int(cur.lastrowid)
                await db.execute("""
                    INSERT INTO panel_account_links
                    (account_id,panel_type,panel_instance_id,provider_user_id,provider_username,
                     subscription_url,group_ids_json,metadata_json)
                    VALUES(?,'pasarguard','pg-east','provider-id','native-user','','[]','{}')
                """, (account_id,))
                await db.commit()
            order_id, _ = await add_renewal_order(
                self.path, 50, account_id, "native-renew", self.key)
            self.assertGreater(order_id, 0)
            async with connect(self.path) as db:
                await db.execute(
                    "INSERT INTO plans(code,protocol,inbound_id,volume_gb,months,price,enabled,transport) VALUES('wrong-native','vless',0,5,1,100,1,'udp')"
                )
                await db.execute(
                    "INSERT INTO native_panel_instances(instance_id,name,panel_type,base_url,username,password_enc,verify_tls,enabled,plan_map_json,settings_json) VALUES('pg-other','Other','pasarguard','https://other.example','api',? ,1,1,'{}','{}')",
                    (__import__('app.security',fromlist=['SecretBox']).SecretBox(self.key).enc("secret"),)
                )
                await db.commit()
            with self.assertRaisesRegex(ValueError, "اتصال Native حساب نیست"):
                await add_renewal_order(
                    self.path, 50, account_id, "wrong-native", self.key)

    def test_unimplemented_driver_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "not implemented"):
            save_native_panel_instance(
                self.path, self.key, instance_id="marzban-a", name="Marzban",
                panel_type="hiddify", base_url="https://hiddify.example",
                username="api-user", password="secret", plan_map=self.plan,
            )

    def test_marzban_instance_uses_its_own_plan_schema_and_resolves(self):
        plan = {
            "marz-vless": {
                "protocol": "vless",
                "proxies": {"vless": {}},
                "inbounds": {"vless": ["VLESS TCP REALITY"]},
                "data_limit_reset_strategy": "no_reset",
            }
        }
        save_native_panel_instance(
            self.path, self.key, instance_id="marzban-east",
            name="Marzban East", panel_type="marzban",
            base_url="https://marzban.example", username="api-user",
            password="marzban-secret", plan_map=plan,
        )
        resolved = resolve_native_plan(self.path, self.key, "marz-vless", "vless")
        self.assertEqual(resolved["instance_id"], "marzban-east")
        self.assertEqual(resolved["panel_type"], "marzban")
        self.assertEqual(resolved["password"], "marzban-secret")

    def test_marzban_factory_builds_native_adapter_for_exact_instance(self):
        plan = {
            "marz-vless": {
                "protocol": "vless", "proxies": {"vless": {}},
                "inbounds": {"vless": ["VLESS TCP REALITY"]},
            }
        }
        save_native_panel_instance(
            self.path, self.key, instance_id="marzban-factory",
            name="Marzban Factory", panel_type="marzban",
            base_url="https://marzban.example", username="api-user",
            password="secret", plan_map=plan,
        )
        instance, client, adapter = build_native_panel_adapter(
            self.path, self.key, "marzban-factory")
        self.assertEqual(instance["panel_type"], "marzban")
        self.assertEqual(type(client).__name__, "MarzbanClient")
        self.assertEqual(type(adapter).__name__, "MarzbanSalesAdapter")
        import asyncio
        asyncio.run(client.close())

    def test_native_panel_url_rejects_query_and_invalid_port(self):
        for url in ("https://panel.example/path?token=abc", "https://panel.example:bad"):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    save_native_panel_instance(
                        self.path, self.key, instance_id="invalid-url",
                        name="Invalid URL", panel_type="marzban",
                        base_url=url, username="api-user", password="secret",
                        plan_map={"vless": {
                            "protocol": "vless", "proxies": {"vless": {}},
                            "inbounds": {"vless": ["tag"]},
                        }},
                    )

    def test_panel_type_and_endpoint_are_immutable_on_update(self):
        row_id = self.save()
        marzban_plan = {
            "marz-vless": {
                "protocol": "vless", "proxies": {"vless": {}},
                "inbounds": {"vless": ["VLESS TCP REALITY"]},
            }
        }
        cases = (
            ("marzban", "https://pg-east.example", marzban_plan),
            ("pasarguard", "https://replacement.example", self.plan),
        )
        for panel_type, base_url, plan in cases:
            with self.subTest(panel_type=panel_type, base_url=base_url):
                with self.assertRaisesRegex(ValueError, "type and endpoint are immutable"):
                    save_native_panel_instance(
                        self.path, self.key, panel_row_id=row_id,
                        instance_id="pg-east", name="Changed",
                        panel_type=panel_type, base_url=base_url,
                        username="api-user", password="new-secret",
                        plan_map=plan,
                    )

    def test_instance_id_is_immutable_on_update(self):
        row_id = self.save()
        with self.assertRaisesRegex(ValueError, "immutable"):
            save_native_panel_instance(
                self.path, self.key, panel_row_id=row_id, instance_id="pg-west",
                name="Renamed", panel_type="pasarguard",
                base_url="https://pg-west.example", username="api-user",
                password="secret", plan_map=self.plan,
            )


    def test_native_order_snapshots_exact_instance_and_provider_plan_code(self):
        import asyncio
        from app.db import add_order, connect, init_db

        async def go():
            await init_db(self.path, [])
            self.save("pg-east", "PasarGuard East")
            self.save("pg-west", "PasarGuard West")
            async with connect(self.path) as db:
                await db.execute(
                    """INSERT INTO plans
                    (code,protocol,inbound_id,panel_id,native_panel_instance_id,native_plan_code,
                     volume_gb,months,price,enabled,transport)
                    VALUES('west-store','vless',0,NULL,'pg-west','native-vless',10,1,100,1,'udp')"""
                )
                await db.commit()
            order_id, _ = await add_order(
                self.path, 7001, "west-store", "native-west-user", 0
            )
            async with connect(self.path) as db:
                row = await (await db.execute(
                    "SELECT native_panel_instance_id,native_plan_code FROM orders WHERE id=?",
                    (order_id,),
                )).fetchone()
            self.assertEqual(row["native_panel_instance_id"], "pg-west")
            self.assertEqual(row["native_plan_code"], "native-vless")

        asyncio.run(go())


    def test_assignment_requires_active_rep_and_enabled_instance_but_can_be_revoked_after_disable(self):
        import sqlite3
        from app.native_panels import (
            assign_native_panel_instance_to_representative,
            unassign_native_panel_instance_from_representative,
        )
        with sqlite3.connect(self.path) as conn:
            conn.execute("""CREATE TABLE representatives(
                id INTEGER PRIMARY KEY, active INTEGER NOT NULL DEFAULT 1)""")
            conn.executemany("INSERT INTO representatives(id,active) VALUES(?,?)",
                             [(31,1),(32,0)])
        self.save("pg-managed", "Managed panel")
        with self.assertRaisesRegex(ValueError, "missing or inactive"):
            assign_native_panel_instance_to_representative(self.path,32,"pg-managed")
        self.assertTrue(assign_native_panel_instance_to_representative(
            self.path,31,"pg-managed"))
        self.assertTrue(set_native_panel_instance_enabled(
            self.path,"pg-managed",False))
        self.assertTrue(unassign_native_panel_instance_from_representative(
            self.path,31,"pg-managed"))
        with self.assertRaisesRegex(ValueError, "missing or disabled"):
            assign_native_panel_instance_to_representative(
                self.path,31,"pg-managed")

    def test_native_instance_assignment_is_scoped_to_representative(self):
        import sqlite3
        from app.native_panels import (
            assign_native_panel_instance_to_representative,
            list_representative_native_panel_instances,
            list_representative_native_plan_choices,
            representative_owns_native_panel_instance,
            unassign_native_panel_instance_from_representative,
        )
        with sqlite3.connect(self.path) as conn:
            conn.execute("""CREATE TABLE representatives(
                id INTEGER PRIMARY KEY, active INTEGER NOT NULL DEFAULT 1)""")
            conn.executemany("INSERT INTO representatives(id,active) VALUES(?,1)", [(10,), (20,)])
        self.save("pg-assigned", "Assigned panel")
        self.assertTrue(assign_native_panel_instance_to_representative(
            self.path, 10, "pg-assigned"))
        self.assertFalse(assign_native_panel_instance_to_representative(
            self.path, 10, "pg-assigned"))
        self.assertTrue(representative_owns_native_panel_instance(
            self.path, 10, "pg-assigned"))
        self.assertFalse(representative_owns_native_panel_instance(
            self.path, 20, "pg-assigned"))
        rows = list_representative_native_panel_instances(self.path, 10)
        self.assertEqual([row["instance_id"] for row in rows], ["pg-assigned"])
        self.assertNotIn("password", rows[0])
        choices = list_representative_native_plan_choices(self.path, 10)
        self.assertEqual(choices, [{
            "instance_id":"pg-assigned","instance_name":"Assigned panel",
            "panel_type":"pasarguard","provider_code":"native-vless","protocol":"vless",
        }])
        self.assertTrue(unassign_native_panel_instance_from_representative(
            self.path, 10, "pg-assigned"))
        self.assertFalse(representative_owns_native_panel_instance(
            self.path, 10, "pg-assigned"))



if __name__ == "__main__":
    unittest.main()
