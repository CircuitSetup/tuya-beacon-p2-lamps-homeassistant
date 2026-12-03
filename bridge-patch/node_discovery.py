"""Briefly observe public routing addresses while the owner toggles one lamp."""
import asyncio
from contextlib import asynccontextmanager
import secrets
import socket
import struct
import threading
import time


@asynccontextmanager
async def scan_session(call):
    started = await call("StartDiscovery")
    try:
        yield
    finally:
        if started:
            await call("StopDiscovery")


def routing_header(event, adapter):
    """Return only source, unicast destination and sequence from a P2 header."""
    if len(event) < 20:
        return None
    kind, index, length = struct.unpack_from("<HHH", event)
    if kind != 0x12 or index != adapter or length != len(event) - 6:
        return None
    if struct.unpack_from("<H", event, 18)[0] != len(event) - 20:
        return None
    pos = 20
    while pos < len(event):
        size = event[pos]
        end = pos + 1 + size
        if size < 1 or end > len(event):
            break
        if size == 27 and event[pos + 1] in (2, 3) and event[pos + 2] == 11 and event[pos + 9] == 5:
            source, node, sequence = struct.unpack_from(">HHH", event, pos + 3)
            if 1 <= node <= 0x7fff and source != node:
                return source, node, sequence
        pos = end
    return None


class Candidate:
    def __init__(self):
        self.first = None
        self.repeated = False
        self.ambiguous = False

    def offer(self, header):
        if not self.first:
            self.first = header
        elif self.first[:2] != header[:2]:
            self.ambiguous = True
        elif self.first[2] != header[2]:
            self.repeated = True

    def result(self):
        if self.ambiguous:
            return {"state": "ambiguous"}
        if self.repeated:
            return {"state": "found", "node_id": self.first[1]}
        return {"state": "listening"}


class NodeDiscovery:
    def __init__(self, index):
        self.index = index
        self.lock = threading.Lock()
        self.session = None
        self.until = 0.0
        self.candidate = Candidate()
        self.failed = False

    def request(self, payload):
        with self.lock:
            if payload.get("action") == "start":
                self.session = secrets.token_urlsafe(16)
                self.candidate = Candidate()
                self.failed = False
                self.until = time.monotonic() + 45
                threading.Thread(target=self._observe, args=(self.session,), daemon=True).start()
                return {"session": self.session}
            if payload.get("action") != "check":
                raise ValueError("Unknown discovery action")
            if payload.get("session") != self.session or time.monotonic() >= self.until:
                return {"state": "expired"}
            if self.failed:
                return {"state": "unavailable"}
            return self.candidate.result()

    def _observe(self, session):
        try:
            asyncio.run(self._scan(session))
        except (OSError, RuntimeError, ImportError, AttributeError, TimeoutError):
            with self.lock:
                if session == self.session:
                    self.failed = True

    async def _scan(self, session):
        from dbus_fast import BusType, Message, MessageType
        from dbus_fast.aio import MessageBus

        bus = await asyncio.wait_for(MessageBus(bus_type=BusType.SYSTEM).connect(), timeout=4)
        async def adapter_call(method):
            reply = await asyncio.wait_for(bus.call(Message(
                destination="org.bluez", path=f"/org/bluez/hci{self.index}",
                interface="org.bluez.Adapter1", member=method)), timeout=4)
            return reply is not None and reply.message_type == MessageType.METHOD_RETURN
        try:
            async with scan_session(adapter_call):
                await asyncio.to_thread(self._headers, session)
        finally:
            bus.disconnect()

    def _headers(self, session):
        try:
            with socket.socket(socket.AF_BLUETOOTH, socket.SOCK_RAW, socket.BTPROTO_HCI) as sock:
                sock.bind((0xffff, getattr(socket, "HCI_CHANNEL_CONTROL", 3)))
                sock.settimeout(0.5)
                while True:
                    with self.lock:
                        if session != self.session or time.monotonic() >= self.until:
                            return
                    try:
                        header = routing_header(sock.recv(65535), self.index)
                    except TimeoutError:
                        continue
                    if header:
                        with self.lock:
                            if session == self.session:
                                self.candidate.offer(header)
        except (OSError, AttributeError):
            with self.lock:
                if session == self.session:
                    self.failed = True
