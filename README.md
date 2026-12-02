# Tuya Beacon P2 lamps in Home Assistant - local control

Local Bluetooth control of cheap Tuya "Beacon" RGB+CCT bulbs (sold as *RGBCCT 8002*, product id
`fr2ztrki`) from Home Assistant, without the Tuya cloud and without a Tuya gateway.

It builds on [FinnGrndl/SunsetLampHATuyaBridge](https://github.com/FinnGrndl/SunsetLampHATuyaBridge),
which implements the P2 beacon protocol, and adds what was needed to run several bulbs reliably:

| Folder | What it is |
|---|---|
| `bridge-patch/` | patched `bridge.py` for the upstream bridge 0.3.2: raw datapoints, several lamps, per-lamp source ID and sequence counter, repeat-send |
| `mqtt/` | small MQTT service: Home Assistant discovery for each lamp (colour, colour temperature, brightness, 16 effects, effect speed, off timer, stay-off-after-power-loss) |
| `homeassistant/lamp-schedule/` | alarm-clock style schedule: three schedules per lamp, weekdays, dates, date ranges, multi-day spans, fade-in, skip-next |
| `tools/` | decoders for `btmon` captures - what the vendor app sent and what the bridge really transmitted |
| `docs/protocol-notes.md` | frame layout, datapoint table, scene data, and the sequence-number pitfalls |

## How it fits together

```
Home Assistant --MQTT--> mqtt/beacon_mqtt.py --HTTP 127.0.0.1--> patched bridge --BLE advertising--> lamps
```

The lamps only listen; nothing comes back. State in Home Assistant is therefore optimistic.

## Setup

1. Install the upstream bridge (0.3.2) on a Linux host with Bluetooth and follow its README to obtain
   the lamp's Local Key and to train the beacon key (switch the lamp off and on once in the vendor app).
2. Replace `tuya_beacon_bridge/bridge.py` with `bridge-patch/bridge.py` and restart the bridge.
3. Further lamps: copy `bridge-patch/targets.example.json` to `/data/targets.json` and add one entry per
   lamp with its node ID, its Local Key and **its own `source_id`** (any unused 16-bit value, e.g. `7FFD`,
   `7FFC`, ...). To find a node ID, record `btmon` while the vendor app toggles that lamp and run
   `tools/analyze_capture.py` - the destination of the phone's frame is the node ID.
4. Copy `mqtt/mqtt.example.json` to `/data/mqtt.json`, fill in your broker, then build and run `mqtt/`:
   ```bash
   docker build -t tuya-beacon-mqtt mqtt/
   docker run -d --name tuya-beacon-mqtt --network host --restart unless-stopped -v /path/to/data:/data tuya-beacon-mqtt
   ```
   The lamps appear in Home Assistant through MQTT discovery.
5. Optional schedule: edit `LAMPS` in `homeassistant/lamp-schedule/gen.py`, run it, then copy
   `lamps_schedule.yaml` into your `packages/` folder and `lamp_schedule.jinja` into `custom_templates/`.
   `dashboard_view.json` is a ready sections view to paste into a dashboard (raw configuration editor).

## Things worth knowing before you start

- **One source ID and one counter per lamp.** Sharing them makes lamps go deaf in turns - see the notes.
- **Never jump the sequence counter far ahead.** The lamp ignores frames that are too far in the future.
- **Range is short** with a 0 dBm on-board radio. Test with the lamp next to the host first.
- The lamp turns itself on after a power cut unless DP 34 is set (exposed as a switch).
- The MQTT worker gives waiting lamps a turn in arrival order and keeps each lamp's newest desired
  color. Brightness-only cues preserve the selected mode. HA receives state after the bridge finishes
  transmitting. The service restores that state from `/data/mqtt-transmitted.json` after restarting.
- Equivalent encoded colors within five seconds share one transmission. To retry immediately after
  power-cycling a bulb, publish your normal JSON light cue with `"force": true` on its `/set` topic.
- The bridge option `repeat_count` accepts integers 1–5 and defaults to 2. With the packaged
  `transmit_seconds: 0.35`, one RGB cue uses about 0.70 seconds of adapter time by default.
  The status endpoint exposes the configured repeat count and completed advertising windows
  since startup. These count local transmissions. Bulb reception requires separate observation.

### Updating the existing HA local add-ons

For installations with the local add-ons `tuya_beacon_p2_lamps` and `tuya_beacon_p2_mqtt`, run
`sh tools/stage-ha-addons.sh` from a checkout in HA Terminal. It detects `/local_apps` on current HA
and `/addons` on older installations. Reload the add-on store with
`ha store reload`, then update the bridge followed by MQTT. The overlay updates the two Python
modules and their manifests, preserving the installed startup wrappers, add-on identities and data.
The Bluetooth add-on's Configuration tab exposes **repeat_count**. Existing pairings continue to
use their saved per-lamp counters.

### Verifying Beacon Mesh relay on a particular bulb

Tuya documents multi-hop relaying for standard-power Beacon Mesh devices. Firmware determines which
features a product implements. A power-on advertisement or a completed bridge command cannot tell
you which path a cue took. To test a pair of provisioned bulbs, place the target beyond reliable
direct range and the candidate relay between it and the adapter. Leave the target powered and turn
other possible relays off. Send several distinct cues with the candidate off, then repeat after
powering it on and again after powering it off. Repeat the off/on trials with the same placement
and observe the target itself. Consistent delivery only with the intermediate lamp powered is
evidence of forwarding after startup. Group commands would require verified group membership and
a supported group command format. They could reduce airtime for shared cues such as blackouts.
Independently colored pixels still need individual values.
[Tuya Beacon Mesh capabilities](https://developer.tuya.com/en/docs/iot-device-dev/bluetooth_software_map_beacon?id=Kc6i3c6r69ann)

## License

MIT, see `LICENSE`. `bridge-patch/bridge.py` is derived from the upstream project, also MIT -
see `bridge-patch/LICENSE-upstream`.
