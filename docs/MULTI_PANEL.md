# Multi-panel architecture

Multi-Bot is a standalone fork of the AminUI sales-bot foundation. The existing sales, Telegram, web-admin, representative, payment, accounting, backup and database modules are retained. The panel boundary is being separated behind `app.panels`.

## Sanaei API Token authentication (0.13.15)

The primary/default Sanaei connection and additional Sanaei connections in the X-UI connection registry can authenticate with an API Token using `Authorization: Bearer <token>`. The installer prompts for a token for each selected Sanaei connection; the web admin form accepts a token when registering an additional Sanaei connection. Tokens are encrypted with the application's Fernet key before storage (the default token is stored as `PANEL_API_TOKEN_ENC`; registry tokens are stored in the encrypted `api_token_enc` column). Raw tokens are never returned by the registry listing or rendered back into the web UI.

For Sanaei, either a Bearer token or the legacy username/password session login can be used. Other X-UI-compatible panel types continue to require username/password. Representative reseller logins remain separate identities and must use the representative's own credentials; a manager API token is never substituted for a reseller login. Existing registry rows are migrated additively and retain their prior username/password credentials.

## Drivers enabled in this release

| Panel | Driver status | Notes |
|---|---|---|
| VPN-UI | Stable (inherited integration) | Existing production code path retained. |
| Sanaei | X-UI compatible | Uses the shared X-UI API contract; verify the installed fork/version before production. |
| 3X-UI | X-UI compatible | Uses the shared X-UI API contract; verify endpoints and features on the target version. |
| Alireza X-UI | X-UI compatible | Compatibility must be checked against the exact release. |
| PasarGuard | Native API driver (staging required) | Per-instance credentials, plan mapping, subscriptions, quota, renewal and account lifecycle. |
| Marzban | Native API driver (staging required) | Per-instance credentials, explicit protocol/inbound mapping, subscriptions, quota, renewal and account lifecycle. |
| Marzneshin | Native API driver (staging required) | Per-instance credentials, service-ID mapping, subscription URLs, quota, expiry and account lifecycle. |
| Remnawave | Native API driver (staging required) | v3.4.11 JWT login, numeric user IDs, squad mapping, subscription URLs, traffic limits and expiry.

## Native integrations (staging only; not production-ready)

PasarGuard, Marzban, Marzneshin and Remnawave now have separate native REST clients and sales adapters behind the encrypted native panel-instance registry. Each configured instance has its own credentials and plan map. Orders resolve to exactly one enabled instance; account links persist the exact instance ID, and the same approval/action workflows are shared by Telegram and web admin. The drivers support native user creation, panel-issued subscription URLs, usage reads, quota top-ups, same-quota renewals, enable/disable and delete.

These native drivers are selectable in the installer and can be registered together, including in a native-only installation. The installer stores each panel's credentials encrypted with an initially empty plan map; administrators complete the exact provider-specific map in the web admin before routing any order. No real PasarGuard, Marzban, Marzneshin or Remnawave staging instance has yet verified the end-to-end API contract. Native instances can be registered/edited in the web admin; Telegram admin can list, enable/disable and test authentication. Managers can assign/revoke Native instances for representatives in both the web admin and Telegram; representatives can create plans only from their assigned enabled instances and mapped provider plans. The Telegram admin reconciliation queue lists unresolved operations and allows a manager to mark an unknown operation as not applied only after checking the exact provider instance; actor and note are audited, linked create/renewal/top-up orders return to review, and no provider mutation or automatic retry is triggered. This does not yet provide automatic reconciliation of successful provider mutations. Real staging remains a release gate. Unmapped plans continue through the existing VPN-UI/X-UI route. Representative orders mapped to a manager-owned native instance are rejected. Renewal preserves the existing quota; quota changes must use the separate top-up order. Do not use these drivers in production until the exact panel release, credentials, provider-specific group, inbound or service mapping, and interrupted-request recovery have been tested on staging. Passing 501 or more CI unit tests does not replace provider staging. PasarGuard is available in the multi-panel installer as a staging-only driver; installer availability does not imply production readiness.

Hiddify Manager, S-UI, Rebecca, WGDashboard, MikroTik RouterOS and IBSng remain roadmap-only. Their API/data models differ from X-UI. The installer does not offer them as working integrations, and the factory fails closed if one is selected manually.

