"""Translate HA MQTT light commands to Tuya Beacon P2 bridge requests."""
import colorsys
import json
import logging
import signal
import threading
import time
import urllib.request
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

LOG = logging.getLogger(__name__)
REFRESH_SECONDS = 5.0
FRAME_TOPIC = "tuya_beacon/xlights/frame"
STATUS_TOPIC = "tuya_beacon/xlights/status"
FRAME_LEASE = 6.0
EFFECTS = {  # name -> DP73 data (captured from the Tuya app)
    "Static 100%": "01000000646408", "White-cream fade": "0400020064644001", "White fade out": "060002003c640180",
    "Blue-lime fade": "0b0002014b640204", "Amber-green fade": "0c0002014b640104", "Blue-violet-red fade": "0d0002014b640102",
    "Breathe RGB": "0e0002013c64018002800480", "Breathe green": "100002014c640480", "Pink then blue breathe": "1100020141640280",
    "Breathe pink": "120002013c642080", "Breathe yellow": "130002013c641080", "Jump 6 colours": "140001013264010204102008",
    "Jump RGB": "150001013264010204", "Jump red-green": "1700010132640104", "Blink blue": "1900010132640280",
    "Blink green": "1a00010132640480",
}
MIN_M, MAX_M = 153, 370  # mireds: cold .. warm

def initial_state():
    return {"state": "OFF", "color_mode": "hs", "brightness": 255,
            "color": {"h": 0, "s": 100}, "color_temp": 300, "effect": None, "speed": None}


def updated_state(previous, cmd):
    state = previous.copy()
    if cmd.get("state") == "OFF":
        state["state"] = "OFF"
        return state
    state["state"] = "ON"
    if "brightness" in cmd:
        state["brightness"] = max(1, min(255, int(cmd["brightness"])))
    if cmd.get("effect") in EFFECTS:
        state["effect"] = cmd["effect"]
    elif "color_temp" in cmd:
        state.update(effect=None, color_mode="color_temp",
                     color_temp=max(MIN_M, min(MAX_M, int(cmd["color_temp"]))))
    elif "color" in cmd:
        color = cmd["color"]
        state.update(effect=None, color_mode="hs",
                     color={"h": float(color.get("h", 0)) % 360,
                            "s": max(0, min(100, float(color.get("s", 100))))})
    return state


def dp_val(i, v):
    return f"{i:02x}24{int(v):08x}"


def encode(state, wake):
    if state["state"] == "OFF":
        return ("011100",)
    brightness = state["brightness"]
    percent = max(1, round(brightness * 100 / 255))
    power = "011101" if wake else ""
    if state["effect"]:
        data = bytearray.fromhex(EFFECTS[state["effect"]])
        if len(data) > 5:
            if state["speed"] is not None:
                data[4] = state["speed"]
            data[5] = percent
        effect = f"49{len(data):02x}{data.hex()}"
        if len(power + "024102" + effect) <= 32:
            return (power + "024102" + effect,)
        return (power + "024102", effect)
    if state["color_mode"] == "color_temp":
        temperature = round((MAX_M - state["color_temp"]) * 1000 / (MAX_M - MIN_M))
        level = 10 + round((brightness - 1) * 990 / 254)
        white = "024100" + dp_val(3, level) + dp_val(4, temperature)
        return ("011101", white) if wake else (white,)
    hue = round(state["color"]["h"]) % 360
    saturation = round(state["color"]["s"])
    return (f"0111010241010b04{hue:04x}{saturation:02x}{percent:02x}",)


def public_state(state):
    result = {key: state[key] for key in ("state", "brightness", "color_mode")}
    key = "color" if state["color_mode"] == "hs" else "color_temp"
    result[key] = state[key]
    if state["effect"]:
        result["effect"] = state["effect"]
    return result


def rgb_command(rgb):
    if (not isinstance(rgb, list) or len(rgb) != 3
            or any(type(level) is not int or not 0 <= level <= 255 for level in rgb)):
        raise ValueError("Expected three DMX levels from 0 to 255")
    if not any(rgb):
        return {"state": "OFF"}
    hue, saturation, _ = colorsys.rgb_to_hsv(*rgb)
    return {"color": {"h": 360 * hue, "s": 100 * saturation}, "brightness": max(rgb)}


@dataclass
class Command:
    value: object
    force: bool = False
    frame: bool = False
    attempt: int = 1


