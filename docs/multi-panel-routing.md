# Multi-panel routing and administration

## Installation

The installer supports selecting one, several, or all currently implemented panel integrations. Only selected integrations are configured. For X-UI-family connections, each saved connection has its own display name, endpoint, credentials, TLS setting and allowed Inbound IDs. Native panel instances are configured independently.

The web admin installation remains part of the main installer flow. Do not copy API passwords into Telegram messages or issue logs.

## VPN-UI/X-UI connection management

- Web admin: VPN-UI panels page.
- Telegram admin: مدیریت چند اتصال VPN-UI.
- Telegram supports listing details, enabling/disabling a connection and testing its API/Inbound list.
- Add/edit of endpoint credentials and Inbound allow-lists remains in the authenticated web form so secrets are not collected in chat.
- Manager static plans and dynamic services can select an exact connection and Inbound in both web and Telegram.
- Trial-account Inbound selection also stores the exact connection.

Numeric Inbound IDs are scoped to a server. Two different servers may both have Inbound 4; the route identity is (panel_id, inbound_id), not the numeric Inbound alone.

## Stored route identity

- panel_id = 0: explicitly use the legacy/default X-UI connection.
- panel_id > 0: use that exact registered connection.
- panel_id IS NULL: legacy record. Resolve it from the Inbound allow-list only when the mapping is unique, then persist the resolved ID (or 0 for the default).
- If an Inbound maps to multiple registered connections, or to a disabled connection, routing fails closed. It never silently falls back to another server.

Account operations, customer portal usage/configuration, order approval, renewal and quota actions must use the exact account route. Renewal plans must belong to the same server and Inbound as the account.

## Native panels

Native API credentials are stored encrypted and configured in the web admin. Telegram can list, test and toggle instances, edit the validated plan mapping JSON, and add a manager catalog plan for an enabled native instance. The native mapping code must currently be unique across enabled instances; duplicate codes fail closed rather than routing ambiguously.

Native account identity is stored separately from X-UI Inbound identity. Renewal, quota top-up, customer portal usage and subscription-link delivery use the exact native instance attached to the account.

## Validation boundary

Automated tests and CI validate application logic, migrations, route isolation and mocked API behavior. They do not prove compatibility with every deployed provider version. Before enabling production sales, stage each selected native provider against a real test instance and verify create, readback, renew, quota, enable/disable, delete and reconciliation behavior. Never interpret a passing CI run as real-panel staging.


## Representative reseller connection routing

Each representative's VPN-UI reseller login is bound to an explicit `panel_id` in
`representative_vpnui_links`. ID `0` preserves the legacy/default installation
endpoint for existing records. Positive IDs reference a registered connection in
`vpnui_panels`.

The manager selects the connection when saving the representative's reseller
credentials. Multi-Bot validates the reseller login against that exact endpoint,
stores the selected ID, and uses those reseller credentials for balance and
Inbound reads. It does not substitute the registered panel's manager credentials.
A missing or disabled registered connection fails closed; it never falls back to
the default endpoint. Existing installations are migrated additively, with all
pre-existing representative links retaining ID `0`.


## Native plan catalog identity

The manager catalog's `plans.code` is the unique store-facing code. Native provider
mapping identity is stored separately in `plans.native_plan_code` and
`plans.native_panel_instance_id`. This allows two Native panel instances to use
the same provider mapping key while exposing different store codes.

New orders snapshot both Native identity fields into `orders`. Provisioning and
renewal resolve the exact instance and provider key from that snapshot/catalog
row. If the selected instance is missing, disabled, or no longer contains the
mapping, the operation fails closed; it does not fall back to X-UI or another
Native instance.

Legacy rows with both Native identity fields empty retain the historical
unique-provider-code lookup. If that lookup becomes ambiguous, the operation
stops and requires explicit catalog reassignment.