## Driver contract and safety

- A panel driver must implement the operations consumed by `app.service` and the Telegram/web workflows, not just authenticate.
- A driver must validate the panel's API response before reporting an account as created or renewed.
- Unsupported operations must raise a clear error; never return a fake success.
- TLS verification remains enabled by default.
- Panel credentials stay in the local `.env` file with restrictive permissions. The primary Sanaei API token is stored Fernet-encrypted as `PANEL_API_TOKEN_ENC`; the encryption key must be backed up separately.
- A new driver is not considered stable until API contract tests and an end-to-end test against a real panel version pass.

## Install

Run `bash bootstrap.sh` as root on Ubuntu/Debian. The installer accepts a comma-separated selection:
- Select one or multiple currently implemented drivers: VPN-UI, Sanaei, 3X-UI, Alireza X-UI, PasarGuard, Marzban, Marzneshin and Remnawave.
- Every selected panel gets its own endpoint/location prompts and credentials; the installer does not assume that panels share a host or authentication.
- `all` selects every currently implemented driver. The installer configures each selected X-UI-compatible connection independently and also registers every selected Native instance.
- Or choose only Native drivers; a legacy X-UI URL is not required in Native-only mode.
- Hiddify, S-UI, Rebecca, WGDashboard, MikroTik and IBSng are not offered until their drivers are implemented.

For every selected panel, the installer separately asks whether the service is already running on the Multi-Bot host or on another server, then collects that panel's own base URL (scheme, port and Base Path). This is endpoint selection only: the third-party panel must already be installed and reachable; Multi-Bot does not silently install, upgrade or overwrite panel software.

Authentication is driver-specific:
- VPN-UI uses its username/password session login at `/login`.
- Sanaei uses its API Token in `Authorization: Bearer`; the primary token is encrypted in `.env`, and additional connection tokens are encrypted in the panel registry.
- 3X-UI supports the documented scoped Bearer API token (Settings → Security → API Token) or username/password session login; the installer verifies Inbound read access in either mode.
- Alireza X-UI uses its documented username/password session login and X-UI API compatibility checks; do not assume Sanaei/3X-UI Bearer token support.
- PasarGuard supports a native admin API key in `X-Api-Key` (created in **Admin → API Keys**) or username/password at `/api/admin/token`. API-key permissions must cover the required resource actions (users: read/create/update/delete; groups: read) and the applicable scope must include the target users. PasarGuard documents custom resource permissions and Own/All scopes; choose the narrowest role/scope that still covers the bot's managed users. The installer verifies read access to groups and users; write permissions must be granted in the panel. API keys are encrypted at rest.
- Marzban uses admin username/password at `/api/admin/token` (OAuth2 password form) and `Authorization: Bearer <access_token>`. The client obtains a new access token after HTTP 401; no static API-key authentication mode is implemented by this driver.
- Marzneshin uses admin username/password at `/api/admins/token` (OAuth2 password form) and `Authorization: Bearer <access_token>`. The client obtains a new access token after HTTP 401; no static API-key authentication mode is implemented by this driver.
- Remnawave v3.4.x uses admin username/password at `/api/auth/login` and `response.accessToken` as `Authorization: Bearer <JWT>`. If the installation is protected by the official Caddy Auth gate, Multi-Bot can additionally send that gate's `X-Api-Key`; this key only passes the reverse-proxy gate and does not replace the panel JWT.

The installer performs the relevant authentication request before accepting a connection. X-UI-compatible connections also read the Inbound list; native connections are saved only after their driver's authentication and read-only compatibility checks succeed (PasarGuard checks groups and a one-record users read). For every selected native panel, the installer asks for a unique instance ID, endpoint and that driver's credentials. Credentials are encrypted in the local registry. PasarGuard API keys and optional Remnawave Caddy gate keys are encrypted separately from password credentials. Plan maps start empty and must be completed in **Web Admin → Native Panels** before selling through that panel. The sales catalog now has a separate **Add Native Plan** form that creates a local plan using an exact mapped provider plan code (with no X-UI Inbound ID). The Telegram catalog can display/sell such plans, while creating/editing the native plan map remains a web-admin action. The Telegram admin menu can list, enable/disable and test native connections; adding/editing connection credentials remains a web-admin action.