class LampService:
    def __init__(self, lamps, send, publish, state_path, clock=time.monotonic):
        self.send = send
        self.publish = publish
        self.path = state_path
        self.clock = clock
        self.condition = threading.Condition()
        self.pending = OrderedDict()
        self.last_frame = {}
        self.frame_targets = {}
        self.frame_stream = None
        self.frame_deadline = 0
        self.in_flight = None
        self.state_dirty = False
        self.next_save = 0
        self.stopping = False
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            saved = {}
        except (ValueError, OSError) as error:
            LOG.warning("Could not restore transmitted lamp state: %s", error)
            saved = {}
        self.transmitted = {}
        if isinstance(saved, dict):
            for lamp in lamps:
                if isinstance(saved.get(lamp), dict):
                    self.transmitted[lamp] = {**initial_state(), **saved[lamp]}
        self.desired = {lamp: self.transmitted.get(lamp, initial_state()).copy() for lamp in lamps}

    def submit(self, lamp, kind, value):
        with self.condition:
            if lamp not in self.desired:
                return
            force = False
            if kind == "speed":
                state = self.desired[lamp].copy()
                state["speed"] = max(1, min(100, int(value)))
                self.desired[lamp] = state
                if not (state["effect"] and state["state"] == "ON"):
                    return
                kind = "set"
                value = state
            elif kind == "set":
                force = value.get("force") is True
                value = updated_state(self.desired[lamp], value)
                self.desired[lamp] = value
            elif kind == "timer":
                value = int(float(value)) * 60
            elif kind == "dnd":
                value = "ON" if value.upper() == "ON" else "OFF"
            else:
                return
            key = (lamp, kind)
            if key in self.pending:
                force |= self.pending[key].force
            self.pending[key] = Command(value, force)
            self.condition.notify()

    def _release_pixels(self, lamps):
        for lamp in lamps:
            key = (lamp, "set")
            queued = self.pending.get(key)
            if queued and queued.frame:
                del self.pending[key]
                if self.in_flight and self.in_flight[0] == key:
                    self.desired[lamp] = self.in_flight[1].value
                else:
                    self.desired[lamp] = self.transmitted.get(lamp, initial_state())
            del self.frame_targets[lamp]

    def submit_frame(self, pixels, stream="default"):
        """Replace the active frame atomically. A missing lamp releases its queued pixel."""
        if not isinstance(pixels, dict) or not pixels.keys() <= self.desired.keys():
            raise ValueError("Frame contains an unconfigured lamp or invalid pixel map")
        commands = {lamp: rgb_command(rgb) for lamp, rgb in pixels.items()}
        with self.condition:
            now = self.clock()
            if stream != self.frame_stream or now >= self.frame_deadline:
                self._release_pixels(list(self.frame_targets))
            else:
                self._release_pixels(self.frame_targets.keys() - pixels.keys())
            self.frame_stream = stream
            self.frame_deadline = now + FRAME_LEASE
            for lamp, cmd in commands.items():
                key = (lamp, "set")
                state = updated_state(self.desired[lamp], cmd)
                signature = encode(state, wake=True)
                previous = self.frame_targets.get(lamp)
                if previous == signature:
                    continue
                self.frame_targets[lamp] = signature
                old = self.pending.get(key)
                force = previous is None or (old is not None and old.force)
                self.pending[key] = Command(state, force=force, frame=True)
                self.desired[lamp] = state
            self.condition.notify()

    def process_next(self):
        with self.condition:
            timeout = max(0, self.next_save - self.clock()) if self.state_dirty else None
            self.condition.wait_for(lambda: self.pending or self.stopping, timeout=timeout)
            if self.stopping or not self.pending:
                self.save_state()
                return
            if self.frame_targets and self.clock() >= self.frame_deadline:
                self._release_pixels(list(self.frame_targets))
                if not self.pending:
                    return
            key, command = self.pending.popitem(last=False)
            self.in_flight = (key, command)
        lamp, kind = key
        try:
            self._execute(lamp, kind, command)
        except Exception:
            if not command.frame:
                raise
            LOG.warning("xLights cue failed for %s (attempt %s)", lamp, command.attempt, exc_info=True)
            with self.condition:
                # A newer cue, manual command, or source loss takes precedence over a retry.
                if key not in self.pending and self.frame_targets.get(lamp) == encode(command.value, True):
                    if command.attempt == 1:
                        command.attempt += 1
                        self.pending[key] = command
                    else:
                        del self.frame_targets[lamp]
        finally:
            with self.condition:
                self.in_flight = None

    def _execute(self, lamp, kind, command):
        value = command.value
        if kind == "timer":
            self.send(lamp, dp_val(7, value))
        elif kind == "dnd":
            self.send(lamp, "2211%02x" % (value == "ON"))
            self.publish(f"tuya_beacon/{lamp}/dnd/state", value, retain=True)
        else:
            self.apply(lamp, value, command.force, command.frame)

    def apply(self, lamp, state, force, frame_cue=False):
        signature = encode(state, wake=True)
        last = self.last_frame.get(lamp)
        recent = last is not None and self.clock() - last[1] < REFRESH_SECONDS
        if not force and last and (recent or frame_cue) and last[0] == signature:
            return
        wake = force or not recent or self.transmitted[lamp]["state"] == "OFF"
        try:
            for frame in encode(state, wake):
                self.send(lamp, frame)
        except Exception:
            self.last_frame.pop(lamp, None)
            raise
        self.last_frame[lamp] = signature, self.clock()
        with self.condition:
            changed = self.transmitted.get(lamp) != state
            self.transmitted[lamp] = state
        self.state_dirty |= changed
        if not frame_cue or self.clock() >= self.next_save:
            self.save_state()
        self.publish(f"tuya_beacon/{lamp}/state", json.dumps(public_state(state)), retain=True)

    def save_state(self):
        if not self.state_dirty:
            return
        # Checkpoint continuous shows and flush the last change when the worker goes idle.
        self.next_save = self.clock() + REFRESH_SECONDS
        temporary = self.path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps(self.transmitted), encoding="utf-8")
            temporary.replace(self.path)
            self.state_dirty = False
        except OSError as error:
            LOG.error("Could not save transmitted state: %s", error)

    def worker(self):
        while not self.stopping:
            try:
                self.process_next()
            except Exception:
                LOG.exception("Lamp command failed")
        self.save_state()


