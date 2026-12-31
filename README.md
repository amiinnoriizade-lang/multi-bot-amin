# Multi-Bot

**Multi-Bot** is a standalone Telegram sales and management bot with a companion web admin panel and a multi-provider VPN-panel integration layer.

## Included application

The project retains the sales-bot foundation: Telegram customer/admin workflows, web administration, representatives/resellers, seller-specific pricing and catalogs, orders, renewals, customer-selected traffic top-ups, payment workflows, accounting, backups, security controls and automated tests. It is developed independently; the original `aminui-sales-bot` repository and its live services are not modified.

## Panel integrations

### X-UI-compatible drivers
- VPN-UI
- Sanaei
- 3X-UI
- Alireza X-UI

These share an X-UI-compatible API layer, but each connection is configured independently. Every selected panel can be addressed through a service already running on the bot host or through a separate server. The installer asks this location separately for each connection and then requests that driver's own credentials:
- **VPN-UI:** username/password session login through `POST /login`.
- **Sanaei:** API Token with `Authorization: Bearer`; no panel username/password is requested when token authentication is selected.
- **3X-UI:** scoped Bearer API token from Settings → Security → API Token, or username/password session login; the installer validates Inbound read access. **Alireza X-UI:** username/password session login and read-only Inbound API check; do not assume the Sanaei token contract.
A panel selected as local must already be installed and reachable on the bot host; this installer configures the connection and does not silently install, replace or upgrade panel software. Forks and versions can differ, so the exact API is checked before the connection is accepted.

### Native API drivers
- PasarGuard
- Marzban
- Marzneshin
- Remnawave

Each Native connection has its own immutable instance ID, endpoint, encrypted credentials and explicit plan mapping. The installer independently asks whether that panel is on the bot host or a separate host, then performs that driver's own authentication flow before saving it:
- **PasarGuard:** supports its native admin API key (`X-Api-Key`, created in Admin → API Keys; grant the required users/groups permissions) or admin username/password exchanged at `/api/admin/token` for a Bearer access token.
- **Marzban:** admin username/password exchanged at `/api/admin/token` for a Bearer access token (automatic re-login on HTTP 401; no static panel API key mode in this driver).
- **Marzneshin:** admin username/password exchanged at `/api/admins/token` for a Bearer access token (automatic re-login on HTTP 401; no static panel API key mode in this driver).
- **Remnawave:** admin username/password exchanged at `/api/auth/login` for a JWT access token. If the panel is behind Remnawave Caddy Auth, an additional Caddy gate key is sent in `X-Api-Key`; it does not replace the JWT.
Native account ownership is stored against the exact provider instance; provisioning, renewal, top-up, usage and account actions must not silently fall back to another provider. Native drivers have mocked API-contract and lifecycle tests, but **are not production-ready until staged against the exact real panel versions**.

S-UI, Hiddify Manager, Rebecca, WGDashboard, MikroTik RouterOS and IBSng are not implemented and are not offered as working drivers.

See [Multi-panel architecture](docs/MULTI_PANEL.md) for routing rules and provider-specific limitations, and [panel Telegram integration + feature parity](docs/PANEL_TELEGRAM_AND_FEATURE_PARITY.md) for the upstream Telegram/API findings, single-bot architecture and known feature gaps.

## Multi-panel installation

Ubuntu/Debian, run as root:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/amiinnoriizade-lang/multi-bot-amin/feature/multi-panel-installer-v2/bootstrap.sh)
```

The installer supports:
- Any combination of the currently implemented X-UI-compatible and Native drivers, with one connection wizard per selected panel.
- For each connection, an explicit choice between a panel running on the bot host and a panel running on another server.
- Driver-specific authentication and a real read-only login/API check before the connection is accepted.
- Native-only installation without requiring an X-UI endpoint.
- Separate encrypted credentials and routing identity for every selected connection. Native plan mappings must be completed in Web Admin before sales are routed to those instances.

The local/remote choice configures the endpoint only. The panel software must already be installed and reachable at that endpoint; Multi-Bot does not currently provision third-party panel software as part of its own installation. The initial X-UI-compatible connection remains the legacy default; additional X-UI-compatible connections are independently registered in the panel registry.

The installer asks once for the Multi-Bot BotFather token and administrator Telegram IDs. Individual panels may have their own built-in Telegram bots, but those are separate optional panel features; they are not the API credentials for Multi-Bot and are not required when Multi-Bot is the central customer/admin bot. The installer then configures the Multi-Bot Telegram bot and systemd service and invokes the web-admin installer. The web installer accepts administrator usernames/passwords without an artificial length limit; blank values are generated securely. Protect the terminal output containing the generated login details.

## Telegram architecture\n\nMulti-Bot uses one Telegram bot token for the whole installation. Each panel connection uses its own HTTP API credentials (for example Sanaei Bearer API token, PasarGuard API key, or the documented username/password-to-access-token flow for Marzban and Marzneshin). Do not paste a panel's built-in Telegram bot token into a panel API-token field. See [the full panel-by-panel Telegram/API matrix](docs/PANEL_TELEGRAM_AND_FEATURE_PARITY.md).\n\n## Native-only limitations

Native-only mode hides X-UI-only menu actions and fails closed when an operation requires an X-UI endpoint. Full backup/restore also works without an X-UI endpoint: the archive preserves the SQLite Native-instance registry, encrypted credentials and account ownership links, while skipping X-UI Inbound export/import. Mixed installations still require a configured, empty destination X-UI panel when the archive contains Inbounds. Native-only sales, account lifecycle, representative workflows and upgrades still require the release-gate audit described in the architecture guide. Native provider staging is also required before production use.

## Versioning and security

The current release is recorded in [VERSION](VERSION); changes are listed in [CHANGELOG.md](CHANGELOG.md). Semantic versions are bumped for releases.

- Keep `.env`, the SQLite database, backups, bot tokens, panel credentials and encryption keys private.
- Keep TLS verification enabled.
- Never expose raw provider payloads or subscription secrets in logs or admin summaries.
- Do not retry an uncertain remote mutation blindly; inspect the exact provider instance and reconcile only after checking the actual provider-side state.

## License

MIT. The original MIT copyright/license notice is retained from the source project.
