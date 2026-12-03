import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mqtt"))
from beacon_mqtt import LampService


class FrameTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "state.json"
        self.ids = [f"pathlight{i}" for i in range(1, 9)]
        self.sent = []
        self.now = 100
        self.service = self.new_service()

    def new_service(self):
        return LampService(self.ids, lambda lamp, frame: self.sent.append((lamp, frame)),
                           lambda *args, **kwargs: None, self.path, lambda: self.now)

    def frame(self, colors):
        self.service.submit_frame(dict(zip(self.ids, colors)))

    def drain(self):
        while self.service.pending:
            self.service.process_next()

    def test_eight_pixels_including_split_patterns_and_a_single_change(self):
        blue, green = [0, 0, 255], [0, 255, 0]
        for colors, expected in [([blue] * 8, 8), ([blue] * 4 + [green] * 4, 4),
                                 ([blue, green] * 4, 4), ([blue, green] * 4, 0),
                                 ([blue, green] * 3 + [green, green], 1),
                                 ([[250, i * 20, 5] for i in range(8)], 8)]:
            self.sent.clear()
            self.frame(colors)
            self.drain()
            self.assertEqual(len(self.sent), expected)
        self.assertEqual(len({frame for _, frame in self.sent}), 8)

    def test_stale_intermediate_cues_do_not_get_a_radio_slot(self):
        self.frame([[255, 0, 0]] * 8)
        self.service.process_next()
        for level in [10, 42, 95]:
            self.frame([[0, level, 0]] * 8)
        self.drain()
        self.assertEqual([lamp for lamp, _ in self.sent], self.ids + self.ids[:1])
        self.assertEqual(len({frame for _, frame in self.sent[1:]}), 1)
        self.assertTrue(self.sent[-1][1].endswith("00786425"))

    def test_steady_frame_does_not_undo_manual_input_and_reconnect_resends_black(self):
        self.frame([[0, 0, 0]])
        self.drain()
        self.service.submit(self.ids[0], "set", {"color_temp": 370})
        self.drain()
        for _ in range(12):
            self.now += 2
            self.frame([[0, 0, 0]])
        self.frame([[0, 0, 0]])
        self.assertFalse(self.service.pending)
        self.service = self.new_service()
        self.frame([[0, 0, 0]])
        self.drain()
        self.assertEqual(self.sent[-1], (self.ids[0], "011100"))
        self.service.submit_frame({})
        self.frame([[0, 0, 0]])
        self.drain()
        self.assertEqual(self.sent[-2:], [(self.ids[0], "011100")] * 2)

    def test_expired_queue_and_new_stream(self):
        self.frame([[0, 0, 255]] * 8)
        self.service.process_next()
        self.now += 7
        self.drain()
        self.assertEqual(len(self.sent), 1)
        self.service.submit_frame({self.ids[0]: [0, 0, 255]}, "after-restart")
        self.drain()
        self.assertEqual(self.sent[0], self.sent[1])

    def test_partial_frame_releases_only_departed_lamps_and_preserves_manual_work(self):
        self.frame([[0, 0, 255]] * 3)
        self.service.submit(self.ids[1], "set", {"color_temp": 333})
        self.service.submit(self.ids[2], "timer", "5")
        self.frame([[255, 0, 0]])
        self.drain()
        self.assertEqual([lamp for lamp, _ in self.sent], [self.ids[0], self.ids[1],
                                                          self.ids[1], self.ids[2]])
        self.assertNotIn(self.ids[2], self.service.transmitted)

    def test_bad_last_pixel_rejects_entire_frame(self):
        for bad in ([1, 256, 0], [0, True, 0], [None], "blue"):
            with self.assertRaises(ValueError):
                self.frame([[255, 0, 0], bad])
            self.assertFalse(self.service.pending)
        with self.assertRaises(ValueError):
            self.service.submit_frame({self.ids[0]: [1, 2, 3], "unknown": [1, 2, 3]})
        self.assertFalse(self.service.pending)

    def test_retry_is_bounded_and_goes_behind_other_lamps(self):
        def fail_first(lamp, frame):
            self.sent.append(lamp)
            if lamp == self.ids[0]:
                raise OSError("adapter busy")
        self.service.send = fail_first
        self.frame([[255, 0, 0]] * 2)
        with self.assertLogs("beacon_mqtt", "WARNING"):
            self.drain()
        self.assertEqual(self.sent, [self.ids[0], self.ids[1], self.ids[0]])
        self.assertNotIn(self.ids[0], self.service.transmitted)
        self.frame([[255, 0, 0]] * 2)
        self.assertEqual(list(self.service.pending), [(self.ids[0], "set")])

    def test_superseded_inflight_failure_cannot_retry_old_color(self):
        def replace_then_fail(lamp, frame):
            self.frame([[0, 0, 255]])
            self.service.send = lambda lamp, frame: self.sent.append((lamp, frame))
            raise OSError("first command rejected")
        self.service.send = replace_then_fail
        self.frame([[255, 0, 0]])
        with self.assertLogs("beacon_mqtt", "WARNING"):
            self.drain()
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(self.sent[0][1].endswith("00f06464"))
