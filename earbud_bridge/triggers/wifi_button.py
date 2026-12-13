"""A push-to-talk button over Wi-Fi (UDP): any ESP32 on the same network, no setup.

Protocol v1 (all packets start with a 4-byte tag; see firmware/README.md):

  board → computer, UDP port 8766, broadcast until the computer answers, then directly:
      b"EBTN" ver=1  on(0/1)  seq_lo  seq_hi  flags
      on    — the microphone should be open (held in push-to-talk, latched in toggle mode)
      seq   — +1 on every change; the same packet repeats once a second as a heartbeat
      flags — bit 0: toggle mode (informational)

  computer → board, to the address the last packet came from:
      b"EBST" ver=1  stage  level  earbuds  seq_lo  seq_hi
      stage — 0 idle, 1 listening, 2 working (transcribing / thinking), 3 speaking
      level — microphone level 0…255 while listening (for the animation)
      earbuds — 1 if the earbuds are connected
      seq   — the last button sequence number the computer has seen

The button logic (stale and duplicate packets, arming after the first "off", 3.5 s without a packet
→ cancel) is the same as for the BLE button: core/ptt.py.
"""
from __future__ import annotations

import asyncio
import socket
import time
from typing import Callable

from ..core.ptt import PTTButtonState

DEFAULT_PORT = 8766
TAG_BUTTON = b"EBTN"
TAG_STATE = b"EBST"
STALE_SECONDS = 3.5
STAGES = {"idle": 0, "listening": 1, "transcribing": 2, "thinking": 2, "saving": 2, "speaking": 3}


class _Board:
    """One button on the network: its own sequence numbers and arming."""

    def __init__(self) -> None:
        self.button = PTTButtonState()
        self.pressed = False
        self.toggle = False
        self.last_seen = time.monotonic()


class WiFiButton(asyncio.DatagramProtocol):
    """Any number of buttons; each is tracked by its address. The app shows them as one "ESP32"."""

    def __init__(self, on_edge: Callable[[str], None], on_state: Callable[[dict], None],
                 port: int = DEFAULT_PORT) -> None:
        self.on_edge = on_edge
        self.on_state = on_state
        self.port = port
        self.transport: asyncio.DatagramTransport | None = None
        self.boards: dict[tuple[str, int], _Board] = {}
        self.stage = 0
        self.level = 0
        self.earbuds = False
        self.error = ""

    # ── public ──

    @property
    def pressed(self) -> bool:
        return any(b.pressed for b in self.boards.values())

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        try:
            sock.bind(("0.0.0.0", self.port))
        except OSError as e:
            self.error = f"port {self.port} busy: {e}"
            self.on_state(self.info())
            return
        self.transport, _ = await loop.create_datagram_endpoint(lambda: self, sock=sock)
        self.on_state(self.info())
        try:
            while True:  # watchdog: a board went quiet
                await asyncio.sleep(0.5)
                now = time.monotonic()
                for addr, board in list(self.boards.items()):
                    if now - board.last_seen > STALE_SECONDS:
                        del self.boards[addr]
                        if board.pressed:
                            self.on_edge("lost")
                        self.on_state(self.info())
        finally:
            self.transport.close()

    def info(self) -> dict:
        if self.error:
            return {"state": "error", "detail": self.error}
        if not self.boards:
            return {"state": "waiting", "port": self.port}
        addr, last = max(self.boards.items(), key=lambda kv: kv[1].last_seen)
        return {"state": "connected", "address": addr[0], "count": len(self.boards), "pressed": self.pressed,
                "mode": "toggle" if last.toggle else "hold"}

    def notify(self, stage: str | None = None, level: float | None = None, earbuds: bool | None = None) -> None:
        """Tell the boards what the app is doing (drives their animation)."""
        if stage is not None:
            self.stage = STAGES.get(stage, 2)
            if self.stage != 1:
                self.level = 0
        if level is not None:
            self.level = max(0, min(255, int(level * 255)))
        if earbuds is not None:
            self.earbuds = earbuds
        for addr in self.boards:
            self._send(addr)

    # ── asyncio.DatagramProtocol ──

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        if len(data) < 9 or data[:4] != TAG_BUTTON:
            return
        board = self.boards.get(addr)
        if board is None:
            board = self.boards[addr] = _Board()
            self.on_state(self.info())
        board.last_seen = time.monotonic()
        board.toggle = bool(data[8] & 1)
        result = board.button.receive(data[4:8])
        if result in ("pressed", "released"):
            board.pressed = result == "pressed"
            self.on_edge(result)
            self.on_state(self.info())
        self._send(addr)

    # ── internals ──

    def _send(self, addr: tuple[str, int]) -> None:
        board = self.boards.get(addr)
        if not (self.transport and board):
            return
        seq = board.button.sequence or 0
        payload = TAG_STATE + bytes([1, self.stage, self.level, int(self.earbuds), seq & 0xFF, seq >> 8 & 0xFF])
        self.transport.sendto(payload, addr)
