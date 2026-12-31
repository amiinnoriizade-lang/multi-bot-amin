#!/usr/bin/env bash
set -Eeuo pipefail
APP_DIR="${APP_DIR:-/opt/multi-bot}"
SERVICE="multi-bot"
SOURCE_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

if [[ "${EUID}" -ne 0 ]]; then
  echo "با root اجرا کنید: sudo bash install.sh" >&2
  exit 1
fi
if [[ ! -r /dev/tty ]]; then
  echo "خطا: ترمینال تعاملی در دسترس نیست؛ نصب را مستقیماً در ترمینال اجرا کنید." >&2
  exit 1
fi
exec 3</dev/tty

# Recover the tracked template from Git if an earlier bootstrap omitted it.
# Do this before validating required files; never touch the user's .env.
if [[ ! -f "$SOURCE_DIR/.env.example" && -d "$SOURCE_DIR/.git" ]]; then
  git -C "$SOURCE_DIR" show HEAD:.env.example > "$SOURCE_DIR/.env.example" || true
fi
for f in run.py requirements.txt .env.example app/main.py; do
  [[ -f "$SOURCE_DIR/$f" ]] || { echo "فایل ضروری پیدا نشد: $f (مسیر بررسی: $SOURCE_DIR/$f)" >&2; exit 1; }
done

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y git curl python3 python3-venv python3-pip ca-certificates
mkdir -p "$APP_DIR"
if [[ "$SOURCE_DIR" != "$APP_DIR" ]]; then
  tar -C "$SOURCE_DIR" \
    --exclude='./.git' --exclude='./.venv' --exclude='./data' \
    --exclude='./.env' --exclude='./.env.*' \
    --exclude='./__pycache__' -cf - . | tar -C "$APP_DIR" -xf -
  cp "$SOURCE_DIR/.env.example" "$APP_DIR/.env.example"
fi
mkdir -p "$APP_DIR/data"
cd "$APP_DIR"
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
[[ -f .env ]] || cp .env.example .env

old_value() {
  .venv/bin/python - "$1" <<'PY'
import sys
from dotenv import dotenv_values
v = dotenv_values('.env').get(sys.argv[1], '')
print(v if v is not None else '')
PY
}
# Read interactively from the controlling terminal. Do not use command
# substitution for these functions: it can detach/lose the installer's stdin.
ask_value() {
  local label="$1" current="$2" required="$3" value
  while true; do
    if [[ -n "$current" ]]; then
      read -r -u 3 -p "$label [Enter = حفظ مقدار قبلی]: " value
      value="${value:-$current}"
    else
      read -r -u 3 -p "$label: " value
    fi
    if [[ "$required" != yes || -n "$value" ]]; then REPLY="$value"; return 0; fi
    echo "فیلد «$label» اجباری است؛ لطفاً مقدار آن را وارد کنید." >&2
  done
}
ask_secret() {
  local label="$1" current="$2" required="${3:-yes}" value
  if [[ -n "$current" ]]; then
    read -r -s -u 3 -p "$label [Enter = حفظ رمز قبلی]: " value; echo >&2
    REPLY="${value:-$current}"
    return 0
  fi
  while true; do
    read -r -s -u 3 -p "$label: " value; echo >&2
    if [[ "$required" != yes || -n "$value" ]]; then REPLY="$value"; return 0; fi
    echo "فیلد «$label» اجباری است؛ لطفاً مقدار آن را وارد کنید." >&2
  done
}

# Every panel has its own endpoint and can live on this host or on another host.
# The installer only connects to an existing panel; it never silently installs
# or modifies a panel service while setting up the bot.
ask_panel_endpoint() {
  local panel_title="$1" current="$2" required="${3:-yes}" where
  echo
  echo "محل پنل $panel_title را مشخص کنید:"
  echo "  1) روی همین سرور ربات نصب شده است"
  echo "  2) روی سرور جداگانه نصب شده است"
  read -r -u 3 -p "محل پنل [2]: " where
  where="${where:-2}"
  case "$where" in
    1) ask_value "آدرس کامل پنل محلی $panel_title (شامل scheme، پورت و Base Path)" "$current" "$required";;
    2) ask_value "آدرس کامل پنل راه دور $panel_title (شامل scheme، پورت و Base Path)" "$current" "$required";;
    *) echo "محل پنل نامعتبر است؛ فقط 1 یا 2 مجاز است." >&2; return 1;;
  esac
}

