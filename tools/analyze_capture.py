# Decode Tuya Beacon P2 frames RECEIVED in a btmon text capture (AD type 0x03, 26 bytes).
# Run inside the bridge container (needs protocol.py and /data): python3 analyze_capture.py capture.txt
# Prints metadata and decoded DPs only - never keys.
import json, re, sys, collections
sys.path.insert(0, "/app")
from tuya_beacon_bridge.protocol import parse_p2_frame, decode_datapoints
prov = json.load(open("/data/provisioning.json")); opts = json.load(open("/data/options.json"))
bk = prov["beacon_key"]; lk = opts["local_key"]; node = int(str(prov["target_node_id"]), 16) if isinstance(prov["target_node_id"], str) else prov["target_node_id"]
KEYS = [("lamp1", lk)]
try: KEYS.append(("lamp2", json.load(open("/data/targets.json"))["lamp2"]["local_key"]))
except Exception: pass
KEYS += [("beacon", bk), ("beacon_hex", bytes.fromhex(bk).decode("latin-1") if len(bk) == 32 else bk)]
lines = open(sys.argv[1], errors="replace").read().splitlines()
recs = []; i = 0; ts = ""
while i < len(lines):
    l = lines[i]
    m = re.search(r"(\d\d:\d\d:\d\d\.\d+)\s*$", l)
    if l.startswith(">") and m: ts = m.group(1)
    if "Legacy PDU Type:" in l or "Event type:" in l and "Legacy PDU Type" not in lines[i+5 if i+5 < len(lines) else i]:
        pass
    if l.strip().startswith("Entry ") and i+1 < len(lines) and "Event type" in lines[i+1]:
        blk = {"ts": ts}
        j = i + 1
        while j < len(lines) and not lines[j].strip().startswith("Data length"):
            s = lines[j].strip()
            if s.startswith("Legacy PDU Type:"): blk["pdu"] = s.split(":",1)[1].strip().split()[0]
            elif s.startswith("Address type:"): blk["atype"] = s.split(":",1)[1].strip().split()[0]
            elif s.startswith("Address:"): blk["addr"] = s.split()[1]; blk["akind"] = s.split("(")[-1].rstrip(")")
            elif s.startswith("RSSI:"): blk["rssi"] = int(s.split()[1])
            j += 1
        k = j + 1; hexs = ""
        while k < len(lines):
            mm = re.match(r"^\s+((?:[0-9a-f]{2} )+[0-9a-f]{2})(?:\s|$)", lines[k])
            if not mm: break
            hexs += mm.group(1) + " "
            k += 1
        data = bytes.fromhex(re.sub(r"[^0-9a-f]", "", hexs))
        p = 0
        while p + 1 < len(data):
            ln = data[p]
            if ln == 0 or p + 1 + ln > len(data): break
            if data[p+1] == 0x03 and ln == 27:
                blk["frame"] = data[p+2:p+2+26]
            p += 1 + ln
        if "frame" in blk: recs.append(blk)
        i = k; continue
    i += 1
seen = {}; out = []
for r in recs:
    f = r["frame"]
    key = f.hex()
    src = int.from_bytes(f[1:3], "big"); dst = int.from_bytes(f[3:5], "big")
    fr = None; r["keyname"] = "-"
    for kn, enc in KEYS:  # try every known key; report which one decrypts
        try: fr = parse_p2_frame(f, encryption_key=enc, beacon_key=bk)
        except Exception: fr = None
        if fr: r["keyname"] = kn; break
    dps = decode_datapoints(fr.payload) if fr else None
    if key not in seen:
        seen[key] = {"first": r["ts"], "count": 0, "addrs": set(), "pdus": set(), "rssi": [], "src": src, "dst": dst,
                     "seq": int.from_bytes(f[5:7], "big"), "sub": f[7], "ftype": f[0], "dps": dps, "ok": r["keyname"], "last": r["ts"]}
        out.append(key)
    s = seen[key]; s["count"] += 1; s["addrs"].add(r.get("addr","?")+"/"+r.get("akind","?")); s["pdus"].add(r.get("pdu","?")); s["rssi"].append(r.get("rssi",0)); s["last"] = r["ts"]
print(f"P2 adverts: {len(recs)}, unique frames: {len(out)}, lamp node=0x{node:04x}")
for key in out:
    s = seen[key]
    who = "LAMP" if s["src"] == node else ("PHONE->lamp" if s["dst"] == node else "other")
    d = "" if not s["dps"] else " ".join(f"dp{k}:t{v[0]}:{v[1].hex()}" for k, v in s["dps"].items())
    print(f'{s["first"][:12]}-{s["last"][:12]} n={s["count"]:2d} {who:11s} src={s["src"]:04x} dst={s["dst"]:04x} seq={s["seq"]:5d} t={s["ftype"]:02x} sub={s["sub"]:02x} key={s["ok"]} pdu={"/".join(sorted(s["pdus"]))} addrs={len(s["addrs"])}({",".join(sorted(a.split("/")[1] for a in s["addrs"]))[:40]}) rssi={max(s["rssi"])} {d}')
