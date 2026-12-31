import asyncio
import logging
import uuid
from html import escape
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BufferedInputFile

from .config import load_config
from .db import (
    claim_order, connect, finish_order, finish_renewal, finish_topup, get_order,
    mark_order_unknown, release_order_for_retry,
)
from .panel_accounts import (
    begin_panel_operation, finish_panel_operation, get_panel_account_link,
)
from .security import SecretBox
from .native_panels import build_native_panel_adapter, get_native_panel_instance, resolve_native_plan
from .panels.pasarguard import PasarGuardClient
from .pasarguard_sales import PasarGuardSalesAdapter, load_pasarguard_plan_map, order_uses_pasarguard as order_uses_pasarguard_route
from .representative_bots import representative_bot_for
from .service import (
    create_panel_account, render_connection, renew_panel_account, topup_panel_account,
    validate_openvpn_transport, get_connection_details,
)
from .protocols import IDENTITY_FIELD
from .vpnui import VPNUIClient
from .representative_panel import panel_for_representative




def _adapter_for_native_link(cfg, link):
    """Prefer the exact registry instance; retain explicit legacy env fallback."""
    instance_id = str(link["panel_instance_id"])
    instance = get_native_panel_instance(
        cfg.database_path, cfg.encryption_key, instance_id, include_secret=False
    )
    if instance is not None:
        return build_native_panel_adapter(
            cfg.database_path, cfg.encryption_key, instance_id
        )
    if (str(link.get("panel_type", "")).lower() == "pasarguard"
            and cfg.pasarguard_enabled and instance_id == cfg.pasarguard_instance_id):
        client = PasarGuardClient(
            cfg.pasarguard_base_url, cfg.pasarguard_username,
            cfg.pasarguard_password, verify_tls=True
        )
        adapter = PasarGuardSalesAdapter(
            client, load_pasarguard_plan_map(cfg.pasarguard_plan_map_json)
        )
        return None, client, adapter
    raise ValueError(
        f"Recorded native panel instance {instance_id!r} is unavailable; "
        "refusing to use credentials for a different panel."
    )

def _reject_duplicate_legacy_native_mapping(order, cfg, legacy_adapter, native_route):
    """Fail closed if a plan is assigned to both a registry instance and legacy PasarGuard."""
    keys = set(order.keys()) if hasattr(order, "keys") else set(order)
    provider_code = (
        order["native_plan_code"]
        if "native_plan_code" in keys and order["native_plan_code"]
        else order["plan_code"]
    )
    if (native_route is not None and cfg.pasarguard_enabled
            and legacy_adapter is not None
            and str(provider_code) in legacy_adapter.plan_map):
        raise ValueError(
            f"Plan {provider_code} is mapped to both a native registry instance "
            "and the legacy PasarGuard connection; remove one mapping before approval."
        )


def _uses_legacy_pasarguard_order(order, cfg, adapter):
    """Only explicitly mapped legacy PasarGuard plans may use global credentials."""
    return bool(cfg.pasarguard_enabled and order_uses_pasarguard_route(order, adapter))


