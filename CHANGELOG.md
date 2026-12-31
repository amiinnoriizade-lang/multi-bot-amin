## [0.13.84] - 2026-12-31
### Security
- Make customer WireGuard config retrieval read-only: it now looks up the exact stored peer ID/public key instead of calling the provisioning endpoint, so a missing/deleted remote peer cannot be silently recreated by a config-download request.
- Return the public endpoint, DNS and server public key with the authenticated peer-list response for validated client config rendering.
- Refuse config delivery for missing, mismatched, disabled, expired or quota-exhausted peers.
- Add a Node Agent regression test for read-only peer listing and connection metadata.

## [0.13.83] - 2026-12-31
### Fixed
- Correct the paid-order retry regression fixture so the first attempt journals the baseline expiry and the retry simulates a later clock-derived expiry.
### Docs
- Replace outdated first-slice capability notes with the current WireGuard-only Node Agent status, including paid sales, repeat config delivery, quota/expiry enforcement and the remaining OpenVPN/SSH and staging limitations.

## [0.13.82] - 2026-12-31
### Fixed
- Allow a Node Agent create retry to match its original order identity after the provisioning journal has appended the one-time WireGuard expiry and quota, alongside the encrypted keypair.
- Keep the persisted expiry/quota authoritative inside the provisioning adapter while allowing the order-level idempotency lookup to resume the same operation.

## [0.13.81] - 2026-12-31
### Reliability
- Resume interrupted Node Agent renewal/top-up operations with the exact journaled expiry, quota and reset semantics instead of recalculating a changed renewal expiry on retry.
- Validate the unresolved operation's account, node, peer and requested limits before reusing its stored expiry.
- Add a regression test that retries renewal with a later calculated expiry and confirms the original journaled expiry is sent to the node.

## [0.13.80] - 2026-12-31
### Reliability
- Persist the exact WireGuard Node Agent provisioning expiry and quota in the encrypted create-operation journal before any remote write.
- Reuse the same expiry and quota on retries, preventing idempotent peer provisioning from failing because a newly calculated expiry differs after a timeout.
- Fail closed when the journaled expiry has elapsed or its quota no longer matches the paid order.
- Extend the paid-order retry regression test to simulate a changed clock-derived expiry and verify the original expiry is reused.

## [0.13.79] - 2026-12-31
### Reliability
- Reuse matching pending/unknown Node Agent delete and enable/disable operations after interrupted requests instead of creating a new idempotency key and leaving the account permanently blocked.
- Verify unresolved operations match both the intended action and exact node/peer request before retrying.
- Add regression coverage for matching retry reuse and mismatched-action blocking.

## [0.13.78] - 2026-12-31
### Reliability
- Make Node Agent top-up target quota derive from the unfinalized local account volume rather than potentially already-updated remote metadata, preventing a retry after partial success from applying the same top-up twice.

## [0.13.77] - 2026-12-31
### Reliability
- Permit pending/unknown Node Agent renewal and top-up operations to resume using the same idempotency key and exact request after an interrupted remote response or local finalization failure.
- Add a regression test proving renewal retries reuse the existing operation journal.

## [0.13.76] - 2026-12-31
### Security
- Remove the temporary encrypted WireGuard private-key copy from the create-operation journal in the same transaction that stores the encrypted account credential and marks provisioning successful; the account remains the sole durable credential record after finalization.

## [0.13.75] - 2026-12-31
### Tests
- Extend the Node Agent paid-order regression test to retry a journaled create operation and prove the same encrypted private/public keypair is reused without generating a second client identity.

## [0.13.74] - 2026-12-31
### Tests
- Add the required paid-order fixture before journaling the Node Agent create operation, fixing the foreign-key error in the encrypted-key persistence regression test.

## [0.13.73] - 2026-12-31
### Security
- Enforce persisted WireGuard expiry and quota state before restoring peers into the kernel during Node Agent startup, preventing a reboot from briefly reactivating expired/exhausted accounts.
- Add a startup reconciliation regression test for already-expired peers.

## [0.13.72] - 2026-12-31
### Fixed
- Replace the obsolete Node Agent administration message that claimed renewal and top-up were unsupported; those operations now run through the paid-order workflow, while this administrative action remains limited to enable/disable/delete.

## [0.13.71] - 2026-12-31
### Tests
- Correct the encrypted-key retry regression fixture to use a cryptographically matching X25519 private/public keypair and assert that the journal stores only the encrypted private key.

## [0.13.70] - 2026-12-31
### Security and reliability
- Encrypt and persist the panel-generated WireGuard private key in the create-operation journal before contacting a Node Agent.
- Reuse and cryptographically validate the exact same keypair when a paid-order provisioning operation is retried after a timeout or interrupted response.
- Allow a pending/unknown Node Agent create operation to resume idempotently instead of generating an orphan peer or a different client key.
- Add regression tests for encrypted key journaling and public-key derivation.

## [0.13.69] - 2026-12-31
### Hardened
- Validate Node Agent DNS entries as comma-separated IP addresses and restrict custom API tokens to safe environment-file characters.
- Apply the UFW panel-source allow rule before starting the Node Agent service.
- Document authenticated certificate transfer and safe panel-side node registration requirements.

## [0.13.68] - 2026-12-31
### Added
- Add a dedicated, repeatable Node Agent installer for a preconfigured WireGuard node.
- Installer validates the active interface, endpoint, server subnet, panel source CIDR and listen address; generates a high-entropy token and TLS certificate when needed; installs a least-privilege systemd service and applies a UFW source-restricted rule when UFW is active.
- Installer does not reconfigure WireGuard, IP forwarding, NAT, or existing VPN firewall rules.

## [0.13.67] - 2026-12-31
### Updated
- Advertise WireGuard provisioning, limit updates, traffic counters, quota enforcement and expiry enforcement in the Node Agent capability response.
- Correct the Node Agent sales module documentation to reflect the implemented WireGuard lifecycle.

## [0.13.66] - 2026-12-31
### Security
- Restrict top-up finalization for locally expired accounts to exact Node Agent-linked accounts whose time expiry is still valid; ordinary VPN-UI/native accounts cannot use the Node Agent quota-exhaustion exception.

## [0.13.65] - 2026-12-31
### Fixed
- Import the panel-operation failure finalizer used by Node Agent renewal/top-up reconciliation.
- Supply a complete account fixture to the limit-update regression test.

## [0.13.64] - 2026-12-31
### Fixed
- Mark Node Agent renewal as a remote write before issuing the limit update, ensuring an uncertain response locks the paid order instead of releasing it for an unsafe retry.

## [0.13.63] - 2026-12-31
### Tests
- Add regression coverage for Node Agent renewal limit updates, exact peer identity verification, and persisted account mapping metadata.

## [0.13.62] - 2026-12-31
### Fixed
- Permit the customer renewal callback to load expired Node Agent accounts so quota-expired or time-expired WireGuard peers can be renewed through their exact assigned Node Agent plan.

### Documentation
- Clarify Node Agent transfer-counter sampling, quota enforcement, top-up and renewal behavior.

## [0.13.61] - 2026-12-31
### Added
- Support Node Agent WireGuard renewal and traffic top-up using authenticated, verified remote limit updates.
- Renewal extends expiry, resets usage against a fresh kernel-counter baseline, and reactivates a quota/expiry-disabled peer.
- Top-up increases the existing cumulative quota ceiling without changing expiry or resetting consumed traffic.
- Allow quota-exhausted Node Agent accounts to purchase top-ups while their time expiry is still valid.
- Reissue updated WireGuard .conf files after renewal/top-up and verify the exact peer identity before changing local account state.

### Documentation
- Document Node Agent quota/expiry provisioning and limit-update API.

## [0.13.60] - 2026-12-31
### Added
- Add authenticated Node Agent quota/expiry update operations, including safe reactivation of expired peers after renewal.
- Support optional usage reset on renewal while preserving the current kernel transfer counters as a new baseline; quota top-ups can extend the existing cumulative cap without resetting usage.

## [0.13.59] - 2026-12-31
### Fixed
- Import the Node Agent paid-order provisioner in its dedicated sales lifecycle regression test module.

