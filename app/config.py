import os, json
from dataclasses import dataclass
from dotenv import load_dotenv
load_dotenv()


@dataclass(frozen=True)
class Config:
    bot_token: str
    admin_ids: set[int]
    panel_base_url: str
    panel_username: str
    panel_password: str
    verify_tls: bool
    database_path: str
    public_host: str
    vless_inbound: int
    l2tp_inbound: int
    encryption_key: str
    card_number: str
    cardholder_name: str
    payment_instructions: str
    dry_run: bool
    default_plans: list
    panel_type: str = "vpn_ui"
    pasarguard_enabled: bool = False
    pasarguard_base_url: str = ""
    pasarguard_username: str = ""
    pasarguard_password: str = ""
    pasarguard_plan_map_json: str = ""
    pasarguard_instance_id: str = "primary"
    panel_api_token: str = ""


def load_config():
    token = os.getenv("BOT_TOKEN", "").strip()
    panel_type = os.getenv("PANEL_TYPE", "vpn_ui").strip().lower()
    base = os.getenv("PANEL_BASE_URL", os.getenv("VPNUI_BASE_URL", "")).strip().rstrip("/")
    user = os.getenv("PANEL_USERNAME", os.getenv("VPNUI_USERNAME", "")).strip()
    password = os.getenv("PANEL_PASSWORD", os.getenv("VPNUI_PASSWORD", ""))
    from .panels.registry import get_panel_spec
    try:
        get_panel_spec(panel_type)
    except ValueError as exc:
        raise RuntimeError(f"PANEL_TYPE نامعتبر است: {panel_type}") from exc
    admins = {int(value.strip()) for value in os.getenv("ADMIN_IDS", "").split(",") if value.strip()}
    if not token:
        raise RuntimeError("BOT_TOKEN تنظیم نشده است.")
    if not admins:
        raise RuntimeError("حداقل یک ADMIN_IDS لازم است.")
    native_only = os.getenv("PANEL_NATIVE_ONLY", "false").strip().lower() in ("1", "true", "yes", "on")
    key = os.getenv("APP_ENCRYPTION_KEY", "").strip()
    if not key:
        raise RuntimeError("APP_ENCRYPTION_KEY تنظیم نشده است؛ کلید Fernet بسازید.")
    try:
        from cryptography.fernet import Fernet
        Fernet(key.encode())
    except Exception as exc:
        raise RuntimeError("APP_ENCRYPTION_KEY معتبر نیست.") from exc

    encrypted_api_token = os.getenv("PANEL_API_TOKEN_ENC", "").strip()
    api_token = ""
    if encrypted_api_token:
        try:
            from cryptography.fernet import Fernet
            api_token = Fernet(key.encode()).decrypt(encrypted_api_token.encode()).decode()
        except Exception as exc:
            raise RuntimeError("PANEL_API_TOKEN_ENC با APP_ENCRYPTION_KEY قابل رمزگشایی نیست.") from exc

    if api_token and panel_type not in {"sanaei", "3x_ui"}:
        raise RuntimeError("PANEL_API_TOKEN_ENC فقط برای اتصال Sanaei و 3X-UI پشتیبانی می‌شود.")

    if not native_only:
        if not base:
            raise RuntimeError("PANEL_BASE_URL لازم است.")
        if panel_type in {"sanaei", "3x_ui"}:
            if not api_token and not all((user, password)):
                raise RuntimeError(f"برای {panel_type} باید API Token یا PANEL_USERNAME و PANEL_PASSWORD تنظیم شوند.")
        elif not all((user, password)):
            raise RuntimeError("PANEL_BASE_URL / PANEL_USERNAME / PANEL_PASSWORD لازم است؛ برای نصب فقط پنل‌های بومی PANEL_NATIVE_ONLY=true تنظیم شود.")

    try:
        plans = json.loads(os.getenv("DEFAULT_PLANS_JSON", "[]"))
    except Exception as exc:
        raise RuntimeError("DEFAULT_PLANS_JSON نامعتبر است.") from exc

    # Legacy DRY_RUN is intentionally ignored; real provisioning remains enabled.
    pg_enabled = os.getenv("PASARGUARD_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on")
    pg_base = os.getenv("PASARGUARD_BASE_URL", "").strip().rstrip("/")
    pg_user = os.getenv("PASARGUARD_USERNAME", "").strip()
    pg_password = os.getenv("PASARGUARD_PASSWORD", "")
    pg_map = os.getenv("PASARGUARD_PLAN_MAP_JSON", "").strip()
    pg_instance = os.getenv("PASARGUARD_INSTANCE_ID", "primary").strip() or "primary"
    if pg_enabled:
        if not all((pg_base, pg_user, pg_password, pg_map)):
            raise RuntimeError("برای فعال‌سازی PasarGuard باید PASARGUARD_BASE_URL، PASARGUARD_USERNAME، PASARGUARD_PASSWORD و PASARGUARD_PLAN_MAP_JSON تنظیم شوند.")
        if not pg_base.startswith("https://"):
            raise RuntimeError("اتصال PasarGuard فقط با HTTPS معتبر مجاز است.")
        from .pasarguard_sales import load_pasarguard_plan_map
        load_pasarguard_plan_map(pg_map)

    return Config(
        token, admins, base, user, password, True,
        os.getenv("DATABASE_PATH", "./data/bot.sqlite3"),
        os.getenv("VPN_PUBLIC_HOST", "").strip(),
        int(os.getenv("VPNUI_VLESS_INBOUND_ID", "0")),
        int(os.getenv("VPNUI_L2TP_INBOUND_ID", "0")),
        key, os.getenv("CARD_NUMBER", "").strip(),
        os.getenv("CARDHOLDER_NAME", "").strip(),
        os.getenv("PAYMENT_INSTRUCTIONS", "رسید کارت‌به‌کارت را ارسال کنید."),
        False, plans, panel_type, pg_enabled, pg_base, pg_user,
        pg_password, pg_map, pg_instance, api_token,
    )
