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

PasarGuard now has a native REST client and an **opt-in sales integration** behind `PASARGUARD_ENABLED=false`. When explicitly enabled, direct manager orders use native PasarGuard user creation; the panel-issued subscription URL is persisted and delivered, and native account usage, top-ups, same-quota renewals, enable/disable and delete operations are routed through the PasarGuard API. These features share the same order approval service for Telegram and the web admin panel.

PasarGuard is still **not selectable in the installer and is not marked production-ready**. No real PasarGuard staging instance has yet been used to verify this repository's API contract end-to-end. The optional integration is currently single-instance and only plan codes explicitly mapped in `PASARGUARD_PLAN_MAP_JSON` route to it. Unmapped plans continue through the VPN-UI/X-UI path. Representative orders using manager-mapped PasarGuard plans are rejected, and a renewal that changes the existing quota is rejected; quota changes must use the separate top-up order. Do not enable it until the credentials, exact panel release, group IDs and per-plan proxy settings have been verified on a staging server.

Marzban, Marzneshin, Hiddify Manager, Remnawave, S-UI, Rebecca, WGDashboard, MikroTik RouterOS and IBSng remain roadmap-only. Their API/data models differ from X-UI. The installer does not offer them as working integrations, and the factory fails closed if one is selected manually.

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

Before production use, test create, subscription URL retrieval, traffic read, top-up, same-quota renewal, enable/disable and delete on the exact PasarGuard version, including interrupted requests and recovery of `unknown` journal entries. The installer intentionally does not offer PasarGuard until this staging gate is passed.


### Unresolved operation inspection (0.7.6)

Administrators can open `/panel-operations` in the web admin panel to inspect pending and unknown provider operations. The page is read-only, bounded to 200 rows, and deliberately omits request/result payloads and idempotency keys. It does not call provider APIs, retry writes, or change journal state. Before resolving an uncertain operation, verify the actual provider-side user/account and order state. Automated reconciliation and safe resolution actions are not implemented yet.


### Per-plan PasarGuard routing (0.7.7)

When the optional PasarGuard integration is enabled, **only plan codes explicitly present in `PASARGUARD_PLAN_MAP_JSON`** are routed to the configured PasarGuard instance. Unmapped plan codes continue through the existing VPN-UI/X-UI route, including the existing inbound-to-panel mapping. A mapped plan must match its configured protocol or approval fails before a provider write. A manager-owned PasarGuard route is not implicitly available to representatives; representative orders using a mapped plan are rejected before provisioning, while their unmapped plans retain the existing representative VPN-UI route. This is per-plan routing between the configured PasarGuard instance and the existing VPN-UI routing system; multiple independently credentialed PasarGuard instances and representative-specific native PasarGuard instances are not yet implemented.


### Native panel instance registry (0.7.8)

A separate encrypted `native_panel_instances` registry is available for independently credentialed native providers. Each record has an immutable instance ID, panel type, HTTPS endpoint, username, Fernet-encrypted password, enabled state and its own plan mapping. The initial registry deliberately accepts only the implemented PasarGuard driver; unimplemented panel types are rejected rather than being treated as compatible. Plan resolution is exact and fails closed if a plan is mapped to multiple enabled instances or the order protocol does not match. Disabling an instance removes it from new-order resolution but does not delete historical records or account ownership. The registry module is the foundation for multi-instance routing; the existing sales approval path still uses the legacy single-instance PasarGuard environment configuration in this release, so do not assume the new registry is already wired into live order creation or account mutations.


### Native instance routing integration (0.7.9)

Mapped new orders now resolve their plan against the encrypted native instance registry. The selected instance's credentials and plan map are used for provisioning, and its immutable instance ID is stored with the resulting account. Native account renewals and enable/disable/delete operations use that persisted instance identity, so credentials from another configured panel are never substituted. Historical accounts created through the legacy environment configuration retain a narrow compatibility fallback only when the stored instance ID matches the configured legacy instance and no registry entry exists. Representative sales remain blocked for manager-owned native PasarGuard instances. Registry integration still requires real staging verification before production enablement.
