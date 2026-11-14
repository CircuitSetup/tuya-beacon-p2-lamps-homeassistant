"""Tuya Beacon lamps -> Home Assistant via MQTT (JSON light + timer number). Translates HA commands to raw DPs for the bridge API.
Config: /data/mqtt.json  {"host","port","user","password","bridge_url","lamps":{"lamp1":{"name":"..","target":null},"lamp2":{"name":"..","target":"lamp2"}}}
Bridge token: /data/options.json (api_token). Optimistic: lamps give no acknowledgement."""
import json, threading, time, urllib.request
import paho.mqtt.client as mqtt

CFG = json.load(open("/data/mqtt.json"))
TOKEN = json.load(open("/data/options.json"))["api_token"]
EFFECTS = {  # name -> DP73 data (captured from the Tuya app)
    "Static 100%": "01000000646408", "White-cream fade": "0400020064644001", "White fade out": "060002003c640180",
    "Blue-lime fade": "0b0002014b640204", "Amber-green fade": "0c0002014b640104", "Blue-violet-red fade": "0d0002014b640102",
    "Breathe RGB": "0e0002013c64018002800480", "Breathe green": "100002014c640480", "Pink then blue breathe": "1100020141640280",
    "Breathe pink": "120002013c642080", "Breathe yellow": "130002013c641080", "Jump 6 colours": "140001013264010204102008",
    "Jump RGB": "150001013264010204", "Jump red-green": "1700010132640104", "Blink blue": "1900010132640280",
    "Blink green": "1a00010132640480",
}
MIN_M, MAX_M = 153, 370  # mireds: cold .. warm
state = {k: {"state": "OFF", "color_mode": "hs", "brightness": 255, "color": {"h": 0, "s": 100}, "color_temp": 300, "effect": None, "speed": None}
         for k in CFG["lamps"]}
lock = threading.Lock()

