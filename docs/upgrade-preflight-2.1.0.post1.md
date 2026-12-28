# 2.1.0.post1 compatibility preflight

Release preflight completed on 28 December 2026. These are pre-deployment
test results, not a record of installation on an individual Home Assistant.

- Upstream base: v2.1.0, not unreleased main.
- Full suite: 770 passed using the real HA 2026.10.4 test core.
- Offline suite: 591 passed, 37 skipped.
- Exact HA 2026.12.3 standalone smoke test: seven web platforms, three Modbus
  sensors, diagnostic registration and mocked schedule/curve/sanitation writes.
- A private installation replay retained 1,430 registry entries with no ID,
  unique-ID, user-name or enabled-state changes and no previously available web
  entity missing. All 339 configured XCC consumer references were found.

Tests use captured controller pages and mocked writes. The Modbus wire test
uses a loopback simulator, not a real controller.

The released HA pytest plugin currently pins HA 2026.10.4. Exact-core 2026.12.3
validation is therefore a standalone runtime smoke test, not another full-suite
run.

Upgrades retain old fork identities and controls. Registry cleanup/name resets
are intentionally not inherited from upstream. Legacy page coverage is a
persistent migration decision; new/unused blocks keep visibility guards.

A full HA backup and controlled live verification remain necessary before and
after installation. Entry minor-schema version 4 must be considered on rollback.
Private installation snapshots are not shipped.