echo "=== راه‌اندازی Multi-Bot چندپنلی ==="
ask_secret 'توکن ربات تلگرام' "$(old_value BOT_TOKEN)" yes; BOT_TOKEN="$REPLY"
ask_value 'نام کاربری ربات تلگرام بدون @ (برای لینک ارجاع نماینده)' "$(old_value TELEGRAM_BOT_USERNAME)" no; TELEGRAM_BOT_USERNAME="$REPLY"
ask_value 'شناسه عددی مدیر (چند مدیر با کاما)' "$(old_value ADMIN_IDS)" yes; ADMIN_IDS="$REPLY"

echo
echo "انتخاب پنل‌ها (چند انتخاب با کاما؛ all برای تمام درایورهای X-UI و Native فعال):"
echo "  1) VPN-UI"
echo "  2) سنایی (Sanaei / X-UI compatible)"
echo "  3) 3X-UI"
echo "  4) علیرضا X-UI"
echo "  5) PasarGuard (Native API)"
echo "  6) Marzban (Native API)"
echo "  7) Marzneshin (Native API)"
echo "  8) Remnawave (Native API)"
echo "پنل‌های Hiddify، S-UI، Rebecca، WGDashboard، MikroTik و IBSng هنوز درایور فعال این نسخه نیستند."
read -r -u 3 -p "شماره پنل‌ها [1]: " selected_panel_ids
selected_panel_ids="${selected_panel_ids:-1}"
if [[ "$selected_panel_ids" == "all" || "$selected_panel_ids" == "ALL" ]]; then
  selected_panel_ids="1,2,3,4,5,6,7,8"
fi
selected_panel_ids="${selected_panel_ids//[[:space:]]/}"
IFS=',' read -r -a selected_panels <<< "$selected_panel_ids"
declare -A seen_panel=()
legacy_count=0
native_count=0
legacy_choice=""
for choice in "${selected_panels[@]}"; do
  [[ "$choice" =~ ^[1-8]$ ]] || { echo "انتخاب نامعتبر: $choice" >&2; exit 1; }
  [[ -z "${seen_panel[$choice]:-}" ]] || { echo "گزینه تکراری: $choice" >&2; exit 1; }
  seen_panel[$choice]=1
  if (( choice <= 4 )); then legacy_count=$((legacy_count+1)); legacy_choice="${legacy_choice:-$choice}"; else native_count=$((native_count+1)); fi
