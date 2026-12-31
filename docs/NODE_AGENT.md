# Multi-Bot Linux Node Agent

This is an independently implemented, narrow-scope agent for a Linux node. It
does not reuse ShopVPN source code. Release 0.13.36 introduces the first real
node operation: WireGuard peer create/list/delete.

## Security model

- HTTPS is mandatory (TLS 1.2 minimum); plaintext HTTP is never served.
- Every endpoint requires a Bearer token of at least 32 characters.
- Requests are additionally restricted by `NODE_AGENT_ALLOWED_CIDRS`; use
  only the exact Multi-Bot server address/CIDR.
- The service accepts fixed JSON operations only. There is no shell endpoint,
  arbitrary command, arbitrary path, or client private-key endpoint.
- Keep the agent bound to a private interface/VPN where possible. If it must
  be internet-facing, enforce the same source restriction in the host firewall.
- Store the token in a root-readable environment file (mode 0600), not in shell
  history or source control. Use a dedicated TLS certificate and protect its key.
- The Multi-Bot client validates the certificate chain against the supplied PEM
  certificate and pins the SHA-256 fingerprint of the actual TLS peer certificate
  on every response. Supply the exact node certificate and its SHA-256 fingerprint.

## WireGuard prerequisites

The target node must already have a configured, active WireGuard interface.
The agent does not install WireGuard, create server keys, alter routing/firewall
rules, or change the server's interface configuration. The peer public key and
single-host AllowedIP are validated before use. Peer state is stored in SQLite;
the kernel operation is performed before persistence and rolled back if the
database write fails.

## Configuration

Required environment:
- `NODE_AGENT_TOKEN`: random secret, at least 32 characters.
- `NODE_AGENT_LISTEN`: host:port (default 127.0.0.1:8787).
- `NODE_AGENT_TLS_CERT`, `NODE_AGENT_TLS_KEY`: TLS files.
- `NODE_AGENT_ALLOWED_CIDRS`: comma-separated panel source CIDRs (required).
- `NODE_AGENT_WG_INTERFACE`: existing interface (default wg0).
- `NODE_AGENT_WG_ENDPOINT`: public endpoint of the WireGuard server.
- `NODE_AGENT_WG_SERVER_ADDRESS`: server tunnel address/prefix.
- `NODE_AGENT_DB`: persistent database path (default /var/lib/multi-bot-node/agent.sqlite3).

Run from the repository root with Python 3.11:
```sh
python -m node_agent.server
```

## API

All endpoints require the Bearer token and an allowed source IP:
- `GET /v1/health`
- `GET /v1/capabilities`
- `GET /v1/wireguard/peers`
- `POST /v1/wireguard/peers` with `{"name":"client-1","public_key":"...","allowed_ip":"10.8.0.2/32"}`
- `POST /v1/wireguard/provision` with `{"name":"client-1","public_key":"...","quota_bytes":5368709120,"expires_at_ms":2000000000000}`; the response returns peer ID, address, endpoint, DNS, server public key and counters/limits only.
- `PATCH /v1/wireguard/peers/{peer_id}` with `{"quota_bytes":10737418240,"expires_at_ms":2000000000000,"reset_usage":false}` to update limits; set `reset_usage=true` only for a renewal that intentionally resets consumed quota.
- `DELETE /v1/wireguard/peers/{peer_id}`

Provisioning is idempotent by public key and name. A retry returns the existing
peer and address, so a lost response does not lose a client secret. The panel
host generates and retains the private key; the Node Agent receives only the
public key and never generates, stores or returns client private keys.

## Current capability status (0.13.82)

- WireGuard is the only active Node Agent protocol driver. It supports peer
  provisioning, list/readback, enable/disable, deletion, traffic counters,
  quota enforcement, expiry enforcement, startup reconciliation and periodic
  monitoring every 10 seconds.
- Paid WireGuard orders are integrated with the manager sales flow. The panel
  generates the client keypair, keeps the private key encrypted on the panel
  host, journals the exact keypair/limits before the remote write, and returns
  a .conf profile through the Telegram order-delivery flow. Customers can
  request the profile again from their account card.
- Renewal resets cumulative usage and establishes the current kernel counters
  as a baseline. Top-up raises the cumulative quota ceiling without resetting
  usage or changing the existing expiry. Both operations verify the remote
  peer before local order finalization and reuse the operation journal on retry.
