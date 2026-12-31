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

These share an X-UI compatibility layer. Sanaei is an **external panel endpoint**: Multi-Bot does not install Sanaei/X-UI on the Multi-Bot server. The installer asks for the remote panel URL and API Token, then authenticates with `Authorization: Bearer`. The token is Fernet-encrypted in `.env`; panel username/password are not required. Legacy session login remains available when no token is configured. Forks and versions can differ; support for a driver name is not a guarantee that every fork/version exposes identical behavior.

### Native API drivers
- PasarGuard
- Marzban
- Marzneshin
- Remnawave

Each Native connection has its own immutable instance ID, encrypted credentials and explicit plan mapping. Native account ownership is stored against the exact provider instance; provisioning, renewal, top-up, usage and account actions must not silently fall back to another provider. Native drivers have mocked API-contract and lifecycle tests, but **are not production-ready until staged against the exact real panel versions**.

S-UI, Hiddify Manager, Rebecca, WGDashboard, MikroTik RouterOS and IBSng are not implemented and are not offered as working drivers.

See [Multi-panel architecture](docs/MULTI_PANEL.md) for routing rules and provider-specific limitations.

## Multi-panel installation

Ubuntu/Debian, run as root:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/amiinnoriizade-lang/multi-bot-amin/main/bootstrap.sh)
```

The installer supports:
- One initial X-UI-compatible driver plus any combination of Native drivers.
- Native-only installation without requiring an X-UI endpoint.
- `all` to select all implemented Native drivers and then choose an optional X-UI-compatible default.
- Separate endpoint and API credentials for every selected Native instance. Credentials are encrypted in the local registry; plan mappings must be completed in Web Admin before sales are routed to those instances.

Multiple X-UI-compatible connections can be registered after installation. The initial installer currently chooses one X-UI-compatible default because the legacy router must retain exact provider-qualified Inbound identity.

The installer then configures the Telegram bot and systemd service and invokes the web-admin installer. The web installer accepts administrator usernames/passwords without an artificial length limit; blank values are generated securely. Protect the terminal output containing the generated login details.

## Native-only limitations

Native-only mode hides X-UI-only menu actions and fails closed when an operation requires an X-UI endpoint. Full backup/restore also works without an X-UI endpoint: the archive preserves the SQLite Native-instance registry, encrypted credentials and account ownership links, while skipping X-UI Inbound export/import. Mixed installations still require a configured, empty destination X-UI panel when the archive contains Inbounds. Native-only sales, account lifecycle, representative workflows and upgrades still require the release-gate audit described in the architecture guide. Native provider staging is also required before production use.

## Versioning and security

The current release is recorded in [VERSION](VERSION); changes are listed in [CHANGELOG.md](CHANGELOG.md). Semantic versions are bumped for releases.

- Keep `.env`, the SQLite database, backups, bot tokens, panel credentials and encryption keys private.
- Keep TLS verification enabled.
- Never expose raw provider payloads or subscription secrets in logs or admin summaries.
- Do not retry an uncertain remote mutation blindly; inspect the exact provider instance and reconcile only after checking the actual provider-side state.

## License

MIT. The original MIT copyright/license notice is retained from the source project.
