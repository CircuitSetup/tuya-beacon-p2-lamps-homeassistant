# Security

- This repository contains no keys, tokens, addresses or account data, and none should ever be added.
- Lamp Local Keys, the mesh beacon key, the bridge API token and the MQTT password live only in your own
  `/data` directory (`options.json`, `provisioning.json`, `targets.json`, `mqtt.json`). Keep that directory `0700`.
- The bridge HTTP API should listen on `127.0.0.1` only.
- The tools in `tools/` print frame metadata and decoded datapoints, never key material. Raw `btmon`
  captures still contain Bluetooth addresses of nearby devices - do not publish them.
- There are intentionally no CI workflows here. If you fork and add GitHub Actions, pin actions to full
  commit SHAs and give the workflow token read-only permissions.
