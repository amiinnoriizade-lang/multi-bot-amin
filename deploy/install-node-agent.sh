#!/usr/bin/env bash
set -Eeuo pipefail

REPO="amiinnoriizade-lang/multi-bot-amin"
BRANCH="feature/multi-panel-installer-v2"
INSTALL_DIR="/opt/multi-bot-node"
CONFIG_DIR="/etc/multi-bot-node"
STATE_DIR="/var/lib/multi-bot-node"
SERVICE="multi-bot-node-agent"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Run as root: sudo bash install-node-agent.sh" >&2
  exit 1
fi
if [[ ! -r /dev/tty ]]; then
  echo "Interactive terminal required." >&2
  exit 1
fi
exec 3</dev/tty

ask() {
  local label="$1" default="$2" value
  read -r -u 3 -p "$label [$default]: " value
  REPLY="${value:-$default}"
}
ask_secret() {
  local label="$1" value
  while true; do
    read -r -s -u 3 -p "$label (blank = generate securely): " value
    echo >&2
    if [[ -z "$value" ]]; then
      REPLY="$(openssl rand -hex 32)"
      return
    fi
    if [[ "${#value}" -ge 32 && "${#value}" -le 256 && "$value" =~ ^[A-Za-z0-9._~-]+$ ]]; then REPLY="$value"; return; fi
    echo "Token must contain at least 32 characters." >&2
  done
}
valid_ipv4_or_cidr() {
  python3 - "$1" <<'PY'
import ipaddress,sys
try: ipaddress.ip_network(sys.argv[1], strict=False); raise SystemExit(0)
except ValueError: raise SystemExit(1)
PY
}
valid_ip_interface() {
  python3 - "$1" <<'PY'
import ipaddress,sys
try: ipaddress.ip_interface(sys.argv[1]); raise SystemExit(0)
except ValueError: raise SystemExit(1)
PY
}
valid_hostport() {
  python3 - "$1" <<'PY'
import re,sys
v=sys.argv[1]
raise SystemExit(0 if re.fullmatch(r"(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\]):[0-9]{1,5}",v) and 1<=int(v.rsplit(':',1)[1])<=65535 else 1)
PY
}

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y ca-certificates curl openssl python3 wireguard-tools

ask "WireGuard interface name" "wg0"; WG_INTERFACE="$REPLY"
[[ "$WG_INTERFACE" =~ ^[A-Za-z0-9_.-]{1,15}$ ]] || { echo "Invalid interface name." >&2; exit 1; }
wg show "$WG_INTERFACE" >/dev/null 2>&1 || { echo "WireGuard interface '$WG_INTERFACE' is not active. Configure it first; installer will not change VPN routing or firewall." >&2; exit 1; }
ask "WireGuard public endpoint (host:port)" ""
WG_ENDPOINT="$REPLY"
valid_hostport "$WG_ENDPOINT" || { echo "Invalid endpoint host:port." >&2; exit 1; }
ask "WireGuard server tunnel address/prefix" ""
WG_SERVER_ADDRESS="$REPLY"
valid_ip_interface "$WG_SERVER_ADDRESS" || { echo "Invalid server address/prefix." >&2; exit 1; }
ask "DNS for client configs (comma-separated IP addresses)" "1.1.1.1"; WG_DNS="$REPLY"
python3 - "$WG_DNS" <<'PY'
import ipaddress,sys
try:
    values=[x.strip() for x in sys.argv[1].split(",")]
    if not values or any(not x for x in values): raise ValueError()
    for value in values: ipaddress.ip_address(value)
except ValueError:
    print("DNS must be a comma-separated list of valid IPv4/IPv6 addresses.",file=sys.stderr)
    raise SystemExit(1)
PY
ask "Multi-Bot panel source IP/CIDR (required)" ""
PANEL_CIDR="$REPLY"
valid_ipv4_or_cidr "$PANEL_CIDR" || { echo "A valid panel source IP/CIDR is required." >&2; exit 1; }
ask "Agent listen address" "0.0.0.0:8787"; LISTEN="$REPLY"
valid_hostport "$LISTEN" || { echo "Invalid listen address." >&2; exit 1; }
ask "DNS/IP name used by panel to reach this agent (certificate SAN)" ""
CERT_HOST="$REPLY"
[[ "$CERT_HOST" =~ ^[A-Za-z0-9.-]+$ || "$CERT_HOST" =~ ^[0-9A-Fa-f:.]+$ ]] || { echo "Invalid certificate DNS/IP name." >&2; exit 1; }
ask_secret "Node Agent API token"; TOKEN="$REPLY"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
curl -fsSL "https://github.com/$REPO/archive/refs/heads/$BRANCH.tar.gz" -o "$TMP/source.tar.gz"
mkdir -p "$TMP/src"
tar -xzf "$TMP/source.tar.gz" -C "$TMP/src" --strip-components=1
[[ -f "$TMP/src/node_agent/server.py" && -f "$TMP/src/deploy/multi-bot-node-agent.service" ]] || {
  echo "Downloaded repository is missing Node Agent files." >&2; exit 1;
}

