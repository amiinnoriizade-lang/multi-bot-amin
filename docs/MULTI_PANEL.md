# Multi-panel architecture

Multi-Bot is a standalone fork of the AminUI sales-bot foundation. The existing sales, Telegram, web-admin, representative, payment, accounting, backup and database modules are retained. The panel boundary is being separated behind `app.panels`.

## Drivers enabled in this release

| Panel | Driver status | Notes |
|---|---|---|
| VPN-UI | Stable (inherited integration) | Existing production code path retained. |
| Sanaei | X-UI compatible | Uses the shared X-UI API contract; verify the installed fork/version before production. |
| 3X-UI | X-UI compatible | Uses the shared X-UI API contract; verify endpoints and features on the target version. |
| Alireza X-UI | X-UI compatible | Compatibility must be checked against the exact release. |

## Planned, not yet enabled

PasarGuard now has a native REST client for authentication, read-only compatibility checks, group/user listing, user creation, ID-based modification and deletion. It is deliberately **not selectable in the installer yet**: the sales engine still assumes X-UI-style Inbounds and client records, while PasarGuard manages users, groups and subscriptions. The next integration step must migrate account provisioning, renewals, quota top-ups, status, usage and subscription delivery to this native model, then pass end-to-end tests against a real PasarGuard version.\n\nMarzban, Marzneshin, Hiddify Manager, Remnawave, S-UI, Rebecca, WGDashboard, MikroTik RouterOS and IBSng remain roadmap-only. Their API/data models differ from X-UI. The installer does not offer them as working integrations, and the factory fails closed if one is selected manually.

## Driver contract and safety

- A panel driver must implement the operations consumed by `app.service` and the Telegram/web workflows, not just authenticate.
- A driver must validate the panel's API response before reporting an account as created or renewed.
- Unsupported operations must raise a clear error; never return a fake success.
- TLS verification remains enabled by default.
- Panel credentials stay in the local `.env` file with restrictive permissions.
- A new driver is not considered stable until API contract tests and an end-to-end test against a real panel version pass.

## Install

Run `bash bootstrap.sh` as root on Ubuntu/Debian. The installer asks for one of the currently enabled drivers, Telegram credentials, panel URL and panel credentials. Additional panel connections and per-node routing are a later milestone; this first release selects one panel driver per installation.

## PasarGuard API contract refinement

The native client now follows the current PasarGuard user schema: `proxy_settings`, required `group_ids`, UTC `expire`, byte-based `data_limit` (where `0` means unlimited), and the documented ID-based read/update/delete routes. It also includes guarded quota top-up and expiry extension helpers that read the existing record and verify that unrelated used-traffic, quota or expiry values remain unchanged. This remains a client-layer milestone only; it is not yet a sales-engine adapter and is not installer-selectable.

### User lookup and subscription delivery

The client supports the documented `GET /api/user/by-username/{username}` route and reads `subscription_url` from the panel's user response. It never constructs a subscription token locally. The current quota helper is a read-then-write operation and is not an atomic increment across multiple Multi-Bot workers; production order processing must serialize quota mutations per PasarGuard user before enabling sales.