## [0.13.58] - 2026-12-31
### Fixed
- Correct indentation in Telegram catalog routing for Node Agent WireGuard plans so the standard VPN-UI fallback remains nested under its native-route branch.

## [0.13.57] - 2026-12-31
### Fixed
- Correct WireGuard provisioning test expiry arguments and remove invalid escaped line continuations in the Node Agent sales test module.

## [0.13.56] - 2026-12-31
### Fixed
- Add the exact-peer Node Agent usage helper used by customer account status and traffic display.

## [0.13.55] - 2026-12-31
### Added
- Add customer-side Node Agent usage/status display from the Node Agent's persisted WireGuard counters.
- Allow customers to re-download their WireGuard .conf from the encrypted private key and exact Node Agent mapping.
- Hide unsupported Node Agent renewal and top-up actions; mark local account expired when the Node Agent confirms expiry.

## [0.13.54] - 2026-12-31
### Fixed
- Route Telegram plan selection for Node Agent WireGuard plans without passing their Node Agent identity into the Native panel resolver.
- Check the exact selected Node Agent for an existing peer username before allowing a WireGuard order to proceed.

## [0.13.53] - 2026-12-31
### Fixed
- Update Node Agent idempotency regression tests to provide the required expiry limit introduced with per-peer enforcement.

## [0.13.52] - 2026-12-31
### Added
- Add manager catalog support for WireGuard plans pinned to an exact registered Node Agent.
- Route paid WireGuard orders to the selected Node Agent, provision peers with purchased quota and expiry, store client private keys only in encrypted account credentials, and atomically finalize provider mapping, account, order and create journal.
- Deliver generated WireGuard .conf files after successful account finalization.
- Validate Node Agent health and WireGuard capability before adding a Node Agent plan.

### Limitations
- Renewal and top-up remain blocked until safe remote limit updates and account lifecycle reconciliation are implemented.
- Representative-owned Node Agent assignment is not enabled yet.

## [0.13.51] - 2026-12-31
### Added
- Persist per-peer WireGuard quota, expiry and cumulative transfer counters on the Node Agent.
- Add a background enforcement loop that samples WireGuard transfer counters, persists cumulative usage across interface counter resets, and removes peers when quota or expiry is reached.
- Prevent expired peers from being re-enabled and expose usage/limit state in the peer API.

### Security and reliability
- Keep the client private key on the panel host; Node Agent provisioning accepts only public key and explicit quota/expiry limits.

## [0.13.50] - 2026-12-31
### Security
- Move WireGuard client key generation to the Multi-Bot panel host. The Node Agent now receives only the client public key and never generates, receives, stores or returns a client private key.
- Make the WireGuard provisioning endpoint idempotent by public key/name, returning the existing peer identity and address after a retried request so a lost response cannot orphan a private key.
- Add panel-side X25519 keypair generation and strict WireGuard client configuration rendering helpers with regression tests.

### Limitations
- Secure provisioning and config helpers are not yet wired into paid-order finalization or encrypted account credential storage. Quota and expiry enforcement remain unavailable; do not sell Node Agent WireGuard plans until those lifecycle controls are implemented and tested.

## [0.13.49] - 2026-12-31
### Fixed
- Correct the Python test's multi-line context-manager continuation in the Node Agent provisioning regression test; the prior test file contained a doubled trailing backslash and failed to import.

## [0.13.48] - 2026-12-31
### Fixed
- Correct the newline passed to `wg pubkey` during one-shot client key generation and assert the exact stdin payload in the provisioning regression test.

## [0.13.47] - 2026-12-31
### Added
- Add authenticated WireGuard one-shot provisioning to the standalone Node Agent: generate a keypair in memory, allocate the next free host address from the configured server subnet, create the peer and return a client configuration over the pinned TLS connection.
- Persist only the peer public key on the node; never store the client private key in the Node Agent database or log it.
- Add an explicit client method that validates the returned peer identity and required configuration fields.
- Add tests for IP allocation, subnet exhaustion and private-key non-persistence.

### Limitations
- This is the Node Agent provisioning API slice only. It is not yet wired into paid-order finalization, encrypted local account credential storage, QR/config delivery, renewal or quota enforcement.

## [0.13.46] - 2026-12-31
### Fixed
- Prevent re-enabling a Node Agent WireGuard account whose stored status is expired or whose expiry timestamp has elapsed.
- Reject expired-account enable attempts before contacting the remote node, and add regression tests for both explicit and timestamp-derived expiry.

## [0.13.45] - 2026-12-31
### Fixed
- Align the Node Agent sales test account fixture with the production account schema by including its status field; the prior CI run correctly exposed the incomplete fixture.

## [0.13.44] - 2026-12-31
### Fixed
- Reject Node Agent enable/disable/delete requests for locally deleted accounts before any remote API call, preventing stale mappings from mutating a peer after deletion.
- Add a regression test proving deleted-account operations fail before contacting the remote node.

## [0.13.43] - 2026-12-31
### Added
- Add persistent WireGuard peer enable/disable operations to the Linux Node Agent API.
- Reconcile disabled peers without restoring them to the live interface after restart.
- Route linked Node Agent account enable/disable through the exact pinned node, verify remote readback, and journal the local state change.
- Add tests for kernel state transitions, restart reconciliation and account-level operations.

## [0.13.42] - 2026-12-31
### Added
- Route deletion of accounts linked to an exact independent Node Agent through its pinned HTTPS client, verify the peer identity and remote absence, and atomically update the account plus operation journal.
- Keep enable/disable, renewal and quota top-ups explicitly unavailable for Node Agent accounts until WireGuard policy and traffic/lease enforcement are implemented.
- Add tests for exact-node deletion, peer-key mismatch fail-closed behavior, local status persistence and unresolved-operation journaling.

## [0.13.41] - 2026-12-31
### Fixed
- Limit Node Agent IDs to 32 safe characters so Telegram callback payloads remain within platform limits.
- Align the standalone systemd unit template with the non-virtualenv installer paths and independent node host layout.

## [0.13.40] - 2026-12-31
### Fixed
- Make the standalone Node Agent installer use the host Python 3 runtime directly; the agent server uses only the standard library, so no unnecessary virtual environment or third-party package installation is required.
- Include the Node Agent installer in CI shell syntax checks and compile the Node Agent package in CI.

## [0.13.39] - 2026-12-31
### Added
- Add an admin-only Web Admin page to register, inspect, enable and disable independent Linux Node Agents; node credentials are submitted only over the authenticated web UI and never through Telegram.
- Add Telegram admin parity for listing, inspecting, enabling/disabling and read-only health/capability testing of registered Node Agents.
- Keep node tests read-only; no WireGuard peer or account mutation is performed by a connection test.

## [0.13.38] - 2026-12-31
### Added
- Add an encrypted multi-node registry for independently hosted Linux Node Agents, with strict HTTPS URL validation, local PEM certificate path validation, SHA-256 certificate pinning, per-node protocol allowlists and enabled/disabled routing state.
- Add read-only node health/capability inspection and safe node listing; bearer tokens are encrypted at rest and omitted from list output.
- Add registry regression tests for secret handling, TLS pin configuration, unsupported protocol rejection, disabled-node fail-closed behavior and idempotent node updates.

### Limitations
- The registry currently enables WireGuard only. OpenVPN and SSH remain unavailable until their agent-side account lifecycle implementations and end-to-end tests are complete.

## [0.13.37] - 2026-12-31
### Security
- Verify the SHA-256 fingerprint of the actual TLS peer certificate on every Node Agent response, in addition to normal certificate validation.
- Add a hardened systemd unit template using a dedicated service account and only CAP_NET_ADMIN for WireGuard operations.
- Add generated-certificate tests for valid peer pinning, mismatch rejection, missing TLS peer data and HTTPS/token validation.

## [0.13.36] - 2026-12-31
### Added
- Introduce an independently implemented Linux Node Agent service with mandatory TLS, bearer authentication, source-CIDR allowlisting, bounded JSON requests, and a fixed operation surface.
- Implement real WireGuard peer create/list/delete against an existing interface, with input validation, idempotent create, SQLite persistence, and rollback if persistence fails.
- Expose explicit capability reporting; OpenVPN and SSH remain marked unavailable until their drivers are implemented.