The web installer asks for a custom admin username and password without an artificial length restriction. Leaving either blank generates a cryptographically random value. At the end it prints the web login URL and credentials. Protect that terminal output and keep the `.env` file private.

**Native-only limitation:** the app can start, back up and restore without an X-UI endpoint and fails closed when an X-UI-only operation is attempted. Full backup archives include the SQLite native-instance registry and encrypted account links; native-only backup/restore skips X-UI Inbound export/import entirely. Some legacy admin workflows (such as browsing X-UI Inbounds and creating legacy plans) still require an X-UI-compatible panel; native plan/catalog workflow parity must be completed before native-only installations can be treated as feature-complete. This installer work does not establish real-panel compatibility.

## PasarGuard API contract refinement

The native client now follows the current PasarGuard user schema: `proxy_settings`, required `group_ids`, UTC `expire`, byte-based `data_limit` (where `0` means unlimited), and the documented ID-based read/update/delete routes. It also includes guarded quota top-up and expiry extension helpers that read the existing record and verify that unrelated used-traffic, quota or expiry values remain unchanged. The native client is now used by the opt-in approval and account-management paths described above, but this does not replace real-version staging validation.

### User lookup and subscription delivery

The client supports the documented `GET /api/user/by-username/{username}` route and reads `subscription_url` from the panel's user response. It never constructs a subscription token locally. The quota helper remains read-then-write rather than a provider-side atomic increment. Multi-Bot serializes native mutations per local account with its operation journal; this does not protect against writes made concurrently outside this Multi-Bot instance.


## Optional PasarGuard sales configuration (advanced / staging only)

Keep the normal VPN-UI/X-UI connection settings configured. Then set these additional variables in the local `.env` file:

```dotenv
PASARGUARD_ENABLED=true
PASARGUARD_BASE_URL=https://your-pasarguard-domain
PASARGUARD_USERNAME=admin
PASARGUARD_PASSWORD=...
PASARGUARD_INSTANCE_ID=primary
PASARGUARD_PLAN_MAP_JSON={"vless-10g-1m":{"protocol":"vless","group_ids":[3],"proxy_settings":{"vless":{}}}}
```

Replace the example group ID and proxy settings with the exact IDs and structure from the target PasarGuard installation. Every plan code that may be sold must have an explicit entry, and the protocol must exactly match the order. Missing or mismatched mappings fail before a remote write. Do not reuse the illustrative JSON unchanged.

When enabled, only plan codes listed in `PASARGUARD_PLAN_MAP_JSON` are sent to this PasarGuard instance; unmapped plans continue through the VPN-UI/X-UI route. Representative sales for manager-mapped PasarGuard plans are deliberately blocked. Existing X-UI accounts continue to use their original panel mapping. Disable the feature by setting `PASARGUARD_ENABLED=false`.

Before production use, test create, subscription URL retrieval, traffic read, top-up, same-quota renewal, enable/disable and delete on the exact PasarGuard version, including interrupted requests and recovery of `unknown` journal entries. PasarGuard is available in the multi-panel installer as a staging-only driver; this does not waive the real-panel staging gate.


### Unresolved operation inspection and reconciliation (current)

Administrators can open `/panel-operations` in the web admin panel to inspect pending and unknown provider operations. The page is bounded and deliberately omits request/result payloads and idempotency keys. The Telegram admin queue also exposes unresolved operations. A manager may mark an operation `unknown` as not applied only after checking the exact provider-side account and confirming no remote mutation occurred. The action records the administrator ID and an audit note; for linked create, renewal and top-up operations it atomically returns the order to `review`. Repeating the same confirmed reconciliation is idempotent. Pending operations cannot be reconciled this way. The action never calls the provider and never retries automatically. A separate verified-success recovery flow is not implemented; such cases require manual provider-side review and must not be retried blindly.


### Per-plan PasarGuard routing (0.7.7)

When the optional PasarGuard integration is enabled, **only plan codes explicitly present in `PASARGUARD_PLAN_MAP_JSON`** are routed to the configured PasarGuard instance. Unmapped plan codes continue through the existing VPN-UI/X-UI route, including the existing inbound-to-panel mapping. A mapped plan must match its configured protocol or approval fails before a provider write. A manager-owned PasarGuard route is not implicitly available to representatives; representative orders using a mapped plan are rejected before provisioning, while their unmapped plans retain the existing representative VPN-UI route. This is per-plan routing between the configured PasarGuard instance and the existing VPN-UI routing system; multiple independently credentialed PasarGuard instances and representative-specific native PasarGuard instances are not yet implemented.