def discovery(cli, cfg):
    for lamp, l in cfg["lamps"].items():
        dev = {"identifiers": [f"tuya_beacon_{lamp}"], "name": l["name"], "manufacturer": "Tuya (Beacon Mesh P2)", "model": "RGBCCT 8002"}
        cli.publish(f"homeassistant/light/tuya_beacon_{lamp}/config", json.dumps({
            "name": None, "unique_id": f"tuya_beacon_{lamp}_light", "schema": "json", "device": dev,
            "command_topic": f"tuya_beacon/{lamp}/set", "state_topic": f"tuya_beacon/{lamp}/state", "optimistic": False,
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
            "command_topic": f"tuya_beacon/{lamp}/dnd/set", "state_topic": f"tuya_beacon/{lamp}/dnd/state", "optimistic": False}), retain=True)


def main():
    import paho.mqtt.client as mqtt

    data = Path("/data")
    cfg = json.loads((data / "mqtt.json").read_bytes())
    token = json.loads((data / "options.json").read_bytes())["api_token"]
    cli = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="tuya-beacon-mqtt")

    def send(lamp, frame):
        body = {"raw_dps": frame}
        target = cfg["lamps"][lamp].get("target")
        if target:
            body["target"] = target
        headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
        request = urllib.request.Request(cfg["bridge_url"], json.dumps(body).encode(), headers)
        with urllib.request.urlopen(request, timeout=30) as response:
            if json.load(response).get("ok") is not True:
                raise RuntimeError("Bridge did not confirm transmission")

    service = LampService(cfg["lamps"], send, cli.publish, data / "mqtt-transmitted.json")
    session = None
    cli.will_set(STATUS_TOPIC, "offline", qos=1, retain=True)

    def on_message(client, userdata, msg):
        try:
            if msg.topic == FRAME_TOPIC:
                if not msg.retain and session:
                    frame = json.loads(msg.payload)
                    if frame.get("session") == session and isinstance(frame.get("stream"), str):
                        service.submit_frame(frame["pixels"], frame["stream"])
                return
            parts = msg.topic.split("/")
            kind = "set" if len(parts) == 3 else parts[2]
            payload = msg.payload.decode()
            service.submit(parts[1], kind, json.loads(payload) if kind == "set" else payload)
        except (IndexError, KeyError, TypeError, ValueError, AttributeError):
            LOG.exception("Invalid MQTT light command")

    def on_connect(client, userdata, flags, reason_code, properties):
        nonlocal session
        if reason_code.is_failure:
            LOG.error("Broker refused connection: %s", reason_code)
            return
        for suffix in ("set", "timer/set", "speed/set", "dnd/set"):
            client.subscribe("tuya_beacon/+/" + suffix)
        session = uuid.uuid4().hex
        client.subscribe(FRAME_TOPIC)
        client.publish(STATUS_TOPIC, json.dumps({"session": session, "lamps": list(cfg["lamps"])}),
                       qos=1, retain=True)
        discovery(client, cfg)
        with service.condition:
            for lamp, state in service.transmitted.items():
                client.publish(f"tuya_beacon/{lamp}/state", json.dumps(public_state(state)), retain=True)
        print("mqtt connected", reason_code, flush=True)

    def on_disconnect(client, userdata, flags, reason_code, properties):
        nonlocal session
        session = None
        service.submit_frame({})

    cli.username_pw_set(cfg["user"], cfg["password"])
    cli.on_connect = on_connect
    cli.on_message = on_message
    cli.on_disconnect = on_disconnect
    worker = threading.Thread(target=service.worker, daemon=True)
    worker.start()
    def shutdown(signum, frame):
        with service.condition:
            service.stopping = True
            service.condition.notify()
        cli.publish(STATUS_TOPIC, "offline", qos=1, retain=True)
        cli.disconnect()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    cli.connect(cfg["host"], cfg["port"], 60)
    cli.loop_forever()
    worker.join(timeout=30)


if __name__ == "__main__":
    main()