### Security
- No arbitrary shell execution endpoint, private-key generation/return, arbitrary interface selection, or unauthenticated mutation endpoint.
- Require a 32-character minimum node token, TLS 1.2+, and a configured panel-source CIDR allowlist.

### Limitations
- This is the first Node Agent vertical slice. OpenVPN/SSH lifecycle, quota and expiry accounting, traffic sampling, node registration and web/Telegram integration remain unimplemented and are not advertised as supported.
## [0.13.35] - 2026-12-31
### Added
- Add a narrowly scoped recovery utility for legacy Sanaei top-up order #7 on the isolated test host.
- Reconcile an already-applied 15 GB remote quota without sending a second increment; when remote quota is exactly 10 GB, apply one 5 GB increment and verify quota, expiry, enable state, Inbound identity and non-decreasing traffic counters before finalizing the local order/account.
### Safety
- Require exact order, account, username, panel route, identity, expiry, matched payment and expected 10/15 GB remote state; all mismatches fail closed.
- Journal the recovery with a stable idempotency key and block conflicting prior account/order operations.
- The utility never resets traffic or expiry, never reuses normal approval, and leaves uncertain remote writes locked for read-only reconciliation.

## [0.13.34] - 2026-12-31
### Fixed
- Normalize numeric client IDs returned by Sanaei's independent Clients GET API to strings only in the /clients/update/{email} payload, matching the endpoint's Go clientPayloadWithHwid.id contract.
- Preserve all other client fields, traffic counters, reset settings and expiry values unchanged during the update.

### Tests
- Add regression coverage for numeric and string IDs, preservation of the remaining payload, and rejection of boolean IDs before any remote write.

## [0.13.33] - 2026-12-31
### Fixed
- Always show the customer Telegram “Increase volume” action for active, unexpired accounts with a finite quota, regardless of remaining traffic or whether the live traffic lookup succeeds.
- Keep exact-provider identity and reachability verification in the top-up checkout before an order can be created.

### Tests
- Add a regression test for the account-menu visibility rule, including accounts that still have quota remaining.

## [0.13.32] - 2026-12-31
### Fixed
- Treat manager fixed plans as protocol-level sales catalog entries during renewal; an existing customer's renewal order is always pinned to the original account's panel connection and inbound, regardless of the catalog plan's original inbound/panel selection.
- Remove the requirement to create a duplicate fixed plan for every Sanaei server or inbound. Existing enabled plans with the same protocol can be used to renew the existing account.
- Allow paid quota top-ups at any point while the account is active and unexpired; remove the previous requirement to exhaust all remaining traffic first.
- Keep Sanaei top-ups additive and preserve expiry and existing usage counters; keep renewals bound to the original account identity and inbound.
### Tests
- Add database regression coverage proving a plan defined against a different panel/inbound can renew an account while the resulting order keeps the account's original route.
- Cover Sanaei top-up behavior while quota remains, including preservation of current usage and expiry.
### Validation
- Automated CI and real Sanaei 3.13.5 staging verification required before acceptance. No Production deployment or merge to main.

## [0.13.31] - 2026-12-31
### Fixed
- Route Sanaei 3.13.5 account traffic reads through the independent Clients API (`/panel/api/clients/traffic/{email}`), resolving the stored UUID/password identity to the unique client email first.
- Route Sanaei quota top-ups through `/panel/api/clients/update/{email}`; add quota without resetting usage counters or changing expiry, and verify the resulting quota and expiry.
- Route Sanaei renewals through the independent Clients API; update expiry and plan quota, explicitly reset traffic with `/panel/api/clients/resetTraffic/{email}`, then verify the saved quota, expiry, enabled state and zeroed counters.
- Fail closed on ambiguous identities, wrong Inbound attachment, malformed traffic counters, and quota drift between the local account and Sanaei.
### Tests
- Add mocked Sanaei 3.13.5 lifecycle tests for identity resolution, traffic reads, inbound isolation, top-up preservation and renewal/reset behavior.
### Validation
- Automated CI and real Sanaei staging verification are required before treating renewal/top-up as accepted. No Production deployment or merge to main.

## [0.13.30] - 2026-12-31
### Fixed
- Add a dedicated Sanaei 3.13.5 Clients API adapter: create with JSON `/panel/api/clients/add`, update by client email, and delete by resolving the stored legacy identity to the exact client email and inbound.
- Verify a newly-created Sanaei client can be read back and is attached to the requested inbound before allowing order finalization.
- Keep the legacy inbounds/addClient contract unchanged for VPN-UI, upstream 3X-UI and Alireza X-UI.
### Tests
- Add mocked API-contract tests for Sanaei create, read-back verification, update, delete and fail-closed inbound/identity matching.

## [0.13.29] - 2026-12-31
### Fixed
- Explicitly isolate the legacy VPN-UI config test from inherited PANEL_* settings in the server environment, preventing a Sanaei host configuration from changing the test's target provider.

## [0.13.28] - 2026-12-31
### Fixed
- Read the selected plan's `panel_id` with SQLite row indexing in the Telegram checkout flow; `sqlite3.Row` does not implement `.get()`, which previously aborted orders before reaching Sanaei/Xray provisioning.

## [0.13.27] - 2026-12-31
### Fixed
- Isolate configuration tests from `PANEL_API_TOKEN_ENC` inherited from a server `.env`, preventing test keys from attempting to decrypt a real installation token.

## [0.13.26] - 2026-12-31
### Fixed
- Preserve route-specific HTTP cache directives while applying no-cache defaults to dynamic HTML pages, so the customer portal's stricter private cache policy and its regression test remain intact.

### Validation
- Final CI for this commit is pending.

## [0.13.25] - 2026-12-31
### Fixed
- Persist the Flask session signing secret in a permission-restricted file when WEB_SESSION_SECRET is missing, preventing separate Gunicorn workers or restarts from invalidating each other's signed session cookies and CSRF tokens.
- Disable browser and intermediary caching for HTML session forms so stale login/admin forms cannot be replayed.
- When the login form arrives with a stale or missing CSRF token, rotate the anonymous session and redirect to a fresh login form; authentication is never attempted unless a valid CSRF token is submitted.
- Added regression tests for persistent session-secret reuse, no-cache login pages, and safe stale-CSRF recovery.

### Validation
- Automated CI for this final commit is pending. No production deployment or merge to main has been performed.

## [0.13.24] - 2026-12-31
### Fixed
- Fixed intermittent web-admin CSRF/session validation failures when WEB_SESSION_SECRET is missing: all Gunicorn workers now load the same persistent, permission-restricted fallback key instead of generating independent random keys.
- Added no-store/no-cache response headers to HTML pages so login forms and CSRF tokens are not reused from stale browser caches.
- Added regression tests for shared persistent session-secret generation, restrictive file permissions and login-page cache headers.

### Validation
- CI for this release commit must pass before applying the updater on the test server.
- No Production deployment or merge to main.

## [0.13.23] - 2026-12-31
### Fixed
- Native Remnawave connections now prefer the panel-issued API Token in Authorization: Bearer; the installer and web/Telegram connection tests perform a real users API read rather than treating token presence as verification. Admin JWT remains an explicit compatibility option, and API-token failures never fall back to password login.
- Customer Telegram top-up quantity revalidation now reads usage from the exact Native provider instance instead of incorrectly falling through to an X-UI client.
- Native account renewals now take precedence over representative X-UI catalog routing, allowing representative-owned Native accounts to renew against the same assigned provider instance.
- Added manager and representative online-gateway payment choices to Telegram top-up checkout, alongside existing card and representative crypto methods.

### Validation and limitations
- Automated CI for the final 0.13.23 commit is pending. Mocked provider tests and regression tests cover the changed routing/authentication; real-provider staging is still required.
- No Production deployment, merge to main, or operation on other projects/servers was performed.