### Native panel instance registry (0.7.8)

A separate encrypted `native_panel_instances` registry is available for independently credentialed native providers. Each record has an immutable instance ID, panel type, HTTPS endpoint, username, Fernet-encrypted password, enabled state and its own plan mapping. The registry accepts only the separately implemented PasarGuard, Marzban, Marzneshin and Remnawave drivers; unimplemented panel types are rejected rather than being treated as compatible. Plan resolution is exact and fails closed if a plan is mapped to multiple enabled instances or the order protocol does not match. Disabling an instance removes it from new-order resolution but does not delete historical records or account ownership. The registry is now wired into order creation, renewals, top-ups, usage reads and enable/disable/delete operations. Historical single-instance PasarGuard accounts retain a narrow compatibility fallback only when their stored instance ID matches the configured legacy ID and no registry record exists.


### Native instance routing integration (0.7.9)

Mapped new orders now resolve their plan against the encrypted native instance registry. The selected instance's credentials and plan map are used for provisioning, and its immutable instance ID is stored with the resulting account. Native account renewals and enable/disable/delete operations use that persisted instance identity, so credentials from another configured panel are never substituted. Historical accounts created through the legacy environment configuration retain a narrow compatibility fallback only when the stored instance ID matches the configured legacy instance and no registry entry exists. Representative sales remain blocked for manager-owned native PasarGuard instances. Registry integration still requires real staging verification before production enablement.


### Native Marzban driver (0.8.0)

The Marzban driver is a separate implementation and does not reuse X-UI or PasarGuard payloads. It uses OAuth2 password authentication at `POST /api/admin/token`, native user routes `POST /api/user`, `GET /api/user/{username}`, `PUT /api/user/{username}` and `DELETE /api/user/{username}`. Usernames are validated and URL-encoded. The plan map must explicitly define the protocol's proxy settings and at least one inbound tag; implicit "all inbounds" and periodic quota-reset strategies are intentionally rejected so top-ups have predictable cumulative-quota semantics.

Quota is stored in bytes. Top-up reads the current user, increases the configured data limit, then verifies that used traffic and expiry did not change. Renewal uses calendar-month expiry and verifies quota and used traffic remain unchanged. A provider-reported expired user may be reactivated by renewal, but an administrator-disabled user remains disabled; the adapter never unconditionally changes status to active. The adapter rejects finite top-ups for unlimited-quota users and rejects renewal for unlimited-expiry users rather than guessing a new expiry. Subscription URLs are taken only from Marzban's response/readback.

This driver has API-contract unit tests using mocked HTTP responses. **This is not a real-panel staging result**: production readiness still requires testing against the exact deployed Marzban version, including user creation, subscription delivery, traffic read, top-up, renewal, enable/disable, deletion, and uncertain-write recovery.


### Native panel administration surfaces

The web admin route `/native-panels` supports creating and editing an instance, replacing its API password (the old password is never shown), viewing non-secret metadata, enabling/disabling and testing API authentication. Instance ID, driver type and endpoint are immutable after creation so existing accounts cannot silently be redirected to another provider; create a new instance to connect another endpoint. The Telegram admin menu supports listing instances, opening details, toggling enabled state and testing API authentication. Telegram does not collect API passwords or raw plan-map JSON; those sensitive setup tasks remain in the authenticated web admin.


### Native Marzneshin driver (0.9.0)

Marzneshin has a separate native adapter; it does not reuse Marzban endpoints or payloads. The current upstream API uses admin username/password authentication at `POST /api/admins/token`, then user operations under `/api/users`. Its user model is service-oriented: each plan mapping must explicitly list numeric `service_ids` already configured in Marzneshin. A service determines the inbounds available to that user; Multi-Bot does not guess inbound tags or create services automatically.

