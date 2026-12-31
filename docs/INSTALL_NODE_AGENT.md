# Installing a Multi-Bot Node Agent

On a clean Ubuntu/Debian Linux node that already has an active WireGuard
interface, clone or copy the Multi-Bot repository and run:

```sh
sudo bash install-node-agent.sh
```

The installer is intentionally non-destructive: it refuses to overwrite an
existing `/opt/multi-bot-node` installation and does not install, regenerate,
or change WireGuard configuration. It creates a dedicated unprivileged service
account, generates a 32-byte random bearer token and a self-signed TLS
certificate for the supplied DNS name/IP, configures TLS 1.2+, source-CIDR
allowlisting and a systemd service with only `CAP_NET_ADMIN`.

The token is printed once to the root terminal and stored mode 0600 in
`/etc/multi-bot-node/agent.env`. Copy the generated certificate to the bot
server over a secure channel. Register the node in Web Admin → Node Agents
using the HTTPS URL, token, absolute local certificate path and displayed
SHA-256 fingerprint. The fingerprint is of the DER-encoded certificate and
must match exactly.

The script does not change firewall policy. After reviewing your firewall,
allow the agent TCP port only from the bot server's exact source IP/CIDR.