## [0.13.22] - 2026-12-31
### Added
- Added Remnawave's native API Token authentication using the Bearer token created in Remnawave Settings → API Tokens; administrator JWT login remains available as a compatibility mode.
- Reused the encrypted native credential vault for Remnawave API tokens; API tokens are never exposed in registry listings and the optional Caddy Auth key remains a separate X-Api-Key header.
- Updated the installer and web admin to offer Remnawave API Token or admin username/password authentication and to verify the credential with a real users API request before accepting the connection.
- Added tests proving token requests do not call the admin login endpoint, do not fall back to password login after 401, and route encrypted tokens to the exact Remnawave instance.

### Validation and limitations
- Automated CI for this commit is pending. No real Remnawave staging credential was available in this repository workflow; provider-specific live verification and lifecycle operations remain part of staging acceptance.
- This change does not merge the Draft PR or deploy to Production.

## [0.13.21] - 2026-12-31
### Added
- Extended encrypted Bearer API-token authentication to upstream 3X-UI, based on the official Sanaei/3x-ui API authentication documentation; 3X-UI now supports API Token or username/password session login.
- Updated the primary installer and additional-panel installer to offer both supported authentication modes for Sanaei and 3X-UI.
- Updated the multi-panel web connection form and connection registry to store 3X-UI API tokens encrypted at rest.
- Kept Alireza X-UI on its own username/password session contract; its token mode is not inferred from Sanaei/3X-UI.
- Added configuration, registry-encryption and client tests for 3X-UI Bearer authentication.

### Validation
- The previous CI run #837 passed with 519 tests on commit `540622de1aa7cb1b9a59bfdd267b66193b96ee00`; the 3X-UI token changes and their new tests require the latest CI run. Real-panel staging remains required.

## [0.13.20] - 2026-12-31
### Added
- Added exact-instance Native username lookup for PasarGuard, Marzban, Marzneshin and Remnawave before accepting a new sale, preventing duplicate checks from accidentally querying an unrelated X-UI server.
- A provider 404 is treated as an unused username; 403, authentication, network and malformed-response errors fail closed and never mark the username as available.
- Added the same exact-provider duplicate check to representative Native plan purchases and manager Native catalog purchases.
- Added tests for existing users, not-found users, permission failures, mismatched provider responses and client cleanup.
- Added primary upstream documentation links to the panel Telegram/API integration matrix.

### Validation
- The dedicated Multi-Bot RGB login and separate browser theme key passed CI on commit `10197ad658d3b015db1eb6bfe0a54b3f91c5650e`: **518 unit tests**, shell syntax and Python compilation.
- The additional Native username lookup tests are included in this release and require the latest CI run to complete. Real-panel staging remains required.

## [0.13.19] - 2026-12-31
### Added
- Added a dedicated Multi-Bot split-screen RGB login experience with animated cyan/violet/magenta orbital artwork, responsive layout and a product identity separate from AMIN SALES.
- Changed Multi-Bot branding defaults and browser theme preference storage so the web UI no longer reuses the AMIN SALES default identity or its local theme key.
- Added a panel-by-panel research matrix distinguishing each upstream panel's built-in Telegram bot/notification feature from the API authentication Multi-Bot itself requires.
- Documented the single Multi-Bot Telegram bot architecture and the common feature-parity contract across connected panel instances.

### Audited requirements and known gaps
- Confirmed that Sanaei/3X-UI exposes a Bearer API-token flow for external automation, while its built-in Telegram bot uses a separate BotFather token and admin chat IDs.
- Confirmed separate built-in Telegram configurations for PasarGuard, Marzban and Marzneshin; these are optional panel-side bots and are not required credentials for Multi-Bot's central bot.
- Confirmed Remnawave Telegram notifications and Telegram OAuth are distinct features; neither replaces Multi-Bot's own customer/admin bot or its JWT API authentication.
- Distinguished Alireza X-UI from Alireza S-UI. S-UI has a separate `/apiv2` Token-header API and remains a planned, separate driver.
- Recorded remaining parity gaps: full native account operations in Telegram, guided provider plan discovery in web admin, live per-user speed/online metrics where supported, representative Native purchase-path audit, and real-panel staging.

### Validation
- Added a web test asserting the distinct Multi-Bot RGB login identity and separate browser theme key. Full CI validation for this release is pending; real-panel staging remains required.

## [0.13.18] - 2026-12-31
### Added
- Added PasarGuard native API-key authentication using the panel's documented `X-Api-Key` header, alongside the existing OAuth2 password login.
- Added encrypted storage for PasarGuard API keys and optional Remnawave Caddy Auth gate keys in the independent native-panel registry.
- Updated the installer and web admin to collect provider-specific credentials; PasarGuard API-key mode no longer asks for a username/password.
- Remnawave requests now send the optional Caddy Auth key in `X-Api-Key` while continuing to authenticate to the panel API with the JWT returned by `/api/auth/login`.

### Authentication contract
- Marzban and Marzneshin continue to use their documented OAuth2 password-token endpoints; the clients reacquire a Bearer access token after HTTP 401.
- A Remnawave Caddy Auth key is a reverse-proxy gate credential, not a replacement for the panel JWT.
- Installer validation for PasarGuard API keys checks group and user read access. Required write scopes must also be granted in PasarGuard for provisioning and lifecycle operations.

### Validation
- Added mocked tests for PasarGuard API-key header behavior, encrypted native-registry storage, and Remnawave Caddy gate header behavior. GitHub Actions run #797 passed: 516 unit tests, shell syntax and Python compilation. Real-panel staging is still required.

## [0.13.17] - 2026-12-31
### Fixed
- Configure the location and endpoint of every selected panel independently, allowing a panel already running on the bot host or on a separate server.
- Replace the misleading Sanaei-only primary endpoint prompt with a panel-specific prompt for VPN-UI, Sanaei, 3X-UI and Alireza X-UI.
- Verify each selected Native panel using its own API login endpoint before persisting its encrypted credentials: PasarGuard, Marzban, Marzneshin and Remnawave.
### Security and compatibility
- Local/remote selection configures only the API endpoint; the installer does not silently install, upgrade or overwrite third-party panel software.
- Native connection setup fails before registry insertion when the provider's authentication check fails.
- Real-panel end-to-end staging remains required; installer login checks do not certify every account lifecycle operation.

## [0.13.15] - 2026-12-31

### Added
- Extended Sanaei Bearer API Token authentication to additional X-UI connection registry entries, not only the primary/default connection.
- The multi-panel installer now requests a Bearer token when Sanaei is selected as an additional connection; the web admin can also register an additional Sanaei connection using a token without manager username/password.
- Added additive encrypted `api_token_enc` storage for registered panel connections. Existing database rows and username/password connections remain compatible.

### Security and compatibility
- Registry listings never expose encrypted token material. Tokens are decrypted only when constructing the exact selected Sanaei client.
- Other X-UI-compatible panel types continue to use username/password. Representative reseller credentials remain isolated and are not replaced with the manager's API token.
- Existing Sanaei token support for the primary/default connection remains unchanged.

### Validation
- GitHub Actions push run #744 passed on commit `14f6033c04cb415858ab2390aadbb815e8ce058b`: **513 unit tests**, Shell syntax and Python compilation all succeeded. Real Sanaei API validation confirms read-only Bearer access (HTTP 200 and a valid Inbound list); no live account mutation has been performed.

## [0.13.14] - 2026-12-31

### Added
- Added Sanaei Bearer API Token authentication for the primary X-UI-compatible connection. API requests, including read and mutation operations, carry the configured `Authorization: Bearer` header and bypass browser-session login.
- The installer now requests a Sanaei API Token and stores it Fernet-encrypted in `PANEL_API_TOKEN_ENC`; the application decrypts it at runtime using `APP_ENCRYPTION_KEY`.
- Retained username/password session authentication as a backward-compatible fallback when no Sanaei API Token is configured.

### Fixed
- Default Inbound discovery and default panel-client creation now pass the configured API token through the shared panel factory.
- Environment restore preserves the destination server's Sanaei token and primary panel connection settings.

### Tests
- Added mocked API-contract tests for token-authenticated Inbound reads and client mutations, verifying that no `POST /login` is sent.
- Added configuration and factory tests for encrypted token loading and Sanaei Bearer header setup.

