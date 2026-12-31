# Multi-Bot: panel authentication, Telegram integration and feature parity

This document distinguishes three different things which must never be conflated:

1. **Multi-Bot's own Telegram bot** — one bot token from BotFather, configured once during Multi-Bot installation. This bot is the common customer/admin interface for every connected panel.
2. **A panel's built-in Telegram bot** — an optional bot owned/configured by that panel. It is not the API credential for Multi-Bot and should normally remain disabled when Multi-Bot is the central bot.
3. **Panel API authentication** — the credentials Multi-Bot uses to call the panel's HTTP API. This is different from either Telegram bot token.

Multi-Bot must not ask for a different Telegram bot token for every panel. It must ask for the panel's API credentials only, then route all customer/admin Telegram actions through Multi-Bot's single bot token.

## Upstream integration findings

| Panel | Built-in Telegram feature | Multi-Bot API authentication | Current implementation status |
|---|---|---|---|
| VPN-UI (the current VPN-UI integration) | No reliable upstream Telegram-bot contract has been confirmed for the exact VPN-UI build in this repository. Do not assume it is Sanaei. | Existing session login using panel username/password at `/login`; panel API calls then use the session cookie. | Existing X-UI-shaped driver; verify exact fork/version and operations on staging. |
| Sanaei / MHSanaei 3x-ui | Yes. Panel bot has its own BotFather token, admin chat IDs, reports, alerts, backups, and customer self-service. | Preferred external automation method is a panel API token from Settings → Security → API Token, sent as `Authorization: Bearer <token>`. Cookie login is also documented. | Multi-Bot driver supports Bearer API token and legacy username/password session login; the installer offers both modes and encrypts the token. Installer must ask for token in token mode and must not silently POST `/login` with blank credentials. |
| Upstream 3X-UI | Yes. Same upstream Telegram bot feature set: bot token, admin IDs, report schedule, event alerts, backups, user self-service. | Scoped API token/Bearer auth is documented for API clients (Settings → Security → API Token); session cookie login also exists. | Current compatibility driver is shared with Sanaei; validate token scope and exact API schema against the installed 3X-UI version before enabling sales. |
| Alireza X-UI (`alireza0/x-ui` fork) | The upstream fork documents an integrated bot with admin/client features, reporting, backups and notifications. | The fork documents `/login` and `/xui/API/inbounds` endpoints; current client uses the X-UI session/cookie contract. Do not assume Sanaei's Bearer-token endpoint exists in this fork. | Shared X-UI-compatible driver is provisional until the exact fork release passes its own contract tests. It is not Alireza S-UI. |
| PasarGuard | Yes. Its Telegram settings support BotFather token, webhook or long-polling, optional webhook URL/secret and proxy, Mini App login, and admin-only mode. | Native admin API key in `X-Api-Key`, or admin username/password exchanged at `/api/admin/token` for a Bearer access token. API-key scopes must cover the operations Multi-Bot performs. | Native API client and sales adapter exist; API-key mode is encrypted at rest. The current installer checks read access to groups/users; write permissions and real mutations still require staging validation. |
| Marzban | Yes. Built-in bot is configured with `TELEGRAM_API_TOKEN`, `TELEGRAM_ADMIN_ID`, and optionally `TELEGRAM_PROXY_URL`. | Admin username/password exchanged at `POST /api/admin/token` using OAuth2 password form; use the returned Bearer access token. | Native client and sales adapter exist. No static API-key mode is implemented by this driver. |
| Marzneshin | Yes. Environment configuration documents `TELEGRAM_API_TOKEN`, comma-separated `TELEGRAM_ADMIN_ID`, optional logger channel and proxy. | Admin username/password exchanged at `POST /api/admins/token`; use the returned Bearer access token. | Native client and sales adapter exist. No static API-key mode is implemented by this driver. |
| Remnawave | Telegram notifications are supported through a bot token and separate notification targets for users, nodes, CRM, service and other events. Telegram OAuth is dashboard authentication, not a full admin management bot. | Preferred machine-to-machine auth is the API Token created in Remnawave Settings → API Tokens, sent as `Authorization: Bearer <token>`. Admin username/password → `POST /api/auth/login` → JWT remains a compatibility mode. If protected by Caddy Auth, also send its separate `X-Api-Key` gate credential. | Native client and sales adapter support encrypted API Token or JWT credentials; the optional Caddy gate key remains separate. Token access is verified with a users API read request. Notification integration is not a substitute for Multi-Bot's own Telegram command handlers. |
| Alireza S-UI (`alireza0/s-ui`) | No built-in full management bot is provided by the upstream project; bot integrations are third-party projects. | Separate frontend session API at `/api`; external application REST API at `/apiv2`, authenticated with a panel-generated token in the `Token` header. The base path matters (default example `/app/apiv2`). | Not the same product as Alireza X-UI. It remains planned and must receive its own driver and API contract tests before selection is enabled. |
| Hiddify Manager | Separate Telegram/API model; do not infer compatibility from X-UI. | Must be assessed against the exact supported Hiddify API version. | Planned; not selectable as an implemented driver. |
| Rebecca | No verified upstream contract recorded here. | Must be researched against the exact project/release. | Planned; not selectable. |
| WGDashboard | Not an Xray user-management panel; WireGuard peer model differs. | Must use its own documented API/authentication. | Planned; not selectable. |
| MikroTik RouterOS | RouterOS has its own automation/API model; not a VPN panel bot contract. | RouterOS API credentials/certificates and permissions need a dedicated driver. | Planned; not selectable. |
| IBSng | Legacy RADIUS/PPPoE-oriented management model. | Must use its supported API/RADIUS integration, not X-UI login. | Planned; not selectable. |