done
PANEL_NATIVE_ONLY=false
PANEL_TYPE="vpn_ui"
PANEL_BASE_URL=""
PANEL_USERNAME=""
PANEL_PASSWORD=""
PANEL_API_TOKEN_ENC=""
VPNUI_BASE_URL=""
VPNUI_USERNAME=""
VPNUI_PASSWORD=""
if (( legacy_count > 0 )); then
  case "$legacy_choice" in
    1) PANEL_TYPE=vpn_ui;;
    2) PANEL_TYPE=sanaei;;
    3) PANEL_TYPE=3x_ui;;
    4) PANEL_TYPE=alireza_xui;;
  esac
  PANEL_BASE_URL="$(old_value PANEL_BASE_URL)"
  PANEL_BASE_URL="${PANEL_BASE_URL:-$(old_value VPNUI_BASE_URL)}"
  PANEL_USERNAME="$(old_value PANEL_USERNAME)"
  PANEL_USERNAME="${PANEL_USERNAME:-$(old_value VPNUI_USERNAME)}"
  PANEL_PASSWORD="$(old_value PANEL_PASSWORD)"
  PANEL_PASSWORD="${PANEL_PASSWORD:-$(old_value VPNUI_PASSWORD)}"
  PANEL_API_TOKEN_ENC="$(old_value PANEL_API_TOKEN_ENC)"
  case "$PANEL_TYPE" in vpn_ui) primary_title="VPN-UI";; sanaei) primary_title="Sanaei";; 3x_ui) primary_title="3X-UI";; alireza_xui) primary_title="Alireza X-UI";; esac
  ask_panel_endpoint "$primary_title" "$PANEL_BASE_URL" yes; PANEL_BASE_URL="$REPLY"
  case "$PANEL_TYPE" in
    vpn_ui) echo "روش VPN-UI: ورود نشست پنل با نام کاربری/رمز از مسیر /login و سپس بررسی Inboundها.";;
    sanaei) echo "روش Sanaei: API Token با هدر Authorization: Bearer یا ورود نشست با نام کاربری/رمز.";;
    3x_ui) echo "روش 3X-UI: API Token با هدر Authorization: Bearer یا ورود نشست با نام کاربری/رمز؛ هر دو روش مستند شده‌اند.";;
    alireza_xui) echo "روش Alireza X-UI: ورود نشست با نام کاربری/رمز و بررسی سازگاری API.";;
  esac
  if [[ "$PANEL_TYPE" == "sanaei" || "$PANEL_TYPE" == "3x_ui" ]]; then
    echo "$primary_title می‌تواند روی همین سرور یا سرور جداگانه باشد؛ در این مرحله فقط اتصال API تنظیم می‌شود."
    echo "روش احراز هویت را انتخاب کنید: 1) API Token (پیشنهادی)  2) نام کاربری و رمز عبور"
    ask_value "روش احراز هویت $primary_title [1]" "1" yes; primary_auth_choice="$REPLY"
    if [[ "$primary_auth_choice" == "1" ]]; then
      if [[ -n "$PANEL_API_TOKEN_ENC" ]]; then
        read -r -s -u 3 -p "API Token $primary_title [Enter = حفظ توکن قبلی]: " PANEL_API_TOKEN; echo >&2
      else
        ask_secret "API Token $primary_title" "" yes; PANEL_API_TOKEN="$REPLY"
      fi
      if [[ -z "$PANEL_API_TOKEN" && -z "$PANEL_API_TOKEN_ENC" ]]; then
        echo "[ERROR] API Token is required." >&2; exit 1
      fi
      PANEL_USERNAME=""; PANEL_PASSWORD=""; VPNUI_USERNAME=""; VPNUI_PASSWORD=""
    else
      PANEL_API_TOKEN_ENC=""; PANEL_API_TOKEN=""
      ask_value "نام کاربری پنل $primary_title" "$PANEL_USERNAME" yes; PANEL_USERNAME="$REPLY"
      ask_secret "رمز عبور پنل $primary_title" "$PANEL_PASSWORD" yes; PANEL_PASSWORD="$REPLY"
      VPNUI_USERNAME="$PANEL_USERNAME"; VPNUI_PASSWORD="$PANEL_PASSWORD"
    fi
  else
    PANEL_API_TOKEN_ENC=""; PANEL_API_TOKEN=""
    ask_value 'نام کاربری پنل' "$PANEL_USERNAME" yes; PANEL_USERNAME="$REPLY"
    ask_secret 'رمز عبور پنل' "$PANEL_PASSWORD" yes; PANEL_PASSWORD="$REPLY"
    VPNUI_USERNAME="$PANEL_USERNAME"; VPNUI_PASSWORD="$PANEL_PASSWORD"
  fi
  VPNUI_BASE_URL="$PANEL_BASE_URL"
else
  PANEL_NATIVE_ONLY=true
  PANEL_API_TOKEN_ENC=""
  PANEL_API_TOKEN=""
  echo "نصب native-only انتخاب شد؛ اتصال X-UI اجباری نیست."
