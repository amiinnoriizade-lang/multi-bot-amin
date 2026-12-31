#!/usr/bin/env bash
set -Eeuo pipefail

APP_DIR="/opt/multi-bot-node"
STATE_DIR="/var/lib/multi-bot-node"
CONFIG_DIR="/etc/multi-bot-node"
SERVICE_NAME="multi-bot-node-agent"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NODE_SOURCE="$REPO_ROOT/node_agent/server.py"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Run this installer as root: sudo bash install-node-agent.sh" >&2
  exit 1
fi
if [[ ! -f "$NODE_SOURCE" ]]; then
  echo "node_agent/server.py is missing. Run this script from a complete Multi-Bot checkout." >&2
  exit 1
fi
for command in python3 openssl wg systemctl install; do
  command -v "$command" >/dev/null 2>&1 || { echo "Missing required command: $command" >&2; exit 1; }
done

read -r -p "Existing WireGuard interface [wg0]: " WG_INTERFACE
WG_INTERFACE="${WG_INTERFACE:-wg0}"
if [[ ! "$WG_INTERFACE" =~ ^[A-Za-z0-9_.-]{1,15}$ ]]; then
  echo "Invalid WireGuard interface name." >&2; exit 1
fi
wg show "$WG_INTERFACE" >/dev/null 2>&1 || {
  echo "WireGuard interface '$WG_INTERFACE' is not active. Configure it first; this installer will not create or alter it." >&2
  exit 1
}

read -r -p "Node public DNS name or IP (must match TLS certificate) : " NODE_PUBLIC_HOST
if [[ -z "$NODE_PUBLIC_HOST" || "$NODE_PUBLIC_HOST" == *"/"* || "$NODE_PUBLIC_HOST" == *" "* ]]; then
  echo "Enter a DNS name or IP address, not a URL." >&2; exit 1
fi
if python3 - "$NODE_PUBLIC_HOST" <<'PY'
import ipaddress,sys
try: ipaddress.ip_address(sys.argv[1])
except ValueError:
    import re
    if not re.fullmatch(r"(?=.{1,253}$)([A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(\.([A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?))*",sys.argv[1]):
        raise SystemExit(1)
PY
then :; else echo "Invalid DNS name or IP address." >&2; exit 1; fi

read -r -p "HTTPS listen port [8787]: " NODE_PORT
NODE_PORT="${NODE_PORT:-8787}"
if [[ ! "$NODE_PORT" =~ ^[0-9]{1,5}$ ]] || (( NODE_PORT < 1 || NODE_PORT > 65535 )); then
  echo "Invalid TCP port." >&2; exit 1
fi
read -r -p "Multi-Bot server source IP/CIDR (required): " PANEL_CIDR
if ! python3 - "$PANEL_CIDR" <<'PY'
import ipaddress,sys
try: ipaddress.ip_network(sys.argv[1],strict=False)
except ValueError: raise SystemExit(1)
PY
then echo "Invalid source IP/CIDR." >&2; exit 1; fi

read -r -p "WireGuard server endpoint (host:port): " WG_ENDPOINT
read -r -p "WireGuard server tunnel address/prefix (e.g. 10.8.0.1/24): " WG_SERVER_ADDRESS
if [[ -z "$WG_ENDPOINT" || -z "$WG_SERVER_ADDRESS" ]]; then
  echo "WireGuard endpoint and server address are required." >&2; exit 1
fi
python3 - "$WG_SERVER_ADDRESS" <<'PY'
import ipaddress,sys
try: ipaddress.ip_interface(sys.argv[1])
except ValueError: raise SystemExit("Invalid WireGuard server address/prefix.")
PY

if [[ -e "$APP_DIR" ]]; then
  echo "Refusing to overwrite existing $APP_DIR. Back it up or choose a clean node host." >&2
  exit 1
fi
if id multi-bot-node >/dev/null 2>&1; then
  NODE_USER="multi-bot-node"
else
  useradd --system --home-dir "$STATE_DIR" --no-create-home --shell /usr/sbin/nologin multi-bot-node
  NODE_USER="multi-bot-node"
