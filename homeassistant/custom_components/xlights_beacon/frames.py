"""Map one merged sACN universe to complete, externally driven RGB pixels."""
import logging
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Route:
    lamp: str
    fixture: str
    bulb: str
    channel: int


def read_routes(rows):
    routes = []
    channels = set()
    for row in rows:
        options = row.get("variables", {})
        if "beacon_id" not in options and "start_channel" not in options:
            continue
        lamp = options.get("beacon_id")
        channel = options.get("start_channel")
        entities = row.get("entity_id")
        if not isinstance(lamp, str) or not re.fullmatch(r"[a-z0-9_]+", lamp):
            raise ValueError("Each Beacon route needs a lowercase MQTT lamp ID")
        if type(channel) is not int or not 1 <= channel <= 510:
            raise ValueError(f"{lamp} needs an RGB start_channel between 1 and 510")
        if not isinstance(entities, list) or len(entities) != 2 or not all(
            isinstance(e, str) and e.startswith("light.") for e in entities
        ):
            raise ValueError(f"{lamp} needs a fixture and a destination light")
        fixture, bulb = entities
        occupied = range(channel, channel + 3)
        if channels.intersection(occupied) or any(
            r.lamp == lamp or r.fixture == fixture or r.bulb == bulb for r in routes
        ):
            raise ValueError(f"Duplicate Beacon route or overlapping RGB channels at {lamp}")
        channels.update(occupied)
        routes.append(Route(lamp, fixture, bulb, channel))
    return routes


def find_universe(entries, number):
    matches = [universe for entry in entries.values() if isinstance(entry, dict)
               for universe in entry.get("universes", {}).values()
               if getattr(universe, "sacn_universe", None) == number]
    return matches[0] if len(matches) == 1 else None


def sample_pixels(universe, routes):
    pixels = {}
    for route in routes:
        channels = range(route.channel, route.channel + 3)
        if all(universe.get_channel_source(c) is not None for c in channels):
            pixels[route.lamp] = [universe.get_channel_value(c) for c in channels]
    return pixels


class FramePublisher:
    """One publish in flight and one replaceable full snapshot, all on the HA loop."""

    def __init__(self, create_task, publish, clock):
        self.create_task = create_task
        self.publish = publish
        self.clock = clock
        self.wanted = None
        self.delivered = None
        self.task = None
        self.next_refresh = 0
        self.retry_after = 0

    def offer(self, frame):
        self.wanted = frame
        if frame is None:
            self.delivered = None
            return
        now = self.clock()
        if self.task or now < self.retry_after:
            return
        if frame != self.delivered or (frame[2] and now >= self.next_refresh):
            self.task = self.create_task(self.flush())

    async def flush(self):
        try:
            while self.wanted:
                sent = self.wanted
                await self.publish(*sent)
                self.delivered = sent
                self.next_refresh = self.clock() + 2
                if self.wanted == sent:
                    break
        except Exception:
            self.retry_after = self.clock() + 1
            logging.getLogger(__name__).warning("Could not publish xLights frame", exc_info=True)
        finally:
            self.task = None