fi
ask_value 'IP یا دامنه عمومی اتصال VPN (اختیاری)' "$(old_value VPN_PUBLIC_HOST)" no; VPN_PUBLIC_HOST="$REPLY"

if [[ "$PANEL_NATIVE_ONLY" != true ]]; then
  [[ "$PANEL_BASE_URL" =~ ^https?:// ]] || { echo "آدرس پنل باید با http:// یا https:// شروع شود." >&2; exit 1; }
fi
VPNUI_BASE_URL="$PANEL_BASE_URL"; VPNUI_USERNAME="$PANEL_USERNAME"; VPNUI_PASSWORD="$PANEL_PASSWORD"
[[ "$ADMIN_IDS" =~ ^[0-9]+([[:space:]]*,[[:space:]]*[0-9]+)*$ ]] || { echo "شناسه مدیر باید عددی و با کاما جدا شود." >&2; exit 1; }
VPNUI_VERIFY_TLS=true
APP_ENCRYPTION_KEY="$(old_value APP_ENCRYPTION_KEY)"
if [[ -z "$APP_ENCRYPTION_KEY" ]]; then
  APP_ENCRYPTION_KEY="$(.venv/bin/python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
fi
if [[ -n "${PANEL_API_TOKEN:-}" ]]; then
  PANEL_API_TOKEN_ENC="$(PANEL_API_TOKEN="$PANEL_API_TOKEN" APP_ENCRYPTION_KEY="$APP_ENCRYPTION_KEY" .venv/bin/python -c 'import os; from cryptography.fernet import Fernet; print(Fernet(os.environ["APP_ENCRYPTION_KEY"].encode()).encrypt(os.environ["PANEL_API_TOKEN"].encode()).decode())')"
  unset PANEL_API_TOKEN
fi
DATABASE_PATH="$(old_value DATABASE_PATH)"
DATABASE_PATH="${DATABASE_PATH:-./data/bot.sqlite3}"
DEFAULT_PLANS_JSON="$(old_value DEFAULT_PLANS_JSON)"
DEFAULT_PLANS_JSON="${DEFAULT_PLANS_JSON:-[]}"
export BOT_TOKEN TELEGRAM_BOT_USERNAME ADMIN_IDS PANEL_TYPE PANEL_NATIVE_ONLY PANEL_BASE_URL PANEL_USERNAME PANEL_PASSWORD PANEL_API_TOKEN_ENC VPNUI_BASE_URL VPNUI_USERNAME VPNUI_PASSWORD VPNUI_VERIFY_TLS VPN_PUBLIC_HOST APP_ENCRYPTION_KEY DATABASE_PATH DEFAULT_PLANS_JSON
.venv/bin/python - <<'PY'
import os
from dotenv import set_key
keys = ['BOT_TOKEN','TELEGRAM_BOT_USERNAME','ADMIN_IDS','PANEL_TYPE','PANEL_NATIVE_ONLY','PANEL_BASE_URL','PANEL_USERNAME','PANEL_PASSWORD','PANEL_API_TOKEN_ENC','VPNUI_BASE_URL','VPNUI_USERNAME','VPNUI_PASSWORD','VPNUI_VERIFY_TLS','VPN_PUBLIC_HOST','APP_ENCRYPTION_KEY','DATABASE_PATH','DEFAULT_PLANS_JSON']
for key in keys:
    set_key('.env', key, os.environ.get(key, ''), quote_mode='always')
PY
chmod 600 .env

# Register every additional X-UI-family connection. The first selected X-UI
# remains the legacy default (panel_id=0); all others get independent IDs.
for choice in "${selected_panels[@]}"; do
  (( choice <= 4 )) || continue
  [[ "$choice" == "$legacy_choice" ]] && continue
  case "$choice" in
    1) extra_type=vpn_ui; extra_name="VPN-UI";;
    2) extra_type=sanaei; extra_name="Sanaei";;
    3) extra_type=3x_ui; extra_name="3X-UI";;
    4) extra_type=alireza_xui; extra_name="Alireza X-UI";;
  esac
  echo
  echo "=== تنظیم اتصال اضافی $extra_name ==="
  ask_value "نام نمایشی اتصال $extra_name" "$extra_name" yes; extra_display_name="$REPLY"
  ask_panel_endpoint "$extra_name" "" yes; extra_url="$REPLY"
  extra_user=""; extra_password=""; extra_api_token=""
  if [[ "$extra_type" == "sanaei" || "$extra_type" == "3x_ui" ]]; then
    echo "روش احراز هویت $extra_name: 1) API Token (پیشنهادی)  2) نام کاربری و رمز"
    ask_value "روش احراز هویت $extra_name [1]" "1" yes; extra_auth_choice="$REPLY"
    if [[ "$extra_auth_choice" == "1" ]]; then
      ask_secret "API Token $extra_name" "" yes; extra_api_token="$REPLY"
    else
      ask_value "نام کاربری پنل $extra_name" "" yes; extra_user="$REPLY"
      ask_secret "رمز عبور پنل $extra_name" "" yes; extra_password="$REPLY"
    fi
  else
    ask_value "نام کاربری پنل $extra_name" "" yes; extra_user="$REPLY"
    ask_secret "رمز عبور پنل $extra_name" "" yes; extra_password="$REPLY"
  fi
  ask_value "شناسه Inboundهای مجاز این پنل (با کاما، مانند 1,2,7)" "" yes; extra_inbounds="$REPLY"
  EXTRA_PANEL_TYPE="$extra_type" EXTRA_PANEL_NAME="$extra_display_name" \
  EXTRA_PANEL_URL="$extra_url" EXTRA_PANEL_USER="$extra_user" \
  EXTRA_PANEL_PASSWORD="$extra_password" EXTRA_PANEL_API_TOKEN="$extra_api_token" \
  EXTRA_PANEL_INBOUNDS="$extra_inbounds" \
  .venv/bin/python - <<'PY'