fi
install -d -o root -g root -m 0755 "$APP_DIR/node_agent"
install -d -o "$NODE_USER" -g "$NODE_USER" -m 0700 "$STATE_DIR"
install -d -o root -g root -m 0700 "$CONFIG_DIR"
install -m 0644 "$NODE_SOURCE" "$APP_DIR/node_agent/server.py"
printf '%s\n' '"""Multi-Bot standalone Linux node agent."""' > "$APP_DIR/node_agent/__init__.py"
python3 -m venv "$APP_DIR/venv"

TOKEN="$(openssl rand -hex 32)"
if python3 - "$NODE_PUBLIC_HOST" <<'PY'
import ipaddress,sys
try: ipaddress.ip_address(sys.argv[1]); raise SystemExit(0)
except ValueError: raise SystemExit(1)
PY
then SAN="IP:$NODE_PUBLIC_HOST"; else SAN="DNS:$NODE_PUBLIC_HOST"; fi
openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days 825 \
  -keyout "$CONFIG_DIR/node.key" -out "$CONFIG_DIR/node.crt" \
  -subj "/CN=$NODE_PUBLIC_HOST" -addext "subjectAltName=$SAN" >/dev/null 2>&1
chown root:multi-bot-node "$CONFIG_DIR/node.key" "$CONFIG_DIR/node.crt"
chmod 0640 "$CONFIG_DIR/node.key"
chmod 0644 "$CONFIG_DIR/node.crt"

cat > "$CONFIG_DIR/agent.env" <<EOF
NODE_AGENT_TOKEN=$TOKEN
NODE_AGENT_LISTEN=0.0.0.0:$NODE_PORT
NODE_AGENT_TLS_CERT=$CONFIG_DIR/node.crt
NODE_AGENT_TLS_KEY=$CONFIG_DIR/node.key
NODE_AGENT_ALLOWED_CIDRS=$PANEL_CIDR
NODE_AGENT_DB=$STATE_DIR/agent.sqlite3
NODE_AGENT_WG_INTERFACE=$WG_INTERFACE
NODE_AGENT_WG_ENDPOINT=$WG_ENDPOINT
NODE_AGENT_WG_SERVER_ADDRESS=$WG_SERVER_ADDRESS
EOF
chmod 0600 "$CONFIG_DIR/agent.env"
chown root:root "$CONFIG_DIR/agent.env"

cat > "/etc/systemd/system/$SERVICE_NAME.service" <<EOF
[Unit]
Description=Multi-Bot Linux Node Agent
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$NODE_USER
Group=$NODE_USER
WorkingDirectory=$APP_DIR
EnvironmentFile=$CONFIG_DIR/agent.env
ExecStart=$APP_DIR/venv/bin/python -m node_agent.server
Restart=on-failure
RestartSec=3
UMask=0077
NoNewPrivileges=true
CapabilityBoundingSet=CAP_NET_ADMIN
AmbientCapabilities=CAP_NET_ADMIN
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
PrivateDevices=true
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictSUIDSGID=true
LockPersonality=true
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
ReadWritePaths=$STATE_DIR
ReadOnlyPaths=$CONFIG_DIR

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now "$SERVICE_NAME"
sleep 2
if ! systemctl is-active --quiet "$SERVICE_NAME"; then
  systemctl --no-pager --full status "$SERVICE_NAME" || true
  echo "Node Agent service failed to start. Inspect journalctl -u $SERVICE_NAME." >&2
  exit 1
fi

FINGERPRINT="$(openssl x509 -in "$CONFIG_DIR/node.crt" -outform DER | sha256sum | awk '{print $1}')"
echo
echo "Node Agent installed and running."
echo "Service: $SERVICE_NAME"
echo "HTTPS URL: https://$NODE_PUBLIC_HOST:$NODE_PORT"
echo "Allowed panel source: $PANEL_CIDR"
echo "WireGuard interface: $WG_INTERFACE"
echo "Bearer token (copy once into Web Admin → Node Agents): $TOKEN"
echo "Certificate path on this node: $CONFIG_DIR/node.crt"
echo "SHA-256 certificate fingerprint: $FINGERPRINT"
echo
echo "Copy $CONFIG_DIR/node.crt securely to the bot server, then register its absolute path and the fingerprint."
echo "The token is stored in $CONFIG_DIR/agent.env (root-only). Do not post it in chat."
echo "Firewall rule (apply manually after verifying your firewall):"
echo "  ufw allow from $PANEL_CIDR to any port $NODE_PORT proto tcp"
echo "Logs: journalctl -u $SERVICE_NAME -f"
