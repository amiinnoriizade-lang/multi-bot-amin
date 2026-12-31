"""One-off, fail-closed recovery for legacy Sanaei top-up order #7.

Run only on the original test host after updating to the commit containing this
script. It accepts exactly the known account/order route and never retries an
unknown remote state. Re-running after a completed remote write reconciles
15 GB locally without adding quota again.
"""
import asyncio
import time

from app.config import load_config
from app.db import connect, finish_topup, mark_order_unknown
from app.panels.factory import create_panel_client

ORDER_ID = 7
ACCOUNT_ID = 1
USERNAME = "xxffs"
INBOUND_ID = 1
IDENTITY = "3d858409-bbd7-49cb-bbc0-a354caccbc96"
PANEL_ID = 0
TOPUP_GB = 5
OLD_GB = 10
NEW_GB = 15
EXPECTED_EXPIRY_MS = 1801389854338
GIB = 1024 ** 3


async def read_local_state(db_path):
    async with connect(db_path) as db:
        order = await (await db.execute(
            "SELECT * FROM orders WHERE id=?", (ORDER_ID,)
        )).fetchone()
        account = await (await db.execute(
            "SELECT * FROM accounts WHERE id=?", (ACCOUNT_ID,)
        )).fetchone()
        payment = await (await db.execute(
            "SELECT status, amount FROM payment_reconciliations WHERE order_id=?",
            (ORDER_ID,),
        )).fetchone()
    if not order or not account or not payment:
        raise RuntimeError("Order, target account, or payment reconciliation is missing.")
    if order["status"] not in ("provisioning_unknown", "processing"):
        raise RuntimeError(f"Unexpected order status: {order['status']!r}")
    if order["order_type"] != "topup" or int(order["topup_gb"] or 0) != TOPUP_GB:
        raise RuntimeError("Order type or top-up amount differs from the approved recovery scope.")
    if int(order["renewal_account_id"] or 0) != ACCOUNT_ID:
        raise RuntimeError("Order does not target the expected account.")
    if int(order["telegram_id"]) != int(account["telegram_id"]):
        raise RuntimeError("Order and account owner do not match.")
    if payment["status"] != "matched":
        raise RuntimeError("Payment is not reconciled as matched.")
    expected_account = {
        "username": USERNAME,
        "protocol": "vless",
        "inbound_id": INBOUND_ID,
        "panel_identity": IDENTITY,
        "panel_id": PANEL_ID,
        "volume_gb": OLD_GB,
        "expiry_ms": EXPECTED_EXPIRY_MS,
        "status": "active",
        "representative_id": None,
    }
    for key, expected in expected_account.items():
        if account[key] != expected:
            raise RuntimeError(
                f"Account field {key!r} mismatch: {account[key]!r} != {expected!r}"
            )
    return dict(order), dict(account)


async def claim_recovery(db_path):
    async with connect(db_path) as db:
        await db.execute("BEGIN IMMEDIATE")
        row = await (await db.execute(
            "SELECT status FROM orders WHERE id=?", (ORDER_ID,)
        )).fetchone()
        if not row or row["status"] != "provisioning_unknown":
            await db.rollback()
            raise RuntimeError(
                "Recovery claim refused: order is no longer provisioning_unknown."
            )
        cur = await db.execute(
            """UPDATE orders SET status='processing', updated_at=CURRENT_TIMESTAMP
               WHERE id=? AND status='provisioning_unknown'""",
            (ORDER_ID,),
        )
        if cur.rowcount != 1:
            await db.rollback()
            raise RuntimeError("Could not atomically claim the recovery.")
        await db.commit()