import asyncio, os
from app.config import load_config
from app.db import init_db
from app.multi_vpnui import save_panel
from app.panels.factory import create_vpnui_client

cfg = load_config()
panel_type = os.environ["EXTRA_PANEL_TYPE"]
base_url = os.environ["EXTRA_PANEL_URL"]
username = os.environ["EXTRA_PANEL_USER"]
password = os.environ["EXTRA_PANEL_PASSWORD"]
api_token = os.environ.get("EXTRA_PANEL_API_TOKEN", "")
name = os.environ["EXTRA_PANEL_NAME"]
try:
    inbound_ids = sorted({int(x.strip()) for x in os.environ["EXTRA_PANEL_INBOUNDS"].split(",") if x.strip()})
except ValueError as exc:
    raise SystemExit("شناسه Inbound باید فهرستی از اعداد صحیح باشد.") from exc
if not inbound_ids or any(x <= 0 for x in inbound_ids):
    raise SystemExit("حداقل یک شناسه Inbound مثبت لازم است.")

async def verify():
    await init_db(cfg.database_path, [])
    client = create_vpnui_client(panel_type, base_url, username, password, True, False, api_token=api_token)
    try:
        await client.login()
        live = await client.list_inbounds()
        live_ids = {int(row.get("id")) for row in live or [] if isinstance(row, dict) and row.get("id") is not None}
        missing = set(inbound_ids) - live_ids
        if missing:
            raise RuntimeError("Inboundهای انتخاب‌شده در پنل مقصد پیدا نشدند: " + ", ".join(map(str, sorted(missing))))
    finally:
        await client.close()

asyncio.run(verify())
save_panel(
    cfg.database_path, cfg.encryption_key, name=name, panel_type=panel_type,
    base_url=base_url, username=username, password=password, api_token=api_token,
    verify_tls=True, inbound_ids=inbound_ids,
)
print("اتصال X-UI ثبت و API آن بررسی شد؛ رمز به‌صورت رمزنگاری‌شده ذخیره شد.")
PY
done