- OpenVPN certificate/client lifecycle and SSH/Linux-user lifecycle are not
  implemented. The capability endpoint reports both as unavailable; they must
  not be enabled in the registry or advertised as working.
- Node Agent sales for representative-owned nodes are not yet enabled.
- The installer does not create the WireGuard server interface or configure
  routes, IP forwarding, NAT, DNS forwarding or external firewall policy. Those
  must be configured and tested on the node before customer use.
- Automated tests use mocked Node Agent clients. A real separate-node end-to-end
  test is still required before production use.

## systemd hardening template

A unit template is provided at `deploy/multi-bot-node-agent.service`. Review
its paths and WireGuard interface before installation. It runs under a dedicated
unprivileged account and grants only `CAP_NET_ADMIN` for the required WireGuard
operations. Create the account, directories, environment file and certificate
permissions explicitly; do not enable the service until the interface, source
CIDR, TLS files and firewall policy have been verified.

## Multi-Bot node registry (0.13.38)

The bot server can register multiple independently hosted Linux Node Agents. Each record stores a unique node ID, HTTPS URL, encrypted bearer token, local PEM CA/certificate path, pinned SHA-256 peer-certificate fingerprint, supported-protocol allowlist and enabled state. Secrets are never returned by list operations. A disabled node cannot be used to construct a client. The first registry release permits only the WireGuard capability because OpenVPN and SSH account lifecycle operations are not implemented yet.

Register nodes in **Web Admin → Node Agents**. The PEM certificate must be present on the bot server at an absolute path and its SHA-256 fingerprint must match the certificate served by the agent. Use a dedicated node token, exact bot-server source IP in the agent CIDR allowlist and host firewall, and HTTPS only. The connection test is read-only and checks health plus advertised capabilities. Telegram admin can list, inspect, enable/disable and run the same read-only test; credentials are entered only through the authenticated web admin, not Telegram chat.


## Automated node installation

For a separate Ubuntu/Debian node with an already active WireGuard interface, use the repository's `install-node-agent.sh` script. It generates a node-specific TLS certificate and 32-byte bearer token, creates a dedicated service account and systemd service, and does not change firewall or WireGuard configuration. See `docs/INSTALL_NODE_AGENT.md`. Node IDs in the bot registry are limited to 32 safe characters so Telegram admin callbacks remain within Telegram's callback-data limit.


## WireGuard peer state operations

The agent supports per-peer enable/disable. A disabled peer remains in the agent's SQLite registry but is removed from the live WireGuard interface; startup reconciliation does not re-add disabled peers. Re-enable reapplies the stored public key and allowed IP. Multi-Bot verifies the peer identity and reads the state back before changing the local account status. Quota top-ups and expiry enforcement are supported by the current Node Agent release; see the current capability section above.


## Quota and expiry enforcement

For provisioned peers the Node Agent samples `wg show <interface> transfer`
every 10 seconds, persists cumulative received/sent bytes, and disables peers
when their quota ceiling or expiry timestamp is reached. A top-up raises the
cumulative quota ceiling without resetting consumption or changing expiry.
Renewal updates the expiry and quota, resets cumulative usage, and establishes
the current kernel counters as the new baseline. The authenticated peer PATCH
endpoint accepts either an enable/disable request or quota/expiry updates.


## Independent node installation

From a clean Ubuntu/Debian node that already has an active WireGuard interface,
run the installer from this repository:

```sh
curl -fsSL https://raw.githubusercontent.com/amiinnoriizade-lang/multi-bot-amin/feature/multi-panel-installer-v2/deploy/install-node-agent.sh -o install-node-agent.sh
sudo bash install-node-agent.sh
```

The installer creates a dedicated service user, a TLS certificate, a random
API token (unless one is supplied interactively), a restricted systemd unit,
and a persistent SQLite state directory. DNS values must be valid IP addresses
and custom tokens are restricted to safe environment-file characters. When UFW
is active, the installer adds an allow rule for the panel source CIDR before
starting the service.

It displays the token and certificate SHA-256 fingerprint once. Copy the
certificate to the Multi-Bot host over an authenticated channel, for example:

```sh
scp root@NODE_HOST:/etc/multi-bot-node/agent.crt ./node-agent-NODE_ID.crt
```

Then place it in a protected absolute path on the bot host and register the
Node Agent using its HTTPS URL, token, certificate path and displayed
fingerprint. Never send the token through chat or commit it to source control.
The node's WireGuard interface, routes, forwarding, and NAT must already be
configured and are not changed by this installer.
