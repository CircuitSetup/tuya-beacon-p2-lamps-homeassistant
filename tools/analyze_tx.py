# Decode Tuya Beacon P2 frames TRANSMITTED by the bridge in a btmon text capture
# (HCI LE Set Extended Advertising Data; the 26-byte frame is carried as a list of 16-bit UUIDs).
# Run inside the bridge container: python3 analyze_tx.py capture.txt. Prints metadata and DPs only - never keys.
import json, re, sys
sys.path.insert(0, "/app")
from tuya_beacon_bridge.protocol import parse_p2_frame, decode_datapoints, validate_p2_frame
prov = json.load(open("/data/provisioning.json")); opts = json.load(open("/data/options.json"))
bk = prov["beacon_key"]
KEYS = [("lamp1", opts["local_key"])]
try: KEYS.append(("lamp2", json.load(open("/data/targets.json"))["lamp2"]["local_key"]))
except Exception: pass
lines = open(sys.argv[1], errors="replace").read().splitlines()
i = 0; seen = set()
while i < len(lines):
    if lines[i].startswith("< HCI Command") and "(0x08|0x0037)" in lines[i]:
        ts = lines[i].split()[-1]; uu = []; j = i + 1
        while j < len(lines) and not lines[j].startswith(("<", ">", "@")):
            m = re.search(r"Unknown \(0x([0-9a-f]{4})\)", lines[j])
            if m: uu.append(m.group(1))
            j += 1
        f = b"".join(bytes.fromhex(u)[::-1] for u in uu)
        if len(f) == 26 and f not in seen:
            seen.add(f)
            res = "no-key"
            for kn, k in KEYS:
                try: fr = parse_p2_frame(f, encryption_key=k, beacon_key=bk)
                except Exception: fr = None
                if fr:
                    d = decode_datapoints(fr.payload)
                    res = kn + " " + " ".join(f"dp{a}:{v[1].hex()}" for a, v in d.items()); break
            print(f"t={ts} type={f[0]:02x} src={f[1:3].hex()} dst={f[3:5].hex()} seq={int.from_bytes(f[5:7],'big')} sub={f[7]:02x} valid={validate_p2_frame(f, bk)} key={res}")
        i = j; continue
    i += 1