# Register each selected native panel with independently encrypted credentials.
for choice in "${selected_panels[@]}"; do
  case "$choice" in
    5) native_type=pasarguard; native_name="PasarGuard";;
    6) native_type=marzban; native_name="Marzban";;
    7) native_type=marzneshin; native_name="Marzneshin";;
    8) native_type=remnawave; native_name="Remnawave";;
    *) continue;;
  esac
  echo
  echo "=== تنظیم اتصال $native_name ==="
  case "$native_type" in
    pasarguard) echo "PasarGuard: API Key مستقل با هدر X-Api-Key یا ورود مدیر از /api/admin/token و Bearer JWT. برای API Key مجوز users.read/create/update/delete و groups.read با scope=all لازم است.";;
    marzban) echo "Marzban: ورود مدیر از POST /api/admin/token (OAuth2 password form) و Bearer access_token؛ کلید ثابت API در این درایور پشتیبانی رسمی/تأییدشده ندارد.";;
    marzneshin) echo "Marzneshin: ورود مدیر از POST /api/admins/token (OAuth2 password form) و Bearer access_token؛ کلید ثابت API در این درایور پشتیبانی رسمی/تأییدشده ندارد.";;
    remnawave) echo "Remnawave: API Token مستقل با هدر Authorization: Bearer (از Remnawave Settings → API Tokens). کلید Caddy Auth در صورت فعال بودن درگاه، جداگانه با X-Api-Key ارسال می‌شود. ورود مدیر با JWT نیز برای سازگاری حفظ شده است.";;
  esac
  default_id="${native_type}-primary"
  ask_value "شناسه یکتای اتصال $native_name" "$default_id" yes; native_id="$REPLY"
  ask_panel_endpoint "$native_name" "" yes; native_url="$REPLY"
  native_auth_mode=password; native_user=""; native_password=""; native_api_key=""; native_caddy_key=""
  if [[ "$native_type" == "pasarguard" || "$native_type" == "remnawave" ]]; then
    if [[ "$native_type" == "pasarguard" ]]; then
      echo "روش احراز هویت: 1) API Key مستقل (پیشنهادی)  2) نام کاربری و رمز مدیر"
    else
      echo "روش احراز هویت: 1) Remnawave API Token (پیشنهادی)  2) نام کاربری و رمز مدیر (JWT)"
    fi
    ask_value "روش احراز هویت [1]" "1" yes; native_auth_choice="$REPLY"
    if [[ "$native_auth_choice" == "1" ]]; then
      native_auth_mode=api_key
      if [[ "$native_type" == "pasarguard" ]]; then
        ask_secret "PasarGuard API Key (از بخش API Keys پنل)" "" yes; native_api_key="$REPLY"
      else
        ask_secret "Remnawave API Token (از Remnawave Settings → API Tokens)" "" yes; native_api_key="$REPLY"
      fi
    else
      ask_value "نام کاربری مدیر پنل $native_name" "" yes; native_user="$REPLY"
      ask_secret "رمز عبور مدیر پنل $native_name" "" yes; native_password="$REPLY"
    fi
  else
    ask_value "نام کاربری مدیر پنل $native_name" "" yes; native_user="$REPLY"
    ask_secret "رمز عبور مدیر پنل $native_name" "" yes; native_password="$REPLY"
  fi
  if [[ "$native_type" == "remnawave" ]]; then
    ask_secret "کلید اختیاری Caddy Auth برای هدر X-Api-Key (در صورت نداشتن Enter)" "" no; native_caddy_key="$REPLY"
  fi
  NATIVE_PANEL_ID="$native_id" NATIVE_PANEL_NAME="$native_name" NATIVE_PANEL_TYPE="$native_type" \
  NATIVE_PANEL_URL="$native_url" NATIVE_PANEL_USER="$native_user" NATIVE_PANEL_PASSWORD="$native_password" \
  NATIVE_AUTH_MODE="$native_auth_mode" NATIVE_API_KEY="$native_api_key" NATIVE_CADDY_KEY="$native_caddy_key" \
  .venv/bin/python - <<'PY'