### Validation and limitations
- GitHub Actions push run #721 passed on commit `773144aead74bd4a697be843d20adb4402e0bf2d`: 508 unit tests, shell syntax and Python compilation all succeeded. The read-only real Sanaei API test returned HTTP 200 and a valid Inbound list; real create/renew/top-up/delete operations have not yet been performed.
- Bearer-token installer support in this release applies to the primary/default Sanaei connection. Additional X-UI registry connections retain their existing username/password credential form until separately migrated.
- This change is not merged and is not deployed to Production.

## [0.13.13] - 2026-12-30

### Fixed
- Marzban renewals no longer force every account to `active`. An administrator-disabled user remains disabled; only a provider-reported `expired` user is reactivated by a successful renewal.

### Tests
- Added regression coverage for disabled, expired and already-active Marzban renewal states.

### Validation
- GitHub Actions validation for this release is pending. Native-provider real-panel staging remains a separate release gate.

## [0.13.12] - 2026-12-29

### Added
- Added an explicit Native panel assignment registry so each representative can be granted access only to selected enabled Native instances.
- Added administrator controls in both the web admin and Telegram bot to assign or revoke enabled Native panel instances per representative.
- Added a guarded Telegram reconciliation queue for unknown Native operations; admins can release an operation for retry only after explicitly confirming in the provider panel that no remote change occurred. The audit actor and note are stored in the operation journal.
- Representative plan creation now supports provider-plan mappings from the representative's assigned Native instances alongside existing X-UI Inbound plans.
- Telegram representative plan creation now offers assigned Native instances and their validated provider plan mappings; customer catalog/order flows use the same stored instance and provider plan identity.
- Native representative plan editing and customer catalog data retain the exact provider instance and provider plan code.

### Fixed
- Native representative sales now validate ownership of the exact assigned instance before creating an order and again before payment approval/provisioning.
- Native provisioning now passes the provider's mapped plan key to the Native adapter instead of the local representative catalog ID.
- Representative Native renewals validate that the account, representative, assigned instance, provider plan mapping, and protocol all match.
- Native representative top-up orders now snapshot the exact account instance and require that instance to remain assigned and enabled.
- Both representative schema migration paths preserve panel ID, Native instance ID, provider plan code, and plan ordering when rebuilding legacy tables.
- Confirmed-not-applied reconciliation now returns every linked Native create, renewal and top-up order from `provisioning_unknown` to `review`; previously the recovery transition covered create orders only.

### Tests
- Added coverage for Native instance assignment isolation, representative Native plan creation, Native order and renewal routing, Native top-up instance pinning, and legacy migration preservation.

### Limitations
- Native representative operations still require a real provider staging run for each supported driver/version before being considered production-ready.
- Administrator assignment/revocation of Native instances is available in both web admin and Telegram. The Telegram unknown-operation queue supports only audited confirmation that a provider mutation was not applied; automatic success reconciliation and retry are intentionally not provided.
- Native provider staging against exact real panel versions remains mandatory; passing mocked/unit tests is not a production compatibility result.

## [0.13.11] - 2026-12-29

### Fixed
- Both database migration paths now preserve representative plan panel routing fields when rebuilding legacy tables to widen the volume-range constraint.
- Legacy migrations retain Native instance IDs, provider plan codes, X-UI panel IDs when present, and representative plan ordering; absent legacy values receive safe NULL/default values.
- Fresh representative-plan schemas now include the same routing and ordering columns as upgraded schemas.

### Tests
- Added a regression test for the shared representative schema migration, verifying Native identity survives a legacy table rebuild.
- Corrected the async database migration fixture to cover the legacy table shape and nullable panel routing.

### Limitations
- Representative Native panel assignment and the complete Native create/renew/top-up payment lifecycle are still in progress. Native representative sales remain fail-closed until ownership, web/Telegram parity, and provider operation routing are complete.

## [0.13.10] - 2026-12-29

### Added
- Added additive Native panel-instance and provider-plan identity columns to representative plan records.
- Representative new-sale orders now persist the exact Native instance ID and provider plan code selected by their plan record.
- Representative renewal orders now require a Native-linked account's plan to target the same immutable panel instance; Native plans cannot be used to renew X-UI accounts.
- Preserved the new identity columns across legacy representative-plan table rebuilds in both database initialization paths.

### Tests
- Added a migration regression test covering legacy representative-plan table rebuilds and subsequent storage of Native instance/provider-plan identity.

### Limitations
- This is persistence and routing groundwork, not a complete Native representative-sales release. Representative-facing Native plan assignment, ownership controls, payment approval/provisioning parity, and real-provider staging validation remain required.
- Existing X-UI/VPN-UI representative flows remain unchanged.

## [0.13.9] - 2026-12-29

### Fixed
- Full migration backups now support Native-only installations without constructing or querying an X-UI client.
- Native-only restores no longer require VPN-UI credentials and skip X-UI Inbound import entirely; mixed/X-UI backups still require a configured destination endpoint when applicable.
- Backup/restore documentation now clarifies which panel data is migrated and the destination requirements.

### Tests
- Added coverage for Native-only environment detection and a complete archive containing the database, saved environment and an empty X-UI Inbound list.
- Existing X-UI backup/restore behavior remains unchanged.

## [0.13.8] - 2026-12-29

### Docs
- Updated the project README to reflect the current multi-panel installer, Native-only mode, implemented driver inventory, exact-instance routing, and remaining production-readiness gates.
- Corrected stale descriptions that still presented Native drivers as planned and described installation as single-panel only.

### Validation
- Documentation-only release metadata update. Runtime validation remains covered by the successful CI run for 0.13.7; real-provider staging and the full Native-only lifecycle audit remain outstanding.

## [0.13.7] - 2026-12-29

### Fixed
- Native-only Telegram menus now hide X-UI-only service, Inbound, trial, and multi-X-UI controls; customer trial entry is hidden when no X-UI panel exists.
- System health no longer reports a false VPN-UI outage for a native-only installation.
- Quota alerts now resolve Native accounts through their immutable `panel_account_links` identity and read usage from the exact provider user. Missing usage data fails closed; X-UI fallback is not attempted for a Native-linked account.
- The quota alert worker receives the configured encryption key explicitly for Native adapter construction.

### Validation
- GitHub Actions validation for these changes is pending. Unit coverage includes Native quota lookup through the exact linked instance; real-provider staging and the complete Native-only lifecycle audit remain outstanding.

## [0.13.6] - 2026-12-29

### Fixed
- Native-only Telegram customer menus no longer advertise X-UI-only trial provisioning.
- Native-only manager menus hide X-UI service management, Inbound discovery, trial Inbound setup, and multi-X-UI connection controls while keeping Native panel management available.
- Centralized native-only mode detection so startup panel selection and Telegram menu visibility use the same environment setting.

### Validation
- GitHub Actions validation for this change is pending. This is UI-path hardening only; a full Native-only lifecycle audit and real-provider staging remain outstanding.

## [0.13.5] - 2026-12-28

### Added
- Added exact Native plan identity to the manager catalog and order snapshots: each plan stores its unique store code separately from the provider mapping key and the exact native panel instance ID.
- Multiple Native instances can now expose the same provider plan key without routing ambiguity, provided each store catalog entry has its own unique catalog code.
- Web and Telegram Native catalog creation now bind the plan to the selected instance. Telegram accepts `catalog_code` and `native_plan_code`; the legacy `code` field remains supported as both values when no separate fields are supplied.
- Native renewals and provisioning resolve the exact stored instance and provider mapping key. Missing or disabled exact mappings fail closed and cannot fall back to X-UI or another Native instance.
- Added additive migrations for Native identity columns on plans and orders; legacy rows retain unique-code resolution and remain fail-closed when their old mapping becomes ambiguous.

### Validation
- GitHub Actions passed all 486 unit tests, shell syntax checks and Python compilation on commit a15d8bd. This is CI validation only; real-provider staging remains separate from CI.

## [0.13.4] - 2026-12-28

