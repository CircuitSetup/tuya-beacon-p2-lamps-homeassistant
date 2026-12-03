"""Forward complete sACN frames through the local Beacon MQTT service."""
import json
import logging
from datetime import timedelta
from uuid import uuid4

import voluptuous as vol
from homeassistant.components import mqtt
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.start import async_at_started

from .frames import FramePublisher, find_universe, read_routes, sample_pixels

DOMAIN = "xlights_beacon"
ROUTER = "xlights_beacon.router"
FRAME = "tuya_beacon/xlights/frame"
STATUS = "tuya_beacon/xlights/status"
LOG = logging.getLogger(__name__)
CONFIG_SCHEMA = vol.Schema({DOMAIN: vol.Schema({
    vol.Required("routes"): vol.All(list, read_routes),
    vol.Required("enable_entity"): cv.entity_id,
    vol.Optional("universe", default=1): vol.All(int, vol.Range(min=1, max=63999)),
})}, extra=vol.ALLOW_EXTRA)


async def async_setup(hass, config):
    router = FrameRouter(hass, config[DOMAIN])
    async_at_started(hass, router.start)
    return True


class FrameRouter:
    def __init__(self, hass, config):
        self.hass = hass
        self.config = config
        self.session = None
        self.lamps = set()
        self.owned = None
        self.universe = None
        self.stream = uuid4().hex
        self.publisher = FramePublisher(hass.async_create_task, self.publish, hass.loop.time)
        self.wakeup = None
        self.unsub = []

    async def start(self, hass):
        entities = [self.config["enable_entity"], *(r.fixture for r in self.config["routes"])]
        self.unsub = [
            async_track_state_change_event(hass, entities, self.wake),
            # A genuine all-zero frame or a lost source can leave every fixture value unchanged.
            async_track_time_interval(hass, self.sample, timedelta(milliseconds=200)),
            mqtt.async_subscribe_connection_status(hass, self.connection),
        ]
        self.unsub.append(await mqtt.async_subscribe(hass, STATUS, self.status))
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, self.stop)
        self.sample()

    @callback
    def connection(self, connected):
        if not connected:
            self.session = None
            self.lamps.clear()
            self.sample()

    @callback
    def status(self, message):
        self.session = None
        self.lamps.clear()
        if message.payload != "offline":
            try:
                status = json.loads(message.payload)
                if isinstance(status["session"], str) and isinstance(status["lamps"], list):
                    self.lamps = set(status["lamps"])
                    self.session = status["session"]
            except (KeyError, ValueError, TypeError):
                LOG.warning("Invalid Beacon frame service status")
        self.stream = uuid4().hex
        self.sample()

    @callback
    def wake(self, _event):
        if self.wakeup is None:
            self.wakeup = self.hass.loop.call_soon(self.sample)

    @callback
    def sample(self, _now=None):
        if self.wakeup is not None:
            self.wakeup.cancel()
            self.wakeup = None
        universe = find_universe(self.hass.data.get("dmx", {}), self.config["universe"])
        if self.universe is not universe:
            self.universe = universe
            self.stream = uuid4().hex
        enabled = self.hass.states.is_state(self.config["enable_entity"], "on")
        routes = [r for r in self.config["routes"] if r.lamp in self.lamps] if (
            self.session and enabled and universe is not None) else []
        owned = [r.bulb for r in routes]
        if owned != self.owned:
            self.owned = owned
            self.hass.states.async_set(ROUTER, "on" if owned else "off", {
                "friendly_name": "xLights Beacon frame routing", "entities": owned,
            })
        pixels = sample_pixels(universe, routes)
        if self.publisher.wanted and self.publisher.wanted[2] and not pixels:
            self.stream = uuid4().hex
        self.publisher.offer((self.session, self.stream, pixels) if self.session else None)

    async def publish(self, session, stream, pixels):
        await mqtt.async_publish(self.hass, FRAME, json.dumps({
            "session": session, "stream": stream, "pixels": pixels,
        }), qos=0, retain=False)

    async def stop(self, _event):
        for cancel in self.unsub:
            cancel()
        if self.wakeup:
            self.wakeup.cancel()
        self.publisher.offer(None)
        if self.publisher.task:
            await self.publisher.task
        if self.session and mqtt.is_connected(self.hass):
            await self.publish(self.session, self.stream, {})
