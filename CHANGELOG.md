# Changelog

All notable changes to Multi-Bot are documented here.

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
