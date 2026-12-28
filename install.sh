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

echo "=== راه‌اندازی Multi-Bot چندپنلی ==="
ask_secret 'توکن ربات تلگرام' "$(old_value BOT_TOKEN)" yes; BOT_TOKEN="$REPLY"
ask_value 'نام کاربری ربات تلگرام بدون @ (برای لینک ارجاع نماینده)' "$(old_value TELEGRAM_BOT_USERNAME)" no; TELEGRAM_BOT_USERNAME="$REPLY"
ask_value 'شناسه عددی مدیر (چند مدیر با کاما)' "$(old_value ADMIN_IDS)" yes; ADMIN_IDS="$REPLY"

PANEL_TYPE="$(old_value PANEL_TYPE)"
PANEL_TYPE="${PANEL_TYPE:-vpn_ui}"
echo
echo "انتخاب پنل (درایورهای عملیاتی این نسخه):"
echo "  1) VPN-UI"
echo "  2) سنایی (Sanaei / X-UI compatible)"
echo "  3) 3X-UI"
echo "  4) علیرضا X-UI"
echo "پنل‌های پاسارگاد، مرزبان، مرزنشین، هدیفای، Remnawave، S-UI، Rebecca، WGDashboard، MikroTik و IBSng در نقشه راه هستند و هنوز درایور عملیاتی ندارند."
case "$PANEL_TYPE" in vpn_ui) default_choice=1;; sanaei) default_choice=2;; 3x_ui) default_choice=3;; alireza_xui) default_choice=4;; *) default_choice=1;; esac
read -r -u 3 -p "شماره پنل [${default_choice}]: " panel_choice
panel_choice="${panel_choice:-$default_choice}"
case "$panel_choice" in
  1) PANEL_TYPE=vpn_ui;;
  2) PANEL_TYPE=sanaei;;
  3) PANEL_TYPE=3x_ui;;
  4) PANEL_TYPE=alireza_xui;;
  *) echo "انتخاب نامعتبر است؛ نصب متوقف شد." >&2; exit 1;;
esac

PANEL_BASE_URL="$(old_value PANEL_BASE_URL)"
PANEL_BASE_URL="${PANEL_BASE_URL:-$(old_value VPNUI_BASE_URL)}"
ask_value 'آدرس پنل همراه پورت و Base Path' "$PANEL_BASE_URL" yes; PANEL_BASE_URL="$REPLY"
PANEL_USERNAME="$(old_value PANEL_USERNAME)"
PANEL_USERNAME="${PANEL_USERNAME:-$(old_value VPNUI_USERNAME)}"
ask_value 'نام کاربری پنل' "$PANEL_USERNAME" yes; PANEL_USERNAME="$REPLY"
PANEL_PASSWORD="$(old_value PANEL_PASSWORD)"
PANEL_PASSWORD="${PANEL_PASSWORD:-$(old_value VPNUI_PASSWORD)}"
ask_secret 'رمز عبور پنل' "$PANEL_PASSWORD" yes; PANEL_PASSWORD="$REPLY"
ask_value 'IP یا دامنه عمومی اتصال VPN (اختیاری)' "$(old_value VPN_PUBLIC_HOST)" no; VPN_PUBLIC_HOST="$REPLY"

[[ "$PANEL_BASE_URL" =~ ^https?:// ]] || { echo "آدرس پنل باید با http:// یا https:// شروع شود." >&2; exit 1; }
VPNUI_BASE_URL="$PANEL_BASE_URL"; VPNUI_USERNAME="$PANEL_USERNAME"; VPNUI_PASSWORD="$PANEL_PASSWORD"
[[ "$ADMIN_IDS" =~ ^[0-9]+([[:space:]]*,[[:space:]]*[0-9]+)*$ ]] || { echo "شناسه مدیر باید عددی و با کاما جدا شود." >&2; exit 1; }
VPNUI_VERIFY_TLS=true
APP_ENCRYPTION_KEY="$(old_value APP_ENCRYPTION_KEY)"
if [[ -z "$APP_ENCRYPTION_KEY" ]]; then
  APP_ENCRYPTION_KEY="$(.venv/bin/python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
fi
DATABASE_PATH="$(old_value DATABASE_PATH)"
DATABASE_PATH="${DATABASE_PATH:-./data/bot.sqlite3}"
DEFAULT_PLANS_JSON="$(old_value DEFAULT_PLANS_JSON)"
DEFAULT_PLANS_JSON="${DEFAULT_PLANS_JSON:-[]}"
export BOT_TOKEN TELEGRAM_BOT_USERNAME ADMIN_IDS PANEL_TYPE PANEL_BASE_URL PANEL_USERNAME PANEL_PASSWORD VPNUI_BASE_URL VPNUI_USERNAME VPNUI_PASSWORD VPNUI_VERIFY_TLS VPN_PUBLIC_HOST APP_ENCRYPTION_KEY DATABASE_PATH DEFAULT_PLANS_JSON
.venv/bin/python - <<'PY'
import os
from dotenv import set_key
keys = ['BOT_TOKEN','TELEGRAM_BOT_USERNAME','ADMIN_IDS','PANEL_TYPE','PANEL_BASE_URL','PANEL_USERNAME','PANEL_PASSWORD','VPNUI_BASE_URL','VPNUI_USERNAME','VPNUI_PASSWORD','VPNUI_VERIFY_TLS','VPN_PUBLIC_HOST','APP_ENCRYPTION_KEY','DATABASE_PATH','DEFAULT_PLANS_JSON']
for key in keys:
    set_key('.env', key, os.environ.get(key, ''), quote_mode='always')
PY
chmod 600 .env

echo
echo "در حال آزمایش ورود و API پنل انتخاب‌شده..."
.venv/bin/python - <<'PY'
import asyncio
from app.config import load_config
from app.panels import create_panel_client

async def check():
    cfg = load_config()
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
echo "درایور انتخاب‌شده: $PANEL_TYPE؛ ابتدا اتصال و API پنل را بررسی کنید. Inbound و روش پرداخت از منوی مدیریت تنظیم می‌شوند."
echo "برای اجرا: systemctl start $SERVICE"
echo "برای گزارش: journalctl -u $SERVICE -f"
echo
echo "=== نصب وب‌پنل مدیریت فروش ==="
bash "$APP_DIR/install-web.sh"