### Added
- Added a per-representative VPN-UI connection selector in the manager web panel. Each reseller login can now be verified against the legacy/default endpoint or a specific registered VPN-UI/Sanaei/3X-UI/Alireza X-UI connection.
- Added an additive `panel_id` migration to representative reseller links. Existing links remain on the legacy/default connection (ID 0) without changing their credentials or silently moving accounts.
- Representative balance reads and Inbound discovery now resolve the selected connection and use the representative's own reseller credentials on that endpoint, never the registered panel's manager credentials.
- Added regression tests for exact representative panel selection, use of reseller credentials, legacy route compatibility, and fail-closed behavior for missing or disabled registered panels.

### Fixed
- Prevented representative reseller operations from implicitly using the manager's default VPN-UI endpoint when a different registered panel is selected.

### Validation
- GitHub Actions passed all 481 unit tests, shell syntax checks and Python compilation on commit 83cce1c. This is CI validation only; provider staging is still required before claiming production compatibility.

## [0.13.3] - 2026-12-28

### Added
- Added exact VPN-UI route selection to Telegram manager static-plan and dynamic-service creation/editing; Telegram Inbound listings now identify the owning connection.
- Added Telegram management for registered VPN-UI connections: list/details, enable/disable, API test and Inbound inspection. Trial-account Inbound selection now stores both panel ID and Inbound ID, and trial provisioning writes the exact panel identity to the account.
- Added Telegram editing of native provider plan mappings using validated JSON and manager catalog-plan creation for an enabled native instance; API credentials remain encrypted and are not requested or echoed in Telegram.
- Added Telegram native-plan purchases and same-instance native renewals, plus native usage checks for quota top-up eligibility and subscription delivery in the customer portal.
- Added shared exact-account route resolution for legacy accounts. A uniquely inferred route is persisted as a positive panel ID, or 0 for the explicit legacy default, before traffic/config/account operations.
- Renewal plan selection and order creation now require the exact same VPN-UI server route as the account, even when two servers reuse the same numeric Inbound ID.
- Corrected the driver registry to identify the implemented PasarGuard, Marzban, Marzneshin and Remnawave native adapters as implemented API drivers rather than planned integrations.

### Fixed
- Avoided nested SQLite connections while a renewal transaction is open by resolving panel routes through the existing async database connection.
- Customer portal usage, configuration downloads, account traffic checks and quota alerts now use the account's resolved panel instead of blindly using the default connection. Native accounts use provider-normalized usage and their stored subscription URL.

### Compatibility and limitations
- Existing NULL panel routes are resolved only when the Inbound mapping is unique; ambiguous or disabled mappings fail closed. 0 is the explicit legacy-default route.
- Representative-owned VPN-UI credentials still use their configured reseller connection path; assigning different representatives to different registered VPN-UI instances remains follow-up work.
- Native API credentials and connection records are managed in the web admin; Telegram can inspect/test/toggle instances and edit their plan mappings, but does not collect API secrets.
- Implemented native drivers still require real-panel staging before production compatibility can be claimed. CI does not replace provider staging.
- S-UI, Hiddify Manager, Rebecca, WGDashboard, MikroTik RouterOS and IBSng are not implemented/selectable in this release.
- Representative reseller credentials still use their configured reseller connection path; selecting a different registered VPN-UI instance per representative is not yet supported.

### Tests
- Added regression coverage for transaction-safe route resolution, exact account routing, Telegram catalog/trial routing, native plan-map updates, native same-instance renewal and driver registry accuracy. GitHub Actions passed all 476 unit tests, shell syntax checks and Python compilation on commit 699df331; subsequent documentation-only edits do not change runtime code.

## [0.13.2] - 2026-12-28

### Added
- Extended provider-qualified `panel_id` routing to manager plans, dynamic services and representative plans, matching the existing nullable `panel_id` on orders and accounts; added both async startup and synchronous web-side additive migrations.
- Added fail-closed route resolution. Explicit panel ownership is validated against enabled registry entries and mapped Inbounds; ambiguous or disabled mappings are rejected. `0` represents the explicit legacy default connection; `NULL` remains a legacy/unresolved record.
- Enabled duplicate numeric Inbound IDs across separate VPN-UI connections. Inbound lists now preserve each panel's identity and name, and plan/service selectors submit a composite panel+Inbound selection.
- Manager plan creation/editing and dynamic-service creation/editing now bind to the exact VPN-UI connection. Sales orders inherit the selected panel identity; provisioning, account actions and renewal order creation preserve the source connection.
- Added regression coverage for legacy migration, overlapping Inbound IDs, explicit route selection, no silent fallback to default credentials, order/renewal propagation, and web form panel assignment.

### Compatibility and limitations
- Existing orders/accounts keep their current `panel_id`. Existing catalog rows migrate with `NULL`; a unique Inbound mapping can be resolved safely, but ambiguous or disabled mappings fail closed and require explicit reassignment.
- Multiple VPN-UI/X-UI-compatible connections can now be registered and selected through the web catalog. The installer still offers only one X-UI-compatible choice during initial installation; adding/validating every installer-selected X-UI instance and completing Telegram parity remain follow-up work.
- Representative-owned VPN-UI routing and native-provider routing remain separate paths; do not infer that this change completes every representative/native sales workflow.
- This is not real-server staging or production compatibility verification.

### Tests
- Final CI for the route foundation, plan reassignment, fail-closed allowlist handling and API-outage handling passed 462 tests on the current development branch.

## [0.13.1] - 2026-12-28

### Fixed
- Added a direct entry to the Telegram administrator home menu for managing native panel connections; the existing list, enable/disable and API-authentication callbacks are now reachable without manually crafting callback data.
- Added regression tests that verify the Telegram admin menu exposes the native panel registry and that its callback handlers remain wired.

### Notes
- This does not yet provide Telegram-based creation/editing of native panel credentials; those remain in the web admin.
- Multiple simultaneous X-UI-compatible connections remain blocked until provider-qualified inbound routing is completed.

## [0.13.0] - 2026-12-28

### Added
- Installer now offers a multi-select panel menu for one X-UI-compatible driver plus any combination of native PasarGuard, Marzban, Marzneshin and Remnawave instances; the `all` choice includes every native driver and prompts for the optional X-UI variant.
- Added native-only installation mode; a legacy VPN-UI/X-UI endpoint is no longer mandatory when native API panels are selected.
- Installer stores native panel API credentials encrypted in the native instance registry and allows the plan map to be completed later in the web admin.
- Web installer accepts administrator usernames and passwords without an artificial minimum length; empty values generate cryptographically random credentials.
- Installer prints selected panel endpoints/instance IDs and web login details at completion.
- Added a separate web-catalog flow for native mapped plans; native plans use provider plan codes and do not require a synthetic X-UI Inbound.

### Safety and limitations
- Only implemented drivers are offered; planned integrations are not presented as installable.
- The current installer permits one X-UI-compatible default driver together with multiple native panel types. Selecting multiple X-UI forks at once is rejected because legacy Inbound routing uses provider Inbound IDs as global keys and cannot safely disambiguate overlapping IDs.
- Native panel credentials are encrypted at rest; native plan mappings must be explicitly configured in the web admin before plans can be routed to those instances.
- Native-only installations fail closed for legacy X-UI operations; those operations require an explicitly configured X-UI-compatible connection.
- This change does not constitute real-panel staging or production compatibility verification.

### Tests
- Added coverage for native-only configuration, fail-closed legacy operations, empty legacy Inbound discovery and registration of native panel instances before plan mapping.

## [0.12.1] - 2026-12-28
### Fixed
- Require an exact provider user ID match during unresolved-operation inspection whenever the journal already records that ID; missing provider IDs now fail closed.
- Added regression coverage for provider responses that omit a previously recorded identity.

## [0.12.0] - 2026-12-28
### Added
- Added an admin-only read-only inspection action for pending/unknown native-panel operations.
- Inspections resolve the exact stored panel instance and read the matching provider user by username; Remnawave uses its explicit username lookup endpoint.
- Provider responses are normalized into safe status, online, traffic and expiry fields without exposing subscription URLs or raw API payloads.
- Added regression tests for exact-instance routing, provider identity matching, resolved-operation rejection, safe output and admin-only access.