import asyncio, os
from pathlib import Path
from app.native_panels import save_native_panel_instance

async def verify():
    kind = os.environ["NATIVE_PANEL_TYPE"]
    if kind == "pasarguard":
        from app.panels.pasarguard import PasarGuardClient
        client = PasarGuardClient(os.environ["NATIVE_PANEL_URL"], os.environ["NATIVE_PANEL_USER"], os.environ["NATIVE_PANEL_PASSWORD"], api_key=os.environ["NATIVE_API_KEY"], verify_tls=True)
    elif kind == "marzban":
        from app.panels.marzban import MarzbanClient
        client = MarzbanClient(os.environ["NATIVE_PANEL_URL"], os.environ["NATIVE_PANEL_USER"], os.environ["NATIVE_PANEL_PASSWORD"], verify_tls=True)
    elif kind == "marzneshin":
        from app.panels.marzneshin import MarzneshinClient
        client = MarzneshinClient(os.environ["NATIVE_PANEL_URL"], os.environ["NATIVE_PANEL_USER"], os.environ["NATIVE_PANEL_PASSWORD"], verify_tls=True)
    elif kind == "remnawave":
        from app.panels.remnawave import RemnawaveClient
        client = RemnawaveClient(os.environ["NATIVE_PANEL_URL"], os.environ["NATIVE_PANEL_USER"], os.environ["NATIVE_PANEL_PASSWORD"], api_token=os.environ["NATIVE_API_KEY"] if os.environ["NATIVE_AUTH_MODE"] == "api_key" else "", caddy_auth_key=os.environ["NATIVE_CADDY_KEY"], verify_tls=True)
    else:
        raise RuntimeError(f"Unsupported native panel type: {kind}")
    try:
        await client.login()
        if kind == "remnawave":
            # Validate the credential against a real API route. API-token mode
            # intentionally does not treat local token presence as verification.
            await client.request("GET", "/api/users")
        if kind == "pasarguard":
            await client.list_groups()
            await client.list_users(offset=0, limit=1, load_sub=False)
    finally:
        await client.close()

asyncio.run(verify())
db_path = Path(os.environ.get("DATABASE_PATH", "./data/bot.sqlite3"))
if not db_path.is_absolute():
    db_path = Path.cwd() / db_path
save_native_panel_instance(
    str(db_path), os.environ["APP_ENCRYPTION_KEY"],
    instance_id=os.environ["NATIVE_PANEL_ID"],
    name=os.environ["NATIVE_PANEL_NAME"],
    panel_type=os.environ["NATIVE_PANEL_TYPE"],
    base_url=os.environ["NATIVE_PANEL_URL"],
    username=os.environ["NATIVE_PANEL_USER"],
    password=os.environ["NATIVE_PANEL_PASSWORD"],
    auth_mode=os.environ["NATIVE_AUTH_MODE"],
    api_key=os.environ["NATIVE_API_KEY"],
    caddy_auth_key=os.environ["NATIVE_CADDY_KEY"],
    plan_map={}, verify_tls=True, enabled=True,
)
print("احراز هویت و بررسی API موفق بود؛ اطلاعات محرمانه به‌صورت رمزنگاری‌شده ذخیره شد.")
PY
done

echo
echo "در حال بررسی تنظیمات پنل..."
.venv/bin/python - <<'PY'
import asyncio, os
from app.config import load_config
from app.panels import create_panel_client