def dp_val(i, v): return f"{i:02x}24{int(v):08x}"
def send(lamp, hexdps):
    body = {"raw_dps": hexdps}
    if CFG["lamps"][lamp].get("target"): body["target"] = CFG["lamps"][lamp]["target"]
    req = urllib.request.Request(CFG["bridge_url"], json.dumps(body).encode(), {"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=30).read()

def apply(lamp, cmd):
    s = state[lamp]; frames = []; was_off = s["state"] == "OFF"
    if cmd.get("state") == "OFF":
        s["state"] = "OFF"; frames.append("011100")
    else:
        s["state"] = "ON"
        if "brightness" in cmd: s["brightness"] = max(1, int(cmd["brightness"]))
        b = s["brightness"]
        if "effect" in cmd and cmd["effect"] in EFFECTS:
            s["effect"] = cmd["effect"]; raw = bytearray.fromhex(EFFECTS[cmd["effect"]])
            if s["speed"] is not None and len(raw) > 5: raw[4] = s["speed"]          # byte 4 = speed 0..100 (from app captures)
            if len(raw) > 5: raw[5] = max(1, round(b * 100 / 255))                    # byte 5 = brightness %
            d = raw.hex(); dp73 = f"49{len(d)//2:02x}{d}"
            frames.append(("011101" if was_off else "") + "024102" + dp73 if len(dp73)//2 + 6 <= 16 else "011101024102")
            if len(dp73)//2 + 6 > 16: frames.append(dp73)
        elif "color_temp" in cmd or (s["color_mode"] == "color_temp" and "color" not in cmd):
            if "color_temp" in cmd: s["color_temp"] = int(cmd["color_temp"])
            s["color_mode"] = "color_temp"; s["effect"] = None
            t = round((MAX_M - min(MAX_M, max(MIN_M, s["color_temp"]))) * 1000 / (MAX_M - MIN_M))
            if was_off: frames.append("011101")
            frames.append("024100" + dp_val(3, 10 + round((b - 1) * 990 / 254)) + dp_val(4, t))
        else:
            if "color" in cmd: s["color"] = {"h": float(cmd["color"].get("h", 0)), "s": float(cmd["color"].get("s", 100))}
            s["color_mode"] = "hs"; s["effect"] = None
            h, sat, v = round(s["color"]["h"]) % 360, round(s["color"]["s"]), max(1, round(b * 100 / 255))
            frames.append(f"011101024101 0b04{h:04x}{sat:02x}{v:02x}".replace(" ", ""))
    publish_state(lamp)
    for f in frames: send(lamp, f)

def publish_state(lamp):
    s = state[lamp]; out = {"state": s["state"], "brightness": s["brightness"], "color_mode": s["color_mode"]}
    if s["color_mode"] == "hs": out["color"] = s["color"]
    else: out["color_temp"] = s["color_temp"]
    if s["effect"]: out["effect"] = s["effect"]
    cli.publish(f"tuya_beacon/{lamp}/state", json.dumps(out), retain=True)

def discovery():
    for lamp, l in CFG["lamps"].items():
        dev = {"identifiers": [f"tuya_beacon_{lamp}"], "name": l["name"], "manufacturer": "Tuya (Beacon Mesh P2)", "model": "RGBCCT 8002"}
        cli.publish(f"homeassistant/light/tuya_beacon_{lamp}/config", json.dumps({
            "name": None, "unique_id": f"tuya_beacon_{lamp}_light", "schema": "json", "device": dev,
            "command_topic": f"tuya_beacon/{lamp}/set", "state_topic": f"tuya_beacon/{lamp}/state", "optimistic": True,
            "brightness": True, "supported_color_modes": ["hs", "color_temp"], "min_mireds": MIN_M, "max_mireds": MAX_M,
            "effect": True, "effect_list": list(EFFECTS)}), retain=True)
        cli.publish(f"homeassistant/number/tuya_beacon_{lamp}_timer/config", json.dumps({
            "name": "Off timer", "unique_id": f"tuya_beacon_{lamp}_timer", "device": dev, "icon": "mdi:timer-outline",
            "command_topic": f"tuya_beacon/{lamp}/timer/set", "min": 0, "max": 720, "step": 1, "unit_of_measurement": "min",
            "mode": "box", "optimistic": True}), retain=True)
        cli.publish(f"homeassistant/number/tuya_beacon_{lamp}_speed/config", json.dumps({
            "name": "Animation speed", "unique_id": f"tuya_beacon_{lamp}_speed", "device": dev, "icon": "mdi:speedometer",
            "command_topic": f"tuya_beacon/{lamp}/speed/set", "min": 1, "max": 100, "step": 1, "unit_of_measurement": "%",
            "mode": "slider", "optimistic": True}), retain=True)
        cli.publish(f"homeassistant/switch/tuya_beacon_{lamp}_dnd/config", json.dumps({  # DP34 = Tuya "Do Not Disturb"
            "name": "Stay off after power loss", "unique_id": f"tuya_beacon_{lamp}_dnd", "device": dev, "icon": "mdi:power-sleep",
            "command_topic": f"tuya_beacon/{lamp}/dnd/set", "state_topic": f"tuya_beacon/{lamp}/dnd/state", "optimistic": True}), retain=True)

pending = {}  # lamp -> latest (kind, payload); older unsent commands are dropped (radio needs ~5 s per command)
cond = threading.Condition()

def worker():
    while True:
        with cond:
            while not pending: cond.wait()
            lamp, (kind, payload) = pending.popitem()
            lamp = lamp.split("#")[0]
        try:
            if kind == "set": apply(lamp, payload)
            elif kind == "dnd": send(lamp, "2211%02x" % (payload == "ON"))  # DP34 bool
            else: send(lamp, dp_val(7, int(float(payload)) * 60))
        except Exception as e: print("error", lamp, e, flush=True)

def on_msg(c, u, m):
    parts = m.topic.split("/"); lamp = parts[1]
    if lamp not in CFG["lamps"]: return
    try:
        if parts[2] == "set":
            cmd = json.loads(m.payload)
            with cond:
                prev = pending.get(lamp)
                if prev and prev[0] == "set" and cmd.get("state") != "OFF": cmd = {**prev[1], **cmd}  # merge colour+brightness taps
                pending[lamp] = ("set", cmd); cond.notify()
        elif parts[2] == "speed":
            with cond:
                state[lamp]["speed"] = max(1, min(100, int(float(m.payload))))
                if state[lamp]["effect"] and state[lamp]["state"] == "ON":
                    pending[lamp] = ("set", {"state": "ON", "effect": state[lamp]["effect"]}); cond.notify()
        elif parts[2] == "dnd":
            v = "ON" if m.payload.decode().upper() == "ON" else "OFF"
            cli.publish(f"tuya_beacon/{lamp}/dnd/state", v, retain=True)
            with cond: pending[lamp + "#d"] = ("dnd", v); cond.notify()
        elif parts[2] == "timer":
            with cond: pending[lamp + "#t"] = ("timer", m.payload); cond.notify()
    except Exception as e: print("error", lamp, e, flush=True)

threading.Thread(target=worker, daemon=True).start()

def on_conn(c, u, f, rc, p=None):
    c.subscribe("tuya_beacon/+/set"); c.subscribe("tuya_beacon/+/timer/set"); c.subscribe("tuya_beacon/+/speed/set"); c.subscribe("tuya_beacon/+/dnd/set"); discovery(); print("mqtt connected", rc, flush=True)

cli = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="tuya-beacon-mqtt")
cli.username_pw_set(CFG["user"], CFG["password"]); cli.on_connect = on_conn; cli.on_message = on_msg
cli.connect(CFG["host"], CFG["port"], 60); cli.loop_forever()