Plan maps require `protocol`, unique positive `service_ids`, `expire_strategy` (`fixed_date` or `never`) and `data_limit_reset_strategy=no_reset`. User creation uses the panel's native expiry model (`expire_date` for fixed-date users) and reads the real `subscription_url` from the API response. Top-up increases `data_limit` while checking used traffic and expiry are unchanged. Renewal extends fixed-date expiry by calendar months while checking quota and usage are unchanged. Unlimited-expiry accounts are not renewed; unlimited-quota accounts cannot receive a finite top-up through this operation.

The web admin can register Marzneshin instances in the same encrypted registry as the other native drivers. This adapter currently has mocked API/lifecycle tests only. It is not production-ready until staging against the exact Marzneshin release verifies token auth, service permissions, user create/read/modify/enable/disable/delete, returned subscription URL, usage, quota, expiry, and interrupted-request recovery. Marzneshin is AGPL-3.0; Multi-Bot does not copy its implementation code, and any future code reuse must preserve license obligations.


### Provider-neutral account status and reconciliation (0.10.0)

Native provider user records are normalized by `app/panel_status.py` into a conservative common shape: active, disabled, expired, quota exhausted, pending, error or unknown; used/limit/remaining bytes; expiry timestamp; and online state. Online is shown only when the provider explicitly returns a boolean online field. A last-seen timestamp is not treated as proof of a current connection. Unknown or malformed values remain unknown rather than being guessed.

Customer Telegram account cards show both the local sales-account status and the current native-provider status when a native account link exists. The local status is not silently rewritten from a provider read.

The operation journal now stores exact native panel type/instance routing metadata for new create, renewal, top-up and account-state writes. The unresolved-operations page exposes only an allowlist of panel type, instance ID and provider user ID to help an administrator find the matching provider record. Raw request/result JSON, subscription URLs, credentials and idempotency keys remain hidden. This page is still read-only: it does not retry, mark operations successful/failed, or mutate the provider. Administrators must verify the provider record before any manual resolution.


### Native Remnawave v3.4.11 driver (0.11.0)

The Remnawave adapter targets the v3.4.11 OpenAPI contract published with the official Remnawave API Go SDK. Authentication uses `POST /api/auth/login` with the Remnawave superadmin username/password and the returned `response.accessToken` as a Bearer JWT. This adapter does not treat an API-token string as a login credential. User operations use numeric provider user IDs; username lookup is a separate endpoint.

The create-user mapping uses `POST /api/users` with `username`, `expireAt`, `trafficLimitBytes`, `trafficLimitStrategy=NO_RESET`, and the configured `activeInternalSquads` and/or `externalSquadUuid`. The user response supplies the numeric `id` and panel-issued `subscriptionUrl`. The configured Squad must be created beforehand and must expose only the protocol expected by the mapped Multi-Bot plan. The adapter currently accepts only VLESS, Trojan and Shadowsocks plan labels; other protocols fail closed rather than being assumed compatible.

Top-up uses `PATCH /api/users` to increase `trafficLimitBytes`, then reads the user again and verifies the used traffic and expiry were preserved. A user with status `LIMITED` is reactivated after a verified quota increase; disabled or expired users are not silently enabled. Renewal uses the same update endpoint to set a calendar-month `expireAt`, preserving traffic limit and used traffic. If the account was expired, renewal changes its status to `ACTIVE`; disabled users remain disabled. Enable/disable and delete use the documented numeric-user-ID action routes. Only `NO_RESET` traffic plans are supported for cumulative top-ups. The API requires `expireAt`, so unlimited-duration plans are not supported by this adapter.

The implementation is based on the official v3.4.11 OpenAPI contract: https://github.com/rwx-core/remnawave-api-go/blob/main/openapi-3.4.11.json . The panel project is AGPL-3.0; this integration is an independent API client and does not copy its implementation. Mocked contract tests do not establish compatibility with every Remnawave version. Verify the exact deployed version, Superadmin login, Squad permissions, generated subscription URL, quota, expiry, enable/disable and deletion on an isolated staging panel before production.


### Native expiry normalization

All native create and renewal paths now use `app/native_expiry.py` to normalize provider expiry fields into UTC epoch milliseconds before writing the local account row. It understands PasarGuard/Marzban `expire`, Marzneshin `expire_date`, and Remnawave `expireAt`; numeric epoch seconds and milliseconds are distinguished. Missing/zero means unlimited, while malformed non-empty values fail the order rather than silently recording an unlimited local account.
