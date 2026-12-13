"""Earbud session: handshake, keepalive, microphone and events on top of any transport."""
from __future__ import annotations

import asyncio
import time
from typing import Callable

from .core import protocol as P
from .core.msbc import MSBCDecoder
from .transports import base

Listener = Callable[[str, object], None]


class Earbuds:
    """Talks the soundcore protocol. Emits events to ``listener(kind, data)``:

    ``state`` (dict), ``wake`` (None), ``tap_end`` (None), ``audio`` (int16 ndarray), ``log`` (str)
    """

    def __init__(self, listener: Listener, address: str = "", channel: int = 0) -> None:
        self.listener = listener
        self.transport = base.create(self._on_data, self._on_state, address=address, channel=channel)
        self.assembler = P.Assembler()
        self.decoder = MSBCDecoder()
        self.state = "off"            # off | connecting | ready
        self.detail = ""
        self.mic_open = False
        self.hosts: list[dict] = []
        self.active_host = ""
        self.audio_playing = False
        self.model = ""
        self.last_audio = 0.0
        self._ticket = 0
        self._tasks: list[asyncio.Task] = []

    @property
    def ready(self) -> bool:
        return self.state == "ready" and self.transport.connected

    def info(self) -> dict:
        return {
            "state": self.state, "detail": self.detail, "name": self.transport.device_name,
            "transport": self.transport.name, "mic": self.mic_open,
            "active_host": self.active_host, "model": self.model,
        }

    async def run(self) -> None:
        await self.transport.run()

    # ── transport callbacks ──

    def _on_state(self, state: str, detail: str) -> None:
        self.detail = detail
        if state == "connected":
            self.state = "connecting"
            self.assembler.reset()
            self.mic_open = False
            self._ticket += 1
            self._tasks.append(asyncio.ensure_future(self._handshake(self._ticket)))
        elif state == "connecting":
            self.state = "connecting"
        else:
            self.state = "off"
            self.mic_open = False
            self._ticket += 1
        self.listener("log", f"earbuds: {state} — {detail}")
        self.listener("state", self.info())

    def _on_data(self, data: bytes) -> None:
        for frame in self.assembler.feed(data):
            self._handle(frame)

    # ── protocol ──

    def send(self, frame: bytes, why: str = "") -> bool:
        ok = self.transport.send(frame)
        if why:
            self.listener("log", f"→ {why}: {frame.hex().upper()}{'' if ok else ' (not sent)'}")
        return ok

    async def _handshake(self, ticket: int) -> None:
        for cmd, payload, why in P.HANDSHAKE:
            if ticket != self._ticket:
                return
            self.send(P.build(cmd, payload), why)
            await asyncio.sleep(0.4)
        if ticket != self._ticket:
            return
        self.state = "ready"
        self.listener("log", "earbuds ready: say “Hey Anka”, hold the stem, or use any button")
        self.listener("state", self.info())
        while ticket == self._ticket:  # the vendor app repeats "AI ready" every 30 s
            await asyncio.sleep(30)
            if ticket == self._ticket and not self.mic_open:
                self.send(P.ai_ready())

    def open_mic(self) -> bool:
        if not self.ready:
            return False
        self.decoder.reset()
        self.mic_open = True
        self.last_audio = 0.0
        self.listener("state", self.info())
        return self.send(P.mic_on(), "open earbud mic")

    def kick_mic(self) -> None:
        """The earbuds sometimes acknowledge mic-on and stay silent: ask again."""
        if self.mic_open:
            self.send(P.mic_on(), "open earbud mic again")

    def close_mic(self) -> None:
        if not self.mic_open:
            return
        self.mic_open = False
        self.send(P.mic_off(), "close earbud mic")
        self.listener("state", self.info())
        asyncio.get_event_loop().call_later(1.0, self._rearm)

    def _rearm(self) -> None:
        if self.ready and not self.mic_open:
            self.send(P.ai_ready())
            self.send(P.build(P.STATUS))

    def _handle(self, f: P.Frame) -> None:
        if f.cmd == P.AI_AUDIO:
            if not self.mic_open:
                return
            body = P.msbc_payload(f)
            if body:
                self.last_audio = time.monotonic()
                self.listener("audio", self.decoder.decode(body))
            return
        if f.cmd == P.AI_EVENT:
            started = P.conversation_started(f)
            if started is True:
                self.listener("log", "← earbuds: conversation started (“Hey Anka” or long press)")
                self.listener("wake", None)
            elif started is False:
                self.listener("log", "← earbuds: conversation ended (tap)")
                self.listener("tap_end", None)
            return
        if f.cmd == P.HOST_LIST:
            hosts = P.hosts(f)
            if hosts:
                self.hosts = hosts
                self.listener("log", "hosts: " + ", ".join(
                    f"{h['name']}{' (connected)' if h['connected'] else ''}" for h in hosts))
            return
        if f.cmd == P.HOSTS_CHANGED:
            self.send(P.build(P.HOST_LIST))
            self.send(P.build(P.STATUS))
            return
        if f.cmd == P.STATUS:
            mac = P.active_host(f)
            if mac:
                name = next((h["name"] for h in self.hosts if h["mac"] == mac), P.mac_text(mac))
                if name != self.active_host:
                    self.active_host = name
                    self.listener("state", self.info())
            self.audio_playing = bool(f.payload[:1] == b"\x01")
            return
        if f.cmd == P.DEVICE_INFO:  # one frame per earbud (left, right)
            text = bytes(b for b in f.payload if 32 <= b < 127).decode()
            if "A3874" in text and not self.model:
                self.model = "AeroFit 2 AI (A3874)"
                self.listener("state", self.info())
            return
        if f.cmd == P.AI_MIC:
            return
        self.listener("log", f"← {f.name} {f.hex[:48]}{'' if f.checksum_ok else ' ⚠ checksum'}")

    def close(self) -> None:
        if self.mic_open:
            self.transport.send(P.mic_off())
        self.transport.close()