### Safety
- Inspection never retries or mutates a provider operation and never changes the operation journal.
- No global-credential fallback or cross-instance lookup is allowed; disabled, missing or mismatched instances fail closed.
- The manager must still explicitly reconcile an operation after comparing the read-only result with the intended order. No automatic success/failure resolution is performed.

## [0.11.0] - 2026-12-28
### Added
- Added a native Remnawave v3.4.11 REST client using Superadmin JWT login and the numeric user-ID API.
- Added Remnawave user creation, provider-issued subscription URLs, user lookup, traffic quota top-ups, calendar-month renewal, enable/disable and deletion.
- Added explicit internal/external Squad plan mapping and Remnawave registration in the encrypted native panel registry and web admin.
- Extended provider-neutral account status normalization to Remnawave status, expiry and nested userTraffic fields.
- Added a shared UTC expiry normalizer for PasarGuard/Marzban epoch values, Marzneshin expire_date and Remnawave expireAt; malformed non-empty dates fail closed in create/renewal finalization.
- Added mocked API contract, lifecycle, plan validation, status and exact-instance registry tests.

### Safety and compatibility
- Only VLESS, Trojan and Shadowsocks plan labels and NO_RESET cumulative traffic plans are accepted; all other mappings fail closed.
- Remnawave requires a finite expireAt value; unlimited-duration accounts are not supported by this adapter.
- Squad membership must be configured on the panel in advance; Multi-Bot does not create or infer Squad/inbound topology.
- Remnawave remains staging-only. The implementation targets the v3.4.11 OpenAPI contract; no real panel has been used for end-to-end verification.
- No changes were made to the installer, other projects or live servers.

## [0.10.0] - 2026-12-28
### Added
- Added a provider-neutral native account status normalizer for active/disabled/expired/quota-exhausted/pending/error/unknown states, byte usage, remaining quota, expiry and explicitly reported online state.
- Customer Telegram account cards now distinguish local account status from the live native-provider status and do not infer online state from last-seen timestamps.
- New native create, renewal, top-up and account-state journal records persist exact panel type and instance routing identity.
- The read-only unresolved-operation page now displays allowlisted provider type, instance ID and provider user ID to support manual reconciliation.

### Safety
- Raw journal request/result payloads, subscription URLs, credentials and idempotency keys remain hidden from the reconciliation summary.
- The reconciliation page does not retry or resolve operations and does not send provider mutations.
- Unknown status and malformed provider fields remain unknown; local account status is not rewritten by a read-only provider lookup.

### Tests
- Added status-normalization tests for Marzban epoch timestamps, Marzneshin ISO dates, quota exhaustion, unlimited quota, disabled state, explicit online booleans and malformed values.
- Extended journal and web-page tests for safe provider routing metadata and redaction.

## [0.9.0] - 2026-12-28
### Added
- Added a separate native Marzneshin REST client using the upstream admin-token route and the native /api/users lifecycle endpoints.
- Added Marzneshin service-ID plan mapping, native fixed-date/never expiry handling, panel-issued subscription URL delivery, quota top-ups, calendar-month renewals, enable/disable and delete.
- Added Marzneshin to the encrypted native panel registry and web-admin connection selector.
- Added mocked API contract, lifecycle, validation and exact-instance registry tests.

### Safety and compatibility
- Marzneshin is implemented independently from Marzban: its API uses service_ids and expire_strategy, not Marzban proxy/inbound payloads.
- Only no_reset traffic plans are accepted for predictable cumulative quota top-ups; periodic reset strategies fail closed.
- The driver remains staging-only. No real Marzneshin panel has been used for end-to-end verification.
- No changes were made to the installer or other projects/servers.

## [0.8.0] - 2026-12-28
### Added
- Added a native Marzban REST client using OAuth2 admin-token authentication and the documented user create/read/modify/delete API.
- Added a separate Marzban sales adapter with explicit protocol/proxy/inbound plan maps, panel-issued subscription URLs, quota top-ups, calendar-month renewals, and account enable/disable/delete.
- Enabled Marzban in the encrypted native panel-instance registry with independent credentials and exact per-plan instance routing.
- Added an admin-only web page to register native panel instances, enable/disable them, and test API authentication without exposing stored passwords.
### Fixed
- Routed native account traffic, top-ups, renewals and account actions through the persisted exact panel instance, not global PasarGuard credentials.
- Normalized Marzban epoch expiry values; rejected unsupported periodic quota-reset plans and hardened native endpoint URL validation.
- Prevented native panel driver/endpoint rebinding and rejected plans duplicated between the registry and legacy PasarGuard configuration.
### Tests
- Added mocked API contract and lifecycle tests for Marzban, registry routing and web administration.
### Limitations
- Marzban and PasarGuard remain staging-only until verified against real panel versions. API mocks do not establish production compatibility.
- Native panel registration/editing is available in the web admin. Telegram supports listing, enable/disable and API-authentication checks; registration/editing remains web-admin only.

## [0.7.10] - 2026-12-28
### Fixed
- Restrict legacy PasarGuard order routing to explicitly mapped plan codes; enabling the integration no longer diverts every direct-manager order away from VPN-UI.
- Read Telegram account traffic through the exact persisted native panel instance, independent of the legacy global PasarGuard configuration.
### Tests
- Added regression coverage for explicit legacy PasarGuard plan routing and disabled integration behavior.

## [0.7.8] - 2026-12-28
### Added
- Added an encrypted native panel instance registry with independent credentials, immutable instance IDs, per-instance plan maps and enable/disable controls.
- Added exact plan-to-instance resolution with fail-closed duplicate and protocol mismatch handling.
### Safety
- Only the implemented PasarGuard driver can be registered; unsupported panel types are rejected.
- Registry is foundation-only in this release and is not yet wired into live order provisioning or existing-account mutations.
### Tests
- Added coverage for encrypted secrets, exact routing, ambiguous mappings, protocol mismatch, disabled instances and immutable instance IDs.

## [0.7.6] - 2026-12-28
### Tests
- Added Flask route tests for the admin-only panel-operation inspection page, including safe rendering of unresolved summaries and unauthenticated access denial.
- Verified the page uses the bounded read-only journal query and does not expose idempotency keys or request payload fields.

## [0.7.4] - 2026-12-28
### Added
- Added a bounded, privacy-safe query for pending/unknown panel operations to support admin reconciliation workflows.
### Safety
- The unresolved-operation summary intentionally omits request/result payloads and idempotency keys, which may contain provider identifiers or subscription secrets.
- This is an inspection primitive only; it does not mark operations successful/failed or retry remote mutations.

## [0.7.3] - 2026-12-28
### Fixed
- Reject boolean, fractional, zero and out-of-range values for PasarGuard quota top-ups and renewals before any remote mutation.
- Bound renewal duration to the same supported 1–120 calendar-month range used by new account expiry calculation.
### Tests
- Added regression tests proving invalid top-up and renewal quantities fail before panel writes.

## [0.7.2] - 2026-12-28
### Fixed
- Imported the native panel-account journal helpers explicitly in the shared web/Telegram approval module; previously, PasarGuard approval and account actions could raise NameError at runtime despite passing compile checks.
### Tests
- Added an import-wiring regression test for the native panel account lookup and operation-journal helpers.