if ! id multi-bot-node >/dev/null 2>&1; then
  useradd --system --home-dir "$INSTALL_DIR" --shell /usr/sbin/nologin multi-bot-node
fi
install -d -o root -g root -m 0755 "$INSTALL_DIR"
install -d -o root -g root -m 0755 "$INSTALL_DIR/node_agent"
install -m 0644 "$TMP/src/node_agent/"*.py "$INSTALL_DIR/node_agent/"
install -d -o root -g root -m 0750 "$CONFIG_DIR"
install -d -o multi-bot-node -g multi-bot-node -m 0700 "$STATE_DIR"

CERT="$CONFIG_DIR/agent.crt"
KEY="$CONFIG_DIR/agent.key"
if [[ ! -s "$CERT" || ! -s "$KEY" ]]; then
  SAN="DNS:$CERT_HOST"
  if [[ "$CERT_HOST" =~ ^[0-9.]+$ ]]; then SAN="IP:$CERT_HOST"; fi
  if [[ "$CERT_HOST" == *:* ]]; then SAN="IP:$CERT_HOST"; fi
  openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days 825 \
    -keyout "$KEY" -out "$CERT" -subj "/CN=$CERT_HOST" \
    -addext "subjectAltName=$SAN" -addext "basicConstraints=critical,CA:FALSE" \
    -addext "keyUsage=critical,digitalSignature,keyEncipherment" \
    -addext "extendedKeyUsage=serverAuth"
  chmod 0600 "$KEY"
  chmod 0644 "$CERT"
fi
cat > "$CONFIG_DIR/agent.env" <<EOF
NODE_AGENT_TOKEN=$TOKEN
NODE_AGENT_LISTEN=$LISTEN
NODE_AGENT_TLS_CERT=$CERT
NODE_AGENT_TLS_KEY=$KEY
NODE_AGENT_ALLOWED_CIDRS=$PANEL_CIDR
NODE_AGENT_WG_INTERFACE=$WG_INTERFACE
NODE_AGENT_WG_ENDPOINT=$WG_ENDPOINT
NODE_AGENT_WG_SERVER_ADDRESS=$WG_SERVER_ADDRESS
NODE_AGENT_WG_DNS=$WG_DNS
NODE_AGENT_DB=$STATE_DIR/agent.sqlite3
EOF
chown root:multi-bot-node "$CONFIG_DIR/agent.env"
chmod 0640 "$CONFIG_DIR/agent.env"
chown root:multi-bot-node "$CERT"
chmod 0644 "$CERT"
chown root:multi-bot-node "$KEY"
chmod 0640 "$KEY"

install -m 0644 "$TMP/src/deploy/multi-bot-node-agent.service" "/etc/systemd/system/$SERVICE.service"
# The service has a dedicated account; it needs access to its TLS key.
sed -i 's|^ReadOnlyPaths=/etc/multi-bot-node$|ReadOnlyPaths=/etc/multi-bot-node|' "/etc/systemd/system/$SERVICE.service"
PORT="${LISTEN##*:}"
if command -v ufw >/dev/null 2>&1 && ufw status | grep -q '^Status: active'; then
  ufw allow from "$PANEL_CIDR" to any port "$PORT" proto tcp
fi
systemctl daemon-reload
systemctl enable --now "$SERVICE"
sleep 2
if ! systemctl is-active --quiet "$SERVICE"; then
  journalctl -u "$SERVICE" -n 60 --no-pager >&2 || true
  echo "Node Agent failed to start." >&2
  exit 1
fi

FINGERPRINT="$(openssl x509 -in "$CERT" -noout -fingerprint -sha256 | cut -d= -f2 | tr -d ':' | tr '[:upper:]' '[:lower:]')"

echo
echo "Node Agent installed and active."
echo "Service: $SERVICE"
echo "Health URL: https://$CERT_HOST:$PORT/v1/health"
echo "Certificate: $CERT"
echo "Certificate SHA-256: $FINGERPRINT"
echo "Panel source CIDR: $PANEL_CIDR"
echo "API token (store securely; shown once): $TOKEN"
echo "The WireGuard interface and routing/firewall configuration were not modified."
