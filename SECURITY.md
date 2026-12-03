# Security

Guided setup keeps lamp and group keys in the bridge's private inventory.
MQTT discovery, the channel map and HA drafts receive public lamp metadata.
Optional Tuya project credentials and the bridge access token live in the HA
config entry. Protect Home Assistant backups like other HA credentials.
Node discovery records only public address candidates for the current setup
session. Identify sends a local cue and requires physical confirmation.

- This repository contains no keys, tokens, addresses or account data, and none should ever be added.
- The app's private files include `options.json`, `inventory.json`, `provisioning.json`,
  `targets.json`, and `mqtt.json`. Restrict access to their directories.
- The bridge HTTP API should listen on `127.0.0.1` only.
- The tools in `tools/` print frame metadata and decoded datapoints, never key material. Raw `btmon`
  captures still contain Bluetooth addresses of nearby devices - do not publish them.
- There are intentionally no CI workflows here. If you fork and add GitHub Actions, pin actions to full
  commit SHAs and give the workflow token read-only permissions.