## [0.7.1] - 2026-12-28
### Docs
- Documented the opt-in PasarGuard sales integration, its required plan mapping, and the limitations that keep it out of the installer pending real-panel staging validation.
## [0.7.0] - 2026-12-28
### Added
- Web account management now shows the stored native subscription link for provider-managed accounts and does not mislabel their native user as an X-UI Inbound.
## [0.6.9] - 2026-12-28
### Fixed
- Corrected nested PasarGuard client cleanup indentation in the customer account usage handler.
## [0.6.8] - 2026-12-28
### Fixed
- Rebuilt the customer account and connection-delivery Telegram handlers to cleanly separate native provider subscriptions from X-UI Inbound handling.
### Added
- Customer account list now shows the stored PasarGuard subscription URL and, when connected, reads usage/quota from PasarGuard's native user record.
## [0.6.7] - 2026-12-28
### Added
- Customer Telegram account cards now read PasarGuard usage/quota from the native user record and display the panel-issued subscription URL.
- The customer connection-config action now returns the native subscription URL for PasarGuard accounts instead of attempting an X-UI Inbound lookup.
## [0.6.6] - 2026-12-28
### Fixed
- Corrected indentation in the Telegram admin account detail and shared account-action callback after consolidating account management.
## [0.6.4] - 2026-12-28
### Added
- Routed Telegram and web account enable/disable/delete actions through one shared service.
- Added PasarGuard native account status/delete operations with per-account journaling and transactional local status updates.
- Native PasarGuard account detail in the Telegram admin view now displays the panel-issued subscription URL instead of a fabricated Inbound.
### Safety
- Failed or uncertain PasarGuard account mutations are journaled as unknown and block repeated mutations pending reconciliation.

## [0.6.3] - 2026-12-28
### Fixed
- Rebuilt the shared order-provisioning branch to keep new-sale and renewal branches separate and preserve the original VPN-UI path alongside PasarGuard.
- Rejects unknown native panel types instead of attempting X-UI operations against their accounts.
## [0.6.2] - 2026-12-28
### Fixed
- Restored the legacy X-UI account-creation branch indentation after adding the optional PasarGuard branch.
- Removed the stale PasarGuard import so the native client resolves from its actual panels package.
## [0.6.1] - 2026-12-28
### Fixed
- Corrected the PasarGuard client import path and indentation in the shared approval branches before enabling the workflow in any installation.
## [0.6.0] - 2026-12-28
### Added
- Added opt-in PasarGuard order creation, native subscription delivery, and mapped-account top-up/renewal handling in the shared approval path used by Telegram and the web panel.
- Added separate Pasarguard connection and plan-map environment settings; disabled by default.
### Safety
- PasarGuard representative orders and renewal plans that would change quota are rejected until dedicated representative-panel mapping and quota semantics are implemented.
- Existing X-UI/VPN-UI approval remains on its original path when PasarGuard is disabled.
- Unknown or duplicate native mutations remain blocked by the operation journal.

## [0.5.1] - 2026-12-28
### Added
- Added transactional completion hooks for native-panel quota top-ups and renewals so the local order/account changes and operation-journal success state commit together.
- Added regression coverage for native top-up and renewal journal finalization.
### Safety
- Native mutation finalization fails closed when the matching per-account operation journal is missing or unresolved.

## [0.5.0] - 2026-12-28
### Added
- Added atomic finalization of native-panel sales: account row, provider identity/subscription mapping, paid order state, and create-operation journal are committed in one SQLite transaction.
- Added regression coverage proving native provider mapping and idempotency journal are finalized together.
### Safety
- Native-panel finalization fails closed if provider identity fields or the matching create-operation journal are missing or no longer pending.

## [0.7.5] - 2026-12-28
### Added
- Added an admin-only, read-only web page for pending/unknown remote panel operations, showing bounded status summaries without request payloads, result payloads, or idempotency keys.
### Safety
- The reconciliation page performs no provider API calls and exposes no retry/resolve action; uncertain writes must be checked against the real provider before any manual resolution.

## [0.7.7] - 2026-12-28
### Added
- Added explicit per-plan routing between the configured PasarGuard instance and the existing VPN-UI/X-UI routing path.
- Only plan codes present in PASARGUARD_PLAN_MAP_JSON route to PasarGuard; unmapped plans continue through VPN-UI/X-UI, including representative-specific VPN-UI routing.
### Safety
- Reject representative orders that attempt to use a manager-owned PasarGuard-mapped plan, and reject protocol mismatches before remote writes.
- Multi-instance PasarGuard credentials and representative-specific native PasarGuard routing remain unsupported.
### Tests
- Added routing tests for mapped/unmapped plans, representative isolation, and protocol mismatch fail-closed behavior.

# Changelog

All notable changes to Multi-Bot are documented here.

## [0.13.16] - 2026-12-31
### Fixed
- Make the public bootstrap installer and updater follow `feature/multi-panel-installer-v2` by default instead of silently switching installations to `main`.
- Clarify that Sanaei is a remote panel endpoint and is never installed on the Multi-Bot host; its connection uses an encrypted API Token with Bearer authentication.

## [0.1.0] - 2026-12-28

### Added
- Imported the complete AminUI sales-bot application foundation into an independent repository.
- Added a panel driver registry and factory.
- Added VPN-UI, Sanaei, 3X-UI and Alireza X-UI driver selection.
- Added explicit planned-driver entries for Pasarguard, Marzban, Marzneshin, Hiddify, Remnawave, S-UI, Rebecca, WGDashboard, MikroTik and IBSng.
- Added fail-closed behavior for panel drivers without an implemented API adapter.
- Added a dedicated multi-panel architecture guide and driver registry tests.
- Added standalone Multi-Bot installer, updater and systemd service naming.

### Compatibility and safety
- Preserved the existing sales, representative, payment, web-admin, database and VPN-UI modules as the initial foundation.
- Retained the original MIT license notice.
- X-UI fork compatibility remains subject to real-version API verification; no universal compatibility is claimed.

## [0.2.0] - 2026-12-28

### Added
- Added a native asynchronous PasarGuard REST client for admin-token authentication, group/user reads, user creation, ID-based updates and deletion.
- Added mocked API contract tests for read-only compatibility checks, user lifecycle operations, validation and API error handling.

### Safety and compatibility
- PasarGuard remains unavailable in the installer until the sales engine is migrated from X-UI Inbound/client assumptions to PasarGuard users/groups/subscriptions.
- No live PasarGuard panel was available for end-to-end validation; the new client is not declared production-ready.

## [0.2.1] - 2026-12-28

### Fixed
- Accept PasarGuard's documented `data_limit=0` value for unlimited traffic.
- Align mutable user fields with the current PasarGuard UserModify schema.
- Enforce PasarGuard's documented username character and length constraints.

### Added
- Added explicit enable/disable operations using the ID-based disabled endpoint.
- Added a guarded quota top-up helper that verifies usage and expiry remain unchanged.
- Expanded mocked API tests for unlimited plans, quota top-ups and status changes.

## [0.2.2] - 2026-12-28

### Added
- Added user lookup through PasarGuard's explicit `/api/user/by-username/{username}` route.
- Added retrieval of the panel-issued subscription URL from the authoritative user record.

### Fixed
- Reject boolean values where a byte quota is expected.
- Validate the group ID collection type before attempting user creation.

### Safety
- Subscription tokens are never fabricated by Multi-Bot; the URL must be returned by PasarGuard.
- Quota changes remain read-then-write operations; external concurrent updates must be serialized by the sales/order layer before production use.

## [0.3.0] - 2026-12-28

### Added
- Added durable provider-account mappings so native panel user IDs, usernames, subscription URLs, group assignments and provider metadata are stored separately from legacy X-UI account fields.
- Added an idempotent panel-operation journal with per-account serialization for create, renewal, quota top-up and account-state mutations.
- Added tests for provider identity uniqueness, panel-instance isolation, idempotent retries and unresolved-operation blocking.

### Safety
- These persistence primitives do not yet connect PasarGuard to payment/order provisioning or customer delivery.
- A panel operation left in an unknown state blocks further mutations until reconciliation; this avoids blindly repeating a possibly successful remote write.
- PasarGuard remains unavailable in the installer pending sales-flow integration and real-panel staging validation.

## [0.4.0] - 2026-12-28

### Added
- Added a standalone PasarGuard sales adapter with explicit plan-code to group/proxy-settings mapping.
- Added fail-closed validation for unmapped plans, protocol mismatches, invalid groups and missing proxy settings before remote provisioning.
- Added native user creation with byte-based quota, calendar-month expiry, HWID limits, and panel-issued subscription URL retrieval.
- Added native quota top-up and calendar-month renewal adapter methods with preservation checks.

### Safety
- The adapter is not yet wired into Telegram/web order approval or account persistence.
- PasarGuard remains unavailable in the installer until order approval, atomic account/link persistence, customer delivery, representative flows and real-panel staging are validated.