async def main():
    cfg = load_config()
    if cfg.dry_run:
        raise RuntimeError("DRY_RUN is enabled; refusing recovery.")
    order, account = await read_local_state(cfg.database_path)
    panel = create_panel_client(cfg)
    claimed = False
    remote_write_started = False
    try:
        if type(panel).__name__ != "SanaeiClient":
            raise RuntimeError(f"Expected SanaeiClient, got {type(panel).__name__}.")
        client, inbound_ids = await panel.get_client_record_by_identity(
            INBOUND_ID, IDENTITY
        )
        if int(INBOUND_ID) not in {int(x) for x in inbound_ids}:
            raise RuntimeError("Remote client is not attached to the expected Inbound.")
        if str(client.get("email") or "").strip() != USERNAME:
            raise RuntimeError("Remote email does not match the target username.")
        if int(client.get("expiryTime") or 0) != EXPECTED_EXPIRY_MS:
            raise RuntimeError("Remote expiry differs from the recorded account expiry.")
        if client.get("enable") is not True:
            raise RuntimeError("Remote account is not enabled.")
        current_total = int(client.get("totalGB") or 0)
        if current_total not in (OLD_GB * GIB, NEW_GB * GIB):
            raise RuntimeError(
                f"Remote quota is {current_total / GIB:g} GB; expected exactly 10 or 15 GB."
            )

        before = await panel.get_client_traffic(IDENTITY)
        before_up = int(before.get("up") or 0)
        before_down = int(before.get("down") or 0)
        await claim_recovery(cfg.database_path)
        claimed = True

        if current_total == OLD_GB * GIB:
            new_client = dict(client)
            new_client["totalGB"] = NEW_GB * GIB
            remote_write_started = True
            await panel.update_client(INBOUND_ID, IDENTITY, new_client)

        saved, saved_inbounds = await panel.get_client_record_by_identity(
            INBOUND_ID, IDENTITY
        )
        after = await panel.get_client_traffic(IDENTITY)
        after_up = int(after.get("up") or 0)
        after_down = int(after.get("down") or 0)

        if int(INBOUND_ID) not in {int(x) for x in saved_inbounds}:
            raise RuntimeError("Post-write Inbound verification failed.")
        if int(saved.get("totalGB") or 0) != NEW_GB * GIB:
            raise RuntimeError("Post-write quota is not exactly 15 GB.")
        if int(saved.get("expiryTime") or 0) != EXPECTED_EXPIRY_MS:
            raise RuntimeError("Expiry changed; refusing local finalization.")
        if saved.get("enable") is not True:
            raise RuntimeError("Remote account became disabled.")
        if after_up < before_up or after_down < before_down:
            raise RuntimeError("Traffic counters decreased; possible reset detected.")

        await finish_topup(cfg.database_path, ORDER_ID, ACCOUNT_ID, TOPUP_GB)
        async with connect(cfg.database_path) as db:
            final_account = await (await db.execute(
                "SELECT volume_gb, expiry_ms, status FROM accounts WHERE id=?",
                (ACCOUNT_ID,),
            )).fetchone()
            final_order = await (await db.execute(
                "SELECT status FROM orders WHERE id=?", (ORDER_ID,)
            )).fetchone()
        if (not final_account or int(final_account["volume_gb"]) != NEW_GB
                or int(final_account["expiry_ms"]) != EXPECTED_EXPIRY_MS
                or final_account["status"] != "active"
                or not final_order or final_order["status"] != "paid"):
            raise RuntimeError("Remote was verified, but local final-state verification failed.")
        print("RECOVERY SUCCESS")
        print("Order #7: paid")
        print("Account xxffs: 15 GB")
        print(f"Expiry preserved: {EXPECTED_EXPIRY_MS}")
        print(f"Traffic counters: up {before_up}->{after_up}; down {before_down}->{after_down}")
        print("Remote quota was already 15 GB; no second quota increment was sent."
              if current_total == NEW_GB * GIB
              else "Exactly one 5 GB quota increment was sent and verified.")
    except Exception as exc:
        if claimed:
            await mark_order_unknown(cfg.database_path, ORDER_ID, str(exc))
        print("RECOVERY STOPPED:", str(exc))
        if remote_write_started:
            print("A remote write was attempted. Order remains locked for read-only reconciliation.")
        raise
    finally:
        await panel.close()


if __name__ == "__main__":
    asyncio.run(main())
