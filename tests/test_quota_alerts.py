import os
import tempfile
import unittest
from unittest.mock import patch
from app.db import connect, init_db
from app.quota_alerts import run_quota_alert_cycle
from app.panel_accounts import bind_panel_account

class FakePanel:
    async def get_client_traffic(self, identity):
        return {"up": 5 * 1024**3, "down": 5 * 1024**3}
    async def close(self):
        pass

class TestQuotaAlerts(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        fd,self.path=tempfile.mkstemp(suffix=".sqlite3"); os.close(fd)
        await init_db(self.path,[])
        async with connect(self.path) as db:
            await db.execute("""INSERT INTO accounts
              (telegram_id,username,protocol,inbound_id,panel_identity,credential_enc,email,
               volume_gb,expiry_ms,status,order_id)
              VALUES(77,'quota-user','vless',3,'client-id','enc','quota-user',10,9999999999999,'active',1)""")
            await db.commit()

    async def asyncTearDown(self):
        os.unlink(self.path)

    async def test_thresholds_are_sent_once_per_quota_cycle(self):
        sent=[]
        async def sender(uid,message,account_id,threshold):
            sent.append((uid,account_id,threshold,message))
        first=await run_quota_alert_cycle(self.path,lambda account:FakePanel(),sender,(80,95,100))
        second=await run_quota_alert_cycle(self.path,lambda account:FakePanel(),sender,(80,95,100))
        self.assertEqual(first["sent"],3)
        self.assertEqual(second["sent"],0)
        self.assertEqual([x[2] for x in sent],[80,95,100])
        self.assertTrue(all(x[0]==77 and x[1]==1 for x in sent))

    async def test_native_account_quota_uses_exact_linked_provider_usage(self):
        await bind_panel_account(
            self.path, account_id=1, panel_type="marzban",
            panel_instance_id="native-east", provider_user_id="provider-77",
            provider_username="quota-user",
        )
        provider_ids=[]
        class NativeAdapter:
            async def get_user(self, provider_user_id):
                provider_ids.append(provider_user_id)
                return {"username": "quota-user"}
        class NativeClient:
            async def close(self):
                pass
        client=NativeClient()
        adapter=NativeAdapter()
        sent=[]
        async def sender(uid,message,account_id,threshold):
            sent.append(threshold)
        with patch("app.native_panels.build_native_panel_adapter",
                   return_value=(None,client,adapter)) as build, \\
             patch("app.panel_status.normalize_native_account_status",
                   return_value={"used_bytes":10*1024**3}):
            result=await run_quota_alert_cycle(
                self.path,lambda account: (_ for _ in ()).throw(AssertionError("X-UI fallback used")),
                sender,(80,95,100),encryption_key="test-key",
            )
        build.assert_called_once_with(self.path,"test-key","native-east")
        self.assertEqual(provider_ids,["provider-77"])
        self.assertEqual(result["sent"],3)
        self.assertEqual(sent,[80,95,100])

    async def test_failed_delivery_can_retry(self):
        calls=0
        async def fail_once(uid,message,account_id,threshold):
            nonlocal calls
            calls+=1
            if calls==1: raise RuntimeError("temporary")
        first=await run_quota_alert_cycle(self.path,lambda account:FakePanel(),fail_once,(80,))
        async def succeed(*args): pass
        second=await run_quota_alert_cycle(self.path,lambda account:FakePanel(),succeed,(80,))
        self.assertEqual(first["failed"],1)
        self.assertEqual(second["sent"],1)

if __name__=="__main__":
    unittest.main()
