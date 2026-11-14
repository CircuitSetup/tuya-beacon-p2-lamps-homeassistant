# Tuya Beacon P2 lamp - protocol notes

Findings from controlling "RGBCCT 8002" bulbs (Tuya product id `fr2ztrki`, category `dj`) locally.
Everything here was observed with `btmon` while the vendor app controlled the lamp, then reproduced.

## Frame (26 bytes, sent as BLE legacy advertising)

The frame travels as AD type `0x03` (complete list of 16-bit service UUIDs), 13 UUIDs = 26 bytes,
in a connectable legacy `ADV_IND` advertisement.

| Bytes | Meaning |
|---|---|
| 0 | frame type, `0x0B` for datapoint commands |
| 1-2 | source ID (big endian) - the sender |
| 3-4 | destination node ID - the lamp |
| 5-6 | sequence number, 16 bit |
| 7 | subcommand, `0x05` for datapoints |
| 8 | CRC8 of the plaintext |
| 9-24 | 16-byte payload: XXTEA-encrypted with the lamp Local Key, then XOR-masked with the mesh beacon key |
| 25 | outer CRC |

Lamps never acknowledge a command, so any integration is optimistic.

## Sequence numbers - the part that bites

- The lamp keeps a "last sequence" **per source ID**.
- A frame is accepted only if its sequence is higher than the last one **and not too far ahead**.
  A jump of a few thousand is silently ignored (the exact window was not measured).
- Consequence: if several lamps share one source ID and one counter, heavy use of lamp A moves the
  counter far ahead, and lamp B then ignores everything. **Give every lamp its own source ID and its
  own persisted counter.** A lamp accepts a brand-new source ID without any pairing.
- The vendor app uses its own source ID and counter, so it keeps working next to this bridge.
- The counter is 16 bit and wraps.

## Datapoints (compact encoding: `<id> <type<<4 | length> <data>`)

Types: bool `0x1_`, value `0x2_` (4 bytes big endian), enum `0x4_`, raw `0x0_`. Up to 16 bytes per frame,
several datapoints may share a frame.

| DP | Meaning | Example |
|---|---|---|
| 1 | power (bool) | `011101` on, `011100` off |
| 2 | work mode (enum): 0 white, 1 colour, 2 scene, 3 music | `024101` |
| 3 | white brightness 10..1000 (value) | `0324000003e8` |
| 4 | colour temperature 0 warm .. 1000 cool (value) | `042400000000` |
| 7 | turn-off timer, seconds (value) | `07240000003c` |
| 11 | colour, raw `HHHH SS VV` (H 0..359, S/V 0..100) | `0b0400786464` |
| 34 | "do not disturb": stay off when mains power returns (bool) | `221101` |
| 73 | scene data (raw) | `4907...` |

Colour needs work mode 1 in the same frame, otherwise a lamp in scene mode ignores it:
`011101 024101 0b04HHHHSSVV`.

### Scenes (DP 73 data)

Byte 0 is the scene number, byte 4 the speed (0..100), byte 5 the brightness in percent.

| Data | Effect |
|---|---|
| `01000000646408` | static 100 % |
| `0400020064644001` | white / cream fade |
| `060002003c640180` | white fades out |
| `0b0002014b640204` | blue / lime fade |
| `0c0002014b640104` | amber / green fade |
| `0d0002014b640102` | blue / violet / red fade |
| `0e0002013c64018002800480` | breathe blue, red, green |
| `100002014c640480` | breathe green |
| `1100020141640280` | pink, then breathe blue |
| `120002013c642080` | breathe pink |
| `130002013c641080` | breathe yellow |
| `140001013264010204102008` | jump six colours |
| `150001013264010204` | jump blue, green, red |
| `1700010132640104` | jump red / green |
| `1900010132640280` | blink blue |
| `1a00010132640480` | blink green |

If scene data plus `024102` does not fit into 16 bytes, send the mode first and the scene in a second frame.

## Radio

- These lamps are one-way and range-limited. An SBC's on-board Bluetooth that transmits at 0 dBm reaches
  only a few metres; individual bulbs differ noticeably in receiver sensitivity.
- Sending every command twice (each with a fresh sequence number) helps at the edge of range.
- No relaying between lamps was observed for these frames, so do not count on a mesh extending range.
- A USB Bluetooth adapter with an external antenna, placed closer to the lamps, is the practical fix.

## Power-loss behaviour

By default the lamp turns on with its last colour when mains power returns. DP 34 (the app calls it
"Do Not Disturb") makes it stay off; switching the mains off and on twice within 5 s still turns it on.
