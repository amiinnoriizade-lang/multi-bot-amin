# Multi-Bot

**Multi-Bot** is a standalone Telegram sales and management bot with a companion web admin panel and a pluggable VPN-panel integration layer.

## Included foundation

This repository carries forward the existing AminUI sales-bot foundation: Telegram bot workflows, web admin, representatives/resellers, seller-specific pricing, plans, orders, renewals, customer-selectable traffic top-ups, payment workflows, accounting, backup/restore, security controls, and automated tests. The original source repository remains separate and is not modified by this project.

## Panel integrations

Currently enabled drivers:

- VPN-UI (existing integration retained)
- Sanaei (X-UI-compatible API driver)
- 3X-UI (X-UI-compatible API driver)
- Alireza X-UI (X-UI-compatible API driver)

PasarGuard has a separate native REST integration for direct sales, subscription delivery, usage, top-up, same-quota renewal and account status/delete operations. It is **opt-in via advanced .env settings only**, not selectable in the installer, and not production-ready until tested against a real PasarGuard release. Representative orders and renewal quota changes are not yet supported on that path. Marzban, Marzneshin, Hiddify Manager, Remnawave, S-UI, Rebecca, WGDashboard, MikroTik and IBSng remain planned. See [Multi-panel architecture](docs/MULTI_PANEL.md) for exact limits and configuration.

> X-UI forks can differ by version and configuration. A shared API driver is a compatibility starting point, not a guarantee that every fork/version supports every operation. Test on a staging panel before production.

## Quick install

Ubuntu/Debian, as root:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/amiinnoriizade-lang/multi-bot-amin/main/bootstrap.sh)
```

The interactive installer configures the bot token, admin Telegram IDs, selected panel driver, panel URL and credentials, encryption key, and systemd service. The web admin installer then configures the web login and reverse proxy.

## Versioning

The project uses semantic versioning. The current bootstrap version is recorded in [VERSION](VERSION), and release notes are kept in [CHANGELOG.md](CHANGELOG.md).

## Security

- Keep `.env` private and backed up securely.
- Never commit bot tokens, panel credentials, encryption keys, database files or backups.
- Keep TLS verification enabled.
- Do not use a planned panel driver in production; the driver factory rejects unsupported drivers instead of pretending success.

## License

MIT. The original MIT copyright/license notice is retained from the source project.
