import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mqtt"))
from beacon_mqtt import LampService


class LampTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "mqtt-transmitted.json"
        self.lamps = {f"lamp{i}": {} for i in range(16)}
        self.sent = []
        self.messages = []
        self.now = 10.0
        self.service = self.start()

    def start(self):
        return LampService(self.lamps, self.send, self.publish, self.path, lambda: self.now)

    def send(self, lamp, frame):
        self.sent.append((lamp, frame))

    def publish(self, topic, payload, retain):
        self.messages.append((topic, payload, retain))

    def cue(self, **fields):
        self.service.submit("lamp0", "set", fields)

    def test_hot_lamp_cannot_starve_fifteen_others(self):
        for lamp in self.lamps:
            self.service.submit(lamp, "set", {"state": "ON"})
        for i in range(16):
            self.service.process_next()
            self.service.submit("lamp0", "set", {"brightness": 10 + i})
        self.assertEqual([lamp for lamp, _ in self.sent], list(self.lamps))
        self.service.process_next()
        self.assertEqual(self.service.transmitted["lamp0"]["brightness"], 25)

    def test_latest_mode_wins_and_brightness_survives(self):
        for previous in ({"color_temp": 300}, {"effect": "Blink blue"}):
            with self.subTest(previous=previous):
                self.cue(**previous, brightness=100)
                self.cue(color={"h": 220, "s": 90}, force=True)
                self.service.process_next()
                state = json.loads(self.messages[-1][1])
                self.assertEqual(state["color_mode"], "hs")
                self.assertNotIn("effect", state)
                self.assertEqual(state["brightness"], 100)
                self.assertIn("024101", self.sent[-1][1])

    def test_failed_second_frame_never_publishes_and_retry_wakes(self):
        def fail_second(lamp, frame):
            self.send(lamp, frame)
            if len(self.sent) == 2:
                raise OSError("bridge rejected")
        self.service.send = fail_second
        self.cue(color_temp=260)
        with self.assertRaises(OSError):
            self.service.process_next()
        self.assertFalse(self.messages)
        self.assertFalse(self.path.exists())
        self.service.send = self.send
        self.cue(brightness=120)
        self.service.process_next()
        self.assertEqual(self.sent[0][1], self.sent[2][1])
        self.assertEqual(json.loads(self.messages[-1][1])["color_temp"], 260)

    def test_restart_preserves_color_and_refreshes_radio(self):
        self.cue(color={"h": 220, "s": 90})
        self.service.process_next()
        self.service = self.start()
        self.cue(brightness=160)
        self.service.process_next()
        self.assertEqual(json.loads(self.messages[-1][1])["color"]["h"], 220)
        self.assertEqual(len(self.sent), 2)

    def test_equivalent_wire_colors_force_refresh_and_blackout(self):
        self.cue(brightness=127)
        self.service.process_next()
        self.cue(brightness=128)
        self.service.process_next()
        self.assertEqual(len(self.sent), 1)
        self.cue(brightness=128, force=True)
        self.service.process_next()
        self.assertEqual(len(self.sent), 2)
        self.now += 60
        self.cue(brightness=128)
        self.service.process_next()
        self.assertEqual(len(self.sent), 3)
        self.cue(state="OFF")
        self.service.process_next()
        self.assertEqual(self.sent[-1][1], "011100")

    def test_dnd_state_after_success_and_timer_never_deduplicated(self):
        self.service.submit("lamp0", "dnd", "ON")
        self.assertFalse(self.messages)
        self.service.process_next()
        self.assertEqual(self.messages[-1], ("tuya_beacon/lamp0/dnd/state", "ON", True))
        for _ in range(2):
            self.service.submit("lamp0", "timer", "5")
            self.service.process_next()
        self.assertEqual(len(self.sent), 3)

    def test_speed_does_not_replace_a_pending_rgb_cue(self):
        self.cue(effect="Blink blue")
        self.service.process_next()
        self.cue(color={"h": 30, "s": 50})
        self.service.submit("lamp0", "speed", "20")
        self.service.process_next()
        self.assertEqual(self.service.transmitted["lamp0"]["color_mode"], "hs")
        self.assertIsNone(self.service.transmitted["lamp0"]["effect"])