async def check():
    cfg = load_config()
    if os.getenv("PANEL_NATIVE_ONLY", "false").lower() in ("1", "true", "yes", "on"):
        from app.native_panels import list_native_panel_instances
        rows = list_native_panel_instances(cfg.database_path)
        if not rows:
            raise RuntimeError("هیچ اتصال native ثبت نشده است.")
        print(f"تنظیم native-only معتبر است؛ {len(rows)} اتصال ثبت‌شده قبلاً با API ورود همان پنل بررسی شده‌اند.")
        return
    panel = create_panel_client(cfg)
    try:
        await panel.login()
        inbounds = await panel.list_inbounds()
        print(f"اتصال موفق: {cfg.panel_type} | تعداد Inbound: {len(inbounds)}")
    finally:
        await panel.close()

asyncio.run(check())
PY

if systemctl is-active --quiet "$SERVICE"; then
  systemctl stop "$SERVICE"
fi
cat > "/etc/systemd/system/${SERVICE}.service" <<UNIT
[Unit]
Description=Multi-Bot Telegram Sales and VPN Panel Manager
After=network-online.target
Wants=network-online.target
[Service]
Type=simple
WorkingDirectory=$APP_DIR
EnvironmentFile=$APP_DIR/.env
ExecStart=$APP_DIR/.venv/bin/python $APP_DIR/run.py
Restart=on-failure
RestartSec=30
User=root
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ReadWritePaths=$APP_DIR
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable "$SERVICE"
systemctl start "$SERVICE"
echo
if systemctl is-active --quiet "$SERVICE"; then
  echo "وضعیت سرویس: فعال"
else
  echo "خطا: سرویس اجرا نشد. گزارش خطا:" >&2
  journalctl -u "$SERVICE" -n 60 --no-pager >&2 || true
  exit 1
fi
echo
echo "نصب و تنظیمات تمام شد."
echo "مسیر: $APP_DIR"
echo "سرویس: $SERVICE"
if (( legacy_count > 0 && native_count > 0 )); then
  echo "نوع نصب: ترکیبی (X-UI + Native)"
elif (( legacy_count > 0 )); then
  echo "نوع نصب: فقط X-UI"
else
  echo "نوع نصب: فقط Native"
fi
if [[ "$PANEL_NATIVE_ONLY" != true ]]; then
  echo "نوع پنل: $PANEL_TYPE"
  echo "آدرس پنل: $PANEL_BASE_URL"
  echo "نام کاربری API: $PANEL_USERNAME"
fi
echo "ربات تلگرام: ${TELEGRAM_BOT_USERNAME:+@$TELEGRAM_BOT_USERNAME}"
echo "شناسه مدیران تلگرام: $ADMIN_IDS"
.venv/bin/python - <<'PY'
from app.multi_vpnui import list_panels
from pathlib import Path
import os
p=Path(os.environ.get("DATABASE_PATH","./data/bot.sqlite3"))
if not p.is_absolute(): p=Path.cwd()/p
rows=list_panels(str(p))
if rows:
    print("اتصال‌های اضافی VPN-UI/X-UI:")
    for row in rows:
        print(f" - {row['name']} | {row['panel_type']} | {row['base_url']} | Inboundها: {row['inbound_ids_json']}")
PY
.venv/bin/python - <<'PY'
from app.native_panels import list_native_panel_instances
from pathlib import Path
import os
p=Path(os.environ.get("DATABASE_PATH","./data/bot.sqlite3"))
if not p.is_absolute(): p=Path.cwd()/p
rows=list_native_panel_instances(str(p))
if rows:
    print("اتصال‌های Native ثبت‌شده:")
    for row in rows:
        print(f" - {row['name']} | {row['panel_type']} | {row['base_url']} | شناسه: {row['instance_id']}")
    print("نقشه پلن‌ها را در وب‌پنل > پنل‌های بومی تکمیل کنید.")
PY
echo "مسیر نصب: $APP_DIR"
echo "فایل تنظیمات محرمانه: $APP_DIR/.env"
echo "سرویس ربات: $SERVICE"
echo "برای اجرا: systemctl start $SERVICE"
echo "برای گزارش: journalctl -u $SERVICE -f"
echo
echo "=== نصب وب‌پنل مدیریت فروش ==="
bash "$APP_DIR/install-web.sh"