## Correct single-bot architecture

- The installer asks once for Multi-Bot's BotFather token and administrator Telegram IDs.
- The installer then asks for each selected panel's endpoint and that panel's own API authentication material.
- Local and remote panel placement are connection metadata only; both use the same verified API driver. Multi-Bot must not install or modify a panel service unless the user separately selects an explicit panel-install workflow.
- Built-in panel Telegram bots remain optional. Enabling them is not required for Multi-Bot and can create duplicate notifications or competing customer interfaces.
- Multi-Bot owns customer identity, orders, payments, representative access, catalog, support and audit trail. Panel APIs remain the source of truth for remote VPN account state, traffic, expiry and subscription links.
- Each panel instance must have its own connection ID, endpoint, encrypted secrets, API mode, protocol/service mapping, health state and operation journal.
- Every order/account must persist its exact provider and instance identity. Never route a renewal/top-up/delete to another panel merely because usernames or numeric IDs match.

## Feature-parity contract

The goal is that the same Multi-Bot product features work regardless of the selected panel, through a provider capability interface. It does **not** mean every panel exposes identical low-level functions. When an upstream panel lacks a capability, Multi-Bot must show it as unavailable for that exact connection and explain why; it must never simulate success.

Required common workflows:

- Customer: browse plans, buy, pay, receive provider-issued subscription/configuration, view account state and usage, renew, request quota top-up, contact support, referral/rewards where enabled.
- Admin: manage all connected instances, plans/mappings, users/accounts, orders, payments, discounts, trial policies, announcements, support, representatives, staff, reports, backup and audit.
- Representative: isolated assigned panel instances and plan mappings; own prices/discounts/payment methods/customers/orders/commission/settlement according to permissions. Native-panel representative sales must not be rejected just because the provider is not X-UI.
- Account lifecycle: create, lookup, list/search, enable/disable, delete, renew, add quota without resetting used traffic or changing expiry, fetch subscription/config, read expiry/status/traffic, reconcile ambiguous timeouts.
- Monitoring: health, protocol and service availability, online state and live speed only where the provider has an authoritative endpoint. Unsupported live metrics must display “not provided by this panel,” not a fabricated zero.
- Web and Telegram parity: any admin/representative operation available in one interface must have a usable equivalent in the other, or be explicitly documented as a secure web-only credential/configuration task. Passwords/API keys must never be requested or echoed in Telegram chat.

## Known gaps identified in current branch review

These are real gaps, not completed features:

1. The native Telegram admin menu can list, enable/disable, test, map plans and add native catalog plans, but it does not yet expose the full native user/account operations available through the X-UI account menus.
2. Native representative instances can be assigned, but the main purchase flow currently rejects a representative buying a manager-catalog Native plan instead of resolving a representative-assigned native instance and its plan mapping.
3. The native adapters currently provide a narrower lifecycle surface than the full VPN-UI/X-UI driver. Per-provider support for online state, live per-user speed, server metrics, backups, bulk import, and all protocol configuration formats has not been proven equivalent.
4. The web Native panel page still relies on JSON plan-map entry for several providers; it needs guided discovery/pickers for PasarGuard groups, Marzban inbounds, Marzneshin services and Remnawave squads, plus a capability/health display.
5. The X-UI-family driver is shared by VPN-UI, Sanaei, upstream 3X-UI and Alireza X-UI. These must have separate version-aware compatibility checks and tests; a shared class must not be treated as proof that all forks support the same API token, Telegram or client endpoints.
6. No real-panel staging has yet established full create/renew/top-up/disable/delete parity across all providers.

## UI identity

Multi-Bot has a separate visual identity from aminui-sales-bot: a dark RGB control-room look, cyan/violet/magenta animated orbital geometry, a dedicated split-screen login, and Multi-Bot-specific browser theme storage. Keep the product name, login copy, logo and visual components independent; do not reuse AMIN SALES branding defaults.

## Primary upstream references

- [Sanaei 3x-ui API authentication](https://docs.sanaei.dev/docs/reference/api/authentication/) — Bearer token and cookie session authentication.
- [PasarGuard Telegram settings](https://docs.pasarguard.org/en/panel/settings/) — Bot token, webhook/long-polling, Mini App and admin-only mode.
- [PasarGuard API Keys](https://docs.pasarguard.org/en/panel/api_keys/) — create/revoke keys, permission inheritance/custom permissions, `X-Api-Key` header.
- [PasarGuard Admin Roles](https://docs.pasarguard.org/en/panel/admin_roles/) — resource permissions and Own/All scopes.
- [Marzban upstream README](https://github.com/Gozargah/Marzban/blob/master/README.md) — `TELEGRAM_API_TOKEN`, `TELEGRAM_ADMIN_ID`, integrated bot and backup service.
- [Marzneshin upstream environment example](https://github.com/marzneshin/marzneshin/blob/master/.env.example) — `TELEGRAM_API_TOKEN`, admin IDs, logger channel and proxy.
- [Remnawave upstream environment variables](https://github.com/remnawave/panel/blob/main/docs/install/environment-variables.md) — notification bot token and separate chat/thread destinations.
- [Alireza X-UI upstream repository](https://github.com/alireza0/x-ui) — built-in Telegram bot, session login and OpenAPI/API routes.
- [Alireza S-UI API documentation](https://github.com/alireza0/s-ui/wiki/API-Documentation) — distinct `/apiv2` Token-header REST API.
- [Telegram Bot API](https://core.telegram.org/bots/api) — one BotFather-issued token authorizes one Telegram bot identity.