async def _approve_order_async(order_id):
    cfg = load_config()
    box = SecretBox(cfg.encryption_key)
    panel = VPNUIClient(cfg.panel_base_url, cfg.panel_username,
                        cfg.panel_password, cfg.verify_tls, cfg.dry_run)
    bot = Bot(cfg.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    pg_client = None
    pg_adapter = None
    if cfg.pasarguard_enabled:
        pg_client = PasarGuardClient(cfg.pasarguard_base_url, cfg.pasarguard_username,
                                     cfg.pasarguard_password, verify_tls=True)
        pg_adapter = PasarGuardSalesAdapter(pg_client, load_pasarguard_plan_map(cfg.pasarguard_plan_map_json))
    try:
        if cfg.dry_run:
            raise RuntimeError("ساخت واقعی به دلیل DRY_RUN متوقف شد.")
        order = await get_order(cfg.database_path, order_id)
        if not order:
            raise ValueError("سفارش پیدا نشد.")
        native_instance_id = None
        native_panel_type = None
        node_agent_instance_id = None
        native_route = None
        if not order["renewal_account_id"]:
            if str(order["native_plan_code"] or "") == "__node_agent_wireguard__":
                node_agent_instance_id = str(order["native_panel_instance_id"] or "").strip()
                from .node_registry import get_node_agent
                node = get_node_agent(cfg.database_path, cfg.encryption_key, node_agent_instance_id)
                if "wireguard" not in {str(x).lower() for x in node.get("protocols", [])}:
                    raise ValueError("Selected Node Agent is not registered for WireGuard.")
                if str(order["protocol"]).lower() not in {"wg-c", "wireguard"}:
                    raise ValueError("Node Agent plan protocol must be WireGuard.")
                if order["representative_id"] is not None:
                    raise ValueError("Node Agent sales are not yet assigned to representative-owned nodes.")
            else:
                from .native_panels import resolve_catalog_native_plan
                native_route = resolve_catalog_native_plan(
                    cfg.database_path, cfg.encryption_key, order)
            if not node_agent_instance_id:
                _reject_duplicate_legacy_native_mapping(order, cfg, pg_adapter, native_route)
            if native_route is not None:
                native_instance_id = native_route["instance_id"]
                native_panel_type = native_route["panel_type"]
                if pg_client is not None:
                    await pg_client.close()
                _, pg_client, pg_adapter = build_native_panel_adapter(
                    cfg.database_path, cfg.encryption_key, native_instance_id)
        legacy_pasarguard_route = bool(
            native_instance_id is None and not node_agent_instance_id
            and _uses_legacy_pasarguard_order(order, cfg, pg_adapter)
        )
        if order["representative_id"] is not None:
            if native_instance_id:
                from .native_panels import representative_owns_native_panel_instance
                if not representative_owns_native_panel_instance(
                    cfg.database_path, int(order["representative_id"]), native_instance_id
                ):
                    raise ValueError("اتصال Native سفارش به این نماینده تخصیص داده نشده یا غیرفعال است؛ هیچ تغییری در پنل انجام نشد.")
            elif legacy_pasarguard_route:
                raise ValueError("فروش Native نماینده فقط از اتصال Native اختصاص‌یافته و دارای شناسه دقیق مجاز است؛ مسیر قدیمی رد شد.")
        if order["representative_id"] is not None:
            dedicated_bot = representative_bot_for(cfg.database_path, cfg.encryption_key, int(order["representative_id"]))
            if dedicated_bot is not None:
                await bot.session.close()
                bot = dedicated_bot
        # Renewals always return to the exact source panel recorded on the account.
        source_native_link = None
        if order["renewal_account_id"]:
            async with connect(cfg.database_path) as db:
                source_account = await (await db.execute(
                    "SELECT * FROM accounts WHERE id=? AND telegram_id=?",
                    (order["renewal_account_id"], order["telegram_id"])
                )).fetchone()
            if not source_account:
                raise ValueError("حساب مقصد تمدید پیدا نشد.")
            source_native_link = await get_panel_account_link(cfg.database_path, int(source_account["id"]))
            if source_native_link and str(source_native_link.get("panel_type","")).lower() != "node_agent":
                if pg_client is not None:
                    await pg_client.close()
                _, pg_client, pg_adapter = _adapter_for_native_link(
                    cfg, source_native_link)
            elif source_account["representative_id"] is None:
                from .multi_vpnui import panel_client
                await panel.close()
                if source_account["panel_id"] is None:
                    from .panel_routing import resolve_vpnui_panel_id
                    resolved_panel_id = resolve_vpnui_panel_id(
                        cfg.database_path, int(source_account["inbound_id"]))
                    panel = panel_client(cfg, panel_id=resolved_panel_id)
                    async with connect(cfg.database_path) as db:
                        await db.execute(
                            "UPDATE accounts SET panel_id=? WHERE id=? AND panel_id IS NULL",
                            (resolved_panel_id, int(source_account["id"])))
                        await db.commit()
                else:
                    panel = panel_client(cfg, panel_id=int(source_account["panel_id"]))
            order_panel_id = (resolved_panel_id if not source_native_link and
                              source_account["representative_id"] is None and
                              source_account["panel_id"] is None else source_account["panel_id"])
        else:
            if native_instance_id or node_agent_instance_id or legacy_pasarguard_route or order["representative_id"] is not None:
                order_panel_id = None
            else:
                from .multi_vpnui import panel_client
                await panel.close()
                if order["panel_id"] is None:
                    from .panel_routing import resolve_vpnui_panel_id
                    order_panel_id = resolve_vpnui_panel_id(
                        cfg.database_path, int(order["inbound_id"]))
                    panel = panel_client(cfg, panel_id=order_panel_id)
                else:
                    order_panel_id = int(order["panel_id"])
                    panel = panel_client(cfg, panel_id=order_panel_id)
            # Persist the exact source identity, including 0 for the legacy default.
            # This prevents future registry changes from silently rerouting old accounts.
            if (not native_instance_id and not node_agent_instance_id and not legacy_pasarguard_route
                    and order["representative_id"] is None and order["panel_id"] is None):
                async with connect(cfg.database_path) as db:
                    await db.execute(
                        "UPDATE orders SET panel_id=? WHERE id=? AND panel_id IS NULL",
                        (order_panel_id, int(order_id)))
                    await db.commit()
        if order["representative_id"] is not None and not native_instance_id and not legacy_pasarguard_route:
            await panel.close()
            panel = panel_for_representative(cfg, int(order["representative_id"]))
            await panel.reseller_balance()
        async with connect(cfg.database_path) as db:
            crypto_payment = await (await db.execute(
                "SELECT status FROM representative_crypto_payments WHERE order_id=?",
                (int(order_id),),
            )).fetchone()
        if crypto_payment and crypto_payment["status"] != "verified":
            raise ValueError("پرداخت رمزارزی هنوز تأیید زنجیره‌ای معتبر ندارد.")
        if not await claim_order(cfg.database_path, order_id):
            raise ValueError("این سفارش قبلاً بررسی شده یا در وضعیت بررسی نیست.")
        order = await get_order(cfg.database_path, order_id)
        if not order:
            raise ValueError("سفارش پیدا نشد.")
        write_started = False
        profile = None
        filename = None
        file_content = None
        existing = None
        made = None
        native_operation_id = None
        delivery_note = ""
        try:
            if order["renewal_account_id"]:
                async with connect(cfg.database_path) as db:
                    existing = await (await db.execute(
                        "SELECT * FROM accounts WHERE id=? AND telegram_id=?",
                        (order["renewal_account_id"], order["telegram_id"])
                    )).fetchone()
                if not existing:
                    raise ValueError("حساب مقصد تمدید پیدا نشد.")
                if source_native_link and str(source_native_link.get("panel_type","")).lower() == "node_agent":
                    from .node_agent_sales import update_node_agent_account_limits
                    from .service import add_months_ms, gb_bytes
                    from .wireguard import render_wireguard_client_config
                    metadata = source_native_link.get("metadata") or {}
                    if isinstance(metadata, str):
                        import json
                        metadata = json.loads(metadata)
                    if order["order_type"] == "topup":
                        if int(existing["expiry_ms"] or 0) <= int(__import__("time").time()*1000):
                            raise ValueError("افزایش حجم پس از پایان انقضا مجاز نیست؛ ابتدا تمدید کنید.")
                        old_quota = int(metadata.get("quota_bytes") or 0)
                        if old_quota <= 0:
                            raise ValueError("افزایش حجم برای اشتراک نامحدود مجاز نیست.")
                        # Derive the target from the still-unfinalized local account row.
                        # The remote mapping may already contain the target after a prior
                        # attempt reached the node but failed before finish_topup committed.
                        new_quota = gb_bytes(int(existing["volume_gb"] or 0) + int(order["topup_gb"]))
                        expiry = int(existing["expiry_ms"])
                        write_started = True
                        operation_id, verified, config_peer = await update_node_agent_account_limits(
                            cfg, int(existing["id"]), existing, source_native_link,
                            order_id=int(order_id), operation_type="topup",
                            quota_bytes=new_quota, expires_at_ms=expiry, reset_usage=False)
                        native_operation_id = operation_id
                        await finish_topup(
                            cfg.database_path, order_id, existing["id"], order["topup_gb"],
                            panel_operation_id=operation_id)
                        new_volume = int(existing["volume_gb"] or 0) + int(order["topup_gb"])
                        delivery_note = f"\nحجم جدید: {new_volume} GB"
                    else:
                        expiry_base = max(int(existing["expiry_ms"] or 0), int(__import__("time").time()*1000))
                        expiry = add_months_ms(int(order["months"]), from_ms=expiry_base)
                        new_quota = gb_bytes(int(order["volume_gb"])) if int(order["volume_gb"]) else 0
                        write_started = True
                        operation_id, verified, config_peer = await update_node_agent_account_limits(
                            cfg, int(existing["id"]), existing, source_native_link,
                            order_id=int(order_id), operation_type="renewal",
                            quota_bytes=new_quota, expires_at_ms=expiry, reset_usage=True)
                        native_operation_id = operation_id
                        await finish_renewal(
                            cfg.database_path, order_id, existing["id"], expiry,
                            int(order["volume_gb"]), panel_operation_id=operation_id)
                        delivery_note = ""
                    private_key = box.dec(existing["credential_enc"])
                    config_text = render_wireguard_client_config(private_key, config_peer)
                    connection = ""
                    filename = f"{existing['username']}.conf"
                    file_content = config_text.encode("utf-8")
                    credential = private_key
                    transport = "udp"
                    username = existing["username"]
                    profile = None
                elif source_native_link:
                    if order["representative_id"] is not None or existing["representative_id"] is not None:
                        if (order["representative_id"] is None or existing["representative_id"] is None
                                or int(order["representative_id"]) != int(existing["representative_id"])
                                or str(order.get("native_panel_instance_id") or "") != str(source_native_link["panel_instance_id"])):
                            raise ValueError("مالکیت نماینده یا شناسه اتصال Native حساب تمدید با سفارش یکسان نیست؛ عملیات متوقف شد.")
                        from .native_panels import representative_owns_native_panel_instance
                        if not representative_owns_native_panel_instance(
                            cfg.database_path, int(order["representative_id"]),
                            str(source_native_link["panel_instance_id"])
                        ):
                            raise ValueError("اتصال Native حساب به این نماینده تخصیص داده نشده یا غیرفعال است.")
                        if order["order_type"] != "topup":
                            from .native_panels import resolve_native_plan
                            provider_code = str(order.get("native_plan_code") or "").strip()
                            if not provider_code or not resolve_native_plan(
                                cfg.database_path, cfg.encryption_key, provider_code,
                                str(existing["protocol"]),
                                instance_id=str(source_native_link["panel_instance_id"]),
                            ):
                                raise ValueError("کد پلن تمدید در نگاشت همین اتصال Native معتبر نیست؛ هیچ عملیات پنلی انجام نشد.")
                    if order["order_type"] == "topup":
                        op, created = await begin_panel_operation(
                            cfg.database_path, account_id=int(existing["id"]), order_id=int(order_id),
                            operation_type="topup", idempotency_key=f"order:{order_id}:topup",
                            request={"gigabytes": int(order["topup_gb"]),
                                     "panel_type": source_native_link["panel_type"],
                                     "panel_instance_id": source_native_link["panel_instance_id"],
                                     "provider_user_id": source_native_link["provider_user_id"]})
                        if not created:
                            raise RuntimeError("برای این سفارش افزایش حجم، عملیات قبلی ثبت شده است؛ ابتدا نتیجه آن را تطبیق دهید.")
                        native_operation_id = int(op["id"])
                        write_started = True
                        await pg_adapter.add_quota(source_native_link["provider_user_id"], int(order["topup_gb"]))
                        new_volume = int(existing["volume_gb"] or 0) + int(order["topup_gb"])
                        await finish_topup(
                            cfg.database_path, order_id, existing["id"], order["topup_gb"],
                            panel_operation_id=native_operation_id)
                        expiry = int(existing["expiry_ms"] or 0)
                        connection = source_native_link["subscription_url"]
                        delivery_note = f"\\nحجم جدید: {new_volume} GB"
                    else:
                        if int(order["volume_gb"]) != int(existing["volume_gb"]):
                            raise ValueError("در تمدید بومی PasarGuard، تغییر هم‌زمان حجم پلن هنوز پشتیبانی نمی‌شود؛ حجم فعلی را حفظ یا از افزایش حجم جداگانه استفاده کنید.")
                        op, created = await begin_panel_operation(
                            cfg.database_path, account_id=int(existing["id"]), order_id=int(order_id),
                            operation_type="renewal", idempotency_key=f"order:{order_id}:renewal",
                            request={"months": int(order["months"]),
                                     "panel_type": source_native_link["panel_type"],
                                     "panel_instance_id": source_native_link["panel_instance_id"],
                                     "provider_user_id": source_native_link["provider_user_id"]})
                        if not created:
                            raise RuntimeError("برای این سفارش تمدید، عملیات قبلی ثبت شده است؛ ابتدا نتیجه آن را تطبیق دهید.")
                        native_operation_id = int(op["id"])
                        write_started = True
                        updated_user = await pg_adapter.renew(
                            source_native_link["provider_user_id"], int(order["months"]))
                        from datetime import datetime
                        from .native_expiry import native_user_expiry_ms
                        expiry = native_user_expiry_ms(updated_user)
                        connection = source_native_link["subscription_url"]
                        await finish_renewal(
                            cfg.database_path, order_id, existing["id"], expiry,
                            int(order["volume_gb"]), panel_operation_id=native_operation_id)
                        delivery_note = ""
                    profile = None
                    filename = None
                    file_content = None
                    credential = ""
                    transport = existing["transport"]
                    username = existing["username"]
                else:
                    if source_native_link:
                        raise ValueError("نوع پنل این حساب در چرخه تمدید فعلاً پشتیبانی نمی‌شود.")
                    inbound = await panel.get_inbound(existing["inbound_id"])
                    if existing["protocol"] != "openvpn":
                        render_connection(cfg, existing["protocol"], inbound,
                                          existing["username"], "PREFLIGHT")
                    else:
                        validate_openvpn_transport(inbound, existing["transport"])
                        profile = await panel.download_openvpn_profile(
                            existing["inbound_id"], existing["transport"])
                    if order["order_type"] == "topup":
                        # Resolve delivery details before the remote quota write.
                        connection, filename, file_content = await get_connection_details(
                            panel, cfg, existing["protocol"], inbound, existing["username"],
                            box.dec(existing["credential_enc"]), existing["panel_identity"],
                            existing["transport"])
                        write_started = True
                        new_volume = await topup_panel_account(
                            panel, existing, order["topup_gb"])
                        await finish_topup(
                            cfg.database_path, order_id, existing["id"], order["topup_gb"])
                        expiry = int(existing["expiry_ms"] or 0)
                        delivery_note = f"\\nحجم جدید: {new_volume} GB"
                    else:
                        write_started = True
                        expiry = await renew_panel_account(
                            panel, existing, order["months"], order["volume_gb"])
                        connection, filename, file_content = await get_connection_details(
                            panel, cfg, existing["protocol"], inbound, existing["username"],
                            box.dec(existing["credential_enc"]), existing["panel_identity"],
                            existing["transport"])
                        await finish_renewal(
                            cfg.database_path, order_id, existing["id"], expiry,
                            order["volume_gb"])
                        delivery_note = ""
                    credential = box.dec(existing["credential_enc"])
                    transport = existing["transport"]
                    username = existing["username"]
            else:
                if node_agent_instance_id:
                    op, created = await begin_panel_operation(
                        cfg.database_path, order_id=int(order_id), operation_type="create",
                        idempotency_key=f"order:{order_id}:create",
                        request={"panel_type":"node_agent","panel_instance_id":node_agent_instance_id,
                                 "protocol":"wg-c","username":str(order["username"]),
                                 "volume_gb":int(order["volume_gb"]),"months":int(order["months"])})
                    if not created and op["status"] not in {"pending", "unknown"}:
                        raise RuntimeError("عملیات ساخت این سفارش قبلاً نهایی شده است؛ وضعیت سفارش را بررسی کنید.")
                    native_operation_id = int(op["id"])
                    write_started = True
                    from .node_agent_sales import provision_node_agent_order
                    made = await provision_node_agent_order(cfg, order, native_operation_id)
                    connection = ""
                    delivery_note = f"\nحجم: {int(order['volume_gb'])} GB · مدت: {int(order['months'])} ماه"
                    credential = made["credential"]
                    transport = "udp"
                    username = order["username"]
                    inbound = None
                    filename = made["filename"]
                    file_content = made["file_content"]
                elif native_instance_id or legacy_pasarguard_route:
                    if pg_adapter is None:
                        raise RuntimeError("PasarGuard adapter is not configured.")
                    # Local representative plan IDs differ from provider mapping keys.
                    provider_order = dict(order)
                    provider_order["plan_code"] = str(order.get("native_plan_code") or order["plan_code"])
                    pg_adapter.plan_for_order(provider_order)
                    op, created = await begin_panel_operation(
                        cfg.database_path, order_id=int(order_id), operation_type="create",
                        idempotency_key=f"order:{order_id}:create",
                        request={"plan_code": str(order["plan_code"]),
                                 "provider_plan_code": str(order.get("native_plan_code") or order["plan_code"]),
                                 "username": str(order["username"]),
                                 "protocol": str(order["protocol"]), "volume_gb": int(order["volume_gb"]),
                                 "months": int(order["months"]),
                                 "panel_type": native_panel_type or "pasarguard",
                                 "panel_instance_id": native_instance_id or cfg.pasarguard_instance_id})
                    if not created:
                        raise RuntimeError("برای این سفارش عملیات ساخت قبلی وجود دارد؛ ساخت مجدد مجاز نیست و باید ابتدا در PasarGuard تطبیق شود.")
                    native_operation_id = int(op["id"])
                    write_started = True
                    made = await pg_adapter.create_from_order(provider_order)
                    from datetime import datetime
                    from .native_expiry import native_user_expiry_ms
                    expiry_ms = native_user_expiry_ms(made["user"])
                    values = (
                        order["telegram_id"], order["username"], order["protocol"], 0,
                        made["provider_user_id"], box.enc(""),
                        f'{order["username"]}@pasarguard.invalid', order["volume_gb"],
                        expiry_ms, "active", order_id, order["transport"])
                    connection = made["subscription_url"]
                    await finish_order(
                        cfg.database_path, order_id, made["provider_user_id"], values,
                        provider_link={
                            "panel_type": native_panel_type or "pasarguard", "panel_instance_id": native_instance_id or cfg.pasarguard_instance_id,
                            "provider_user_id": made["provider_user_id"],
                            "provider_username": made["provider_username"],
                            "subscription_url": made["subscription_url"],
                            "group_ids": made["group_ids"], "metadata": made["metadata"],
                            "operation_result": {"provider_user_id": made["provider_user_id"],
                                                 "provider_username": made["provider_username"]},
                        },
                        panel_operation_id=native_operation_id)
                    credential = ""
                    transport = order["transport"]
                    username = order["username"]
                    inbound = None
                    filename = None
                    file_content = None
                else:
                    inbound = await panel.get_inbound(order["inbound_id"])
                    if order["protocol"] != "openvpn":
                        render_connection(cfg, order["protocol"], inbound,
                                          order["username"], "PREFLIGHT")
                    else:
                        validate_openvpn_transport(inbound, order["transport"])
                        profile = await panel.download_openvpn_profile(
                            order["inbound_id"], order["transport"])
                    write_started = True
                    made = await create_panel_account(
                        panel, cfg, order["protocol"], order["inbound_id"],
                        order["username"], order["telegram_id"], order["volume_gb"],
                        order["months"], transport=order["transport"], inbound_obj=inbound)
                    connection, filename, file_content = await get_connection_details(
                        panel, cfg, order["protocol"], inbound, order["username"],
                        made["credential"], made["identity"], order["transport"])
                    values = (
                        order["telegram_id"], order["username"], order["protocol"],
                        order["inbound_id"], made["identity"], box.enc(made["credential"]),
                        made["email"], order["volume_gb"], made["expiry_ms"], "active",
                        order_id, order["transport"])
                    await finish_order(cfg.database_path, order_id, made["identity"], values)
                    credential = made["credential"]
                    transport = order["transport"]
                    username = order["username"]
        except Exception as exc:
            if native_operation_id is not None:
                try:
                    await finish_panel_operation(cfg.database_path, native_operation_id,
                                                  status='unknown', error=str(exc))
                except Exception:
                    logging.exception('failed to mark native panel operation unknown: %s', order_id)
            if write_started:
                await mark_order_unknown(cfg.database_path, order_id, str(exc))
                logging.exception("web approval provisioning outcome unknown: order %s", order_id)
                raise RuntimeError(
                    "نتیجه عملیات پنل نامشخص است؛ سفارش قفل شد و نباید دوباره تأیید شود. "
                    "ابتدا وجود حساب را در پنل VPN بررسی کنید.") from exc
            await release_order_for_retry(cfg.database_path, order_id, str(exc))
            raise

        try:
            if file_content is not None:
                await bot.send_document(
                    order["telegram_id"],
                    BufferedInputFile(file_content, filename=filename or f"{username}-config.txt"),
                    caption=(f"پرداخت سفارش #{order_id} تأیید شد.{delivery_note}\n"
                             f"نام کاربری: <code>{username}</code>"))
            else:
                await bot.send_message(
                    order["telegram_id"],
                    f"پرداخت سفارش #{order_id} تأیید شد.{delivery_note}\n{escape(connection)}",
                    disable_web_page_preview=True)
        except Exception:
            logging.exception("VPN account saved but Telegram delivery failed: %s", order_id)
            return "اکانت در پنل ساخته و ثبت شد، اما ارسال تلگرام ناموفق بود. اطلاعات حساب را از بخش اشتراک‌ها بررسی کنید."
        return "پرداخت تأیید شد؛ حجم به اکانت قبلی اضافه شد و تاریخ انقضا تغییر نکرد." if order["order_type"] == "topup" else "پرداخت تأیید شد؛ اکانت VPN ساخته/تمدید و برای مشتری ارسال شد."
    finally:
        await panel.close()
        if pg_client is not None:
            await pg_client.close()
        await bot.session.close()


async def _reject_order_async(order_id):
    cfg = load_config()
    async with connect(cfg.database_path) as db:
        order_owner = await (await db.execute("SELECT representative_id FROM orders WHERE id=?", (int(order_id),))).fetchone()
        star_payment = await (await db.execute(
            "SELECT status FROM telegram_star_payments WHERE order_id=?", (int(order_id),)
        )).fetchone()
        if star_payment and star_payment["status"] == "paid":
            raise ValueError(
                "این سفارش با Telegram Stars پرداخت شده است؛ رد عادی مجاز نیست. "
                "برای استرداد امن، از منوی سفارش‌های ربات و گزینه استرداد Stars استفاده کنید."
            )
        cur = await db.execute(
            "UPDATE orders SET status='rejected',updated_at=CURRENT_TIMESTAMP "
            "WHERE id=? AND status='review'", (order_id,))
        await db.execute(
            "UPDATE promotion_redemptions SET status='released' WHERE order_id=? AND status='reserved'",
            (order_id,))
        await db.execute(
            """UPDATE representative_crypto_payments SET status='rejected',
            updated_at=CURRENT_TIMESTAMP WHERE order_id=? AND status IN ('submitted','verified')""",
            (order_id,))
        await db.execute(
            "UPDATE sales_automation_jobs SET status='cancelled',updated_at=CURRENT_TIMESTAMP "
            "WHERE order_id=? AND status IN ('pending','sending')", (order_id,))
        await db.commit()
    if cur.rowcount != 1:
        raise ValueError("فقط سفارش‌های در انتظار بررسی قابل رد هستند.")
    bot = Bot(cfg.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    if order_owner and order_owner["representative_id"] is not None:
        dedicated_bot = representative_bot_for(cfg.database_path, cfg.encryption_key, int(order_owner["representative_id"]))
        if dedicated_bot is not None:
            await bot.session.close()
            bot = dedicated_bot
    try:
        await bot.send_message(order_user_id(cfg.database_path, order_id),
                               f"رسید سفارش #{order_id} رد شد. برای پیگیری با پشتیبانی تماس بگیرید.")
    finally:
        await bot.session.close()
    return "رسید رد شد و به مشتری اطلاع داده شد."


def order_user_id(path, order_id):
    import sqlite3
    with sqlite3.connect(path) as db:
        row = db.execute("SELECT telegram_id FROM orders WHERE id=?", (order_id,)).fetchone()
    if not row:
        raise ValueError("سفارش پیدا نشد.")
    return int(row[0])


async def _account_action_async(account_id, action):
    cfg = load_config()
    panel = VPNUIClient(cfg.panel_base_url, cfg.panel_username,
                        cfg.panel_password, cfg.verify_tls, cfg.dry_run)
    pg_client = None
    try:
        async with connect(cfg.database_path) as db:
            account = await (await db.execute(
                "SELECT * FROM accounts WHERE id=?", (account_id,))).fetchone()
        if not account:
            raise ValueError("حساب پیدا نشد.")
        native_link = await get_panel_account_link(cfg.database_path, int(account_id))
        if native_link and str(native_link.get("panel_type", "")).lower() == "node_agent":
            from .node_agent_sales import (
                delete_node_agent_account, set_node_agent_account_enabled,
            )
            if action == "delete":
                return await delete_node_agent_account(cfg, int(account_id), account, native_link)
            if action in ("enable", "disable"):
                return await set_node_agent_account_enabled(
                    cfg, int(account_id), account, native_link, action == "enable"
                )
            raise ValueError(
                "برای Node Agent فقط فعال‌سازی، غیرفعال‌سازی و حذف از این بخش مجاز است؛ تمدید و افزایش حجم از مسیر سفارش پرداخت‌شده انجام می‌شود."
            )
        if native_link:
            if account["status"] == "deleted":
                raise ValueError("این حساب قبلاً حذف شده است.")
            if action not in ("delete", "enable", "disable"):
                raise ValueError("عملیات نامعتبر است.")
            _, pg_client, native_adapter = _adapter_for_native_link(cfg, native_link)
            operation, created = await begin_panel_operation(
                cfg.database_path, account_id=int(account_id), operation_type=action,
                idempotency_key=f"account:{account_id}:{action}:{uuid.uuid4().hex}",
                request={"action": action, "provider_user_id": native_link["provider_user_id"],
                         "panel_type": native_link["panel_type"],
                         "panel_instance_id": native_link["panel_instance_id"]})
            if not created:
                raise RuntimeError("عملیات قبلی حساب در حال بررسی است؛ اجرای مجدد مجاز نیست.")
            try:
                if action == "delete":
                    await native_adapter.delete_user(native_link["provider_user_id"])
                    new_status = "deleted"
                    operation_result = {"deleted": True}
                else:
                    updated = await native_adapter.set_user_enabled(
                        native_link["provider_user_id"], action == "enable")
                    new_status = "active" if action == "enable" else "disabled"
                    operation_result = {"status": updated.get("status")}
                async with connect(cfg.database_path) as db:
                    await db.execute("BEGIN IMMEDIATE")
                    account_update = await db.execute(
                        "UPDATE accounts SET status=? WHERE id=? AND status<>'deleted'",
                        (new_status, int(account_id)))
                    journal_update = await db.execute("""
                        UPDATE panel_operations SET status='succeeded',result_json=?,
                         error=NULL,updated_at=CURRENT_TIMESTAMP,completed_at=CURRENT_TIMESTAMP
                        WHERE id=? AND account_id=? AND status='pending'
                    """,(__import__("json").dumps(operation_result,sort_keys=True),
                         int(operation["id"]),int(account_id)))
                    if account_update.rowcount != 1 or journal_update.rowcount != 1:
                        await db.rollback()
                        raise RuntimeError("وضعیت حساب یا ژورنال عملیات تغییر کرده؛ نتیجه پنل نیازمند تطبیق دستی است.")
                    await db.commit()
                return "عملیات در PasarGuard و دیتابیس با موفقیت انجام شد."
            except Exception as exc:
                try:
                    await finish_panel_operation(
                        cfg.database_path, int(operation["id"]),
                        status="unknown", error=str(exc))
                except Exception:
                    logging.exception("failed to mark PasarGuard account action unknown: %s", account_id)
                raise
        if account["status"] == "deleted":
            raise ValueError("این حساب قبلاً حذف شده است.")
        if account["representative_id"] is None:
            from .multi_vpnui import panel_client_for_account
            await panel.close()
            panel = panel_client_for_account(cfg, account)
        if account["representative_id"] is not None:
            await panel.close()
            panel = panel_for_representative(cfg, int(account["representative_id"]))
            await panel.reseller_balance()
        if action == "delete":
            result = await panel.delete_client(account["inbound_id"],
                                                account["panel_identity"])
            new_status = "deleted"
        elif action in ("enable", "disable"):
            inbound = await panel.get_inbound(account["inbound_id"])
            settings = inbound.get("settings", {})
            if isinstance(settings, str):
                import json
                settings = json.loads(settings)
            clients = settings.get("clients", []) if isinstance(settings, dict) else []
            key = IDENTITY_FIELD.get(str(account["protocol"]).lower())
            if not key:
                raise ValueError("فیلد هویت این پروتکل شناخته‌شده نیست.")
            match = next((x for x in clients
                          if str(x.get(key)) == str(account["panel_identity"])), None)
            if match is None:
                raise ValueError("کلاینت در Inbound پنل پیدا نشد؛ وضعیت دیتابیس تغییر نکرد.")
            enabled = action == "enable"
            match["enable"] = enabled
            result = await panel.update_client(account["inbound_id"],
                                               account["panel_identity"], match)
            new_status = "active" if enabled else "disabled"
        else:
            raise ValueError("عملیات نامعتبر است.")
        if not isinstance(result, dict) or result.get("success") is False or result.get("dry_run"):
            raise RuntimeError("پنل عملیات را تأیید نکرد؛ وضعیت دیتابیس تغییر نکرد.")
        async with connect(cfg.database_path) as db:
            await db.execute("UPDATE accounts SET status=? WHERE id=?",
                             (new_status, account_id))
            await db.commit()
        return "عملیات در پنل VPN و دیتابیس با موفقیت انجام شد."
    finally:
        await panel.close()
        if pg_client is not None:
            await pg_client.close()


def run_approve_order(order_id):
    return asyncio.run(_approve_order_async(order_id))


def run_reject_order(order_id):
    return asyncio.run(_reject_order_async(order_id))


def run_account_action(account_id, action):
    return asyncio.run(_account_action_async(account_id, action))
