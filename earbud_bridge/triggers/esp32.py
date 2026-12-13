"""ESP32-S3 push-to-talk button over BLE (bleak works on macOS, Windows and Linux).

The board only sends button state; audio always comes from the earbuds. Firmware and
wiring: firmware/README.md.
"""
from __future__ import annotations

import asyncio
import time
from typing import Callable

from bleak import BleakClient, BleakScanner

from ..core.ptt import BEACON_UUID, SERVICE_UUID, STATE_UUID, PTTButtonState

STALE_SECONDS = 3.5  # heartbeat is 1 s; silence longer than this cancels the phrase


class ESP32Button:
    def __init__(self, on_edge: Callable[[str], None], on_state: Callable[[dict], None],
                 address: str = "", remember: Callable[[str], None] | None = None) -> None:
        self.on_edge = on_edge          # "pressed" | "released" | "lost"
        self.on_state = on_state
        self.address = address
        self.remember = remember
        self.state = "searching"
        self.name = ""
        self.pressed = False
        self._button = PTTButtonState()
        self._last_packet = 0.0
        self._lost = asyncio.Event()

    def info(self) -> dict:
        return {"state": self.state, "name": self.name, "pressed": self.pressed}

    def _set(self, state: str, name: str | None = None) -> None:
        self.state = state
        if name is not None:
            self.name = name
        self.on_state(self.info())

    def _receive(self, _char, data: bytearray) -> None:
        now = time.monotonic()
        if self._last_packet and now - self._last_packet > STALE_SECONDS:
            self._release_lost()
            self._button = PTTButtonState()
        edge = self._button.receive(bytes(data))
        if edge is None:
            return
        self._last_packet = now
        if edge in (PTTButtonState.PRESSED, PTTButtonState.RELEASED):
            self.pressed = edge == PTTButtonState.PRESSED
            self.on_edge(edge)
            self.on_state(self.info())

    def _release_lost(self) -> None:
        if self.pressed:
            self.pressed = False
            self.on_edge("lost")

    async def _find(self):
        if self.address:
            device = await BleakScanner.find_device_by_address(self.address, timeout=8)
            if device:
                return device
        return await BleakScanner.find_device_by_filter(
            lambda d, adv: SERVICE_UUID in [u.lower() for u in adv.service_uuids], timeout=8)

    async def run(self) -> None:
        while True:
            self._set("searching")
            try:
                device = await self._find()
            except Exception as e:  # Bluetooth off, permission denied…
                self._set("error", str(e)[:80])
                await asyncio.sleep(5)
                continue
            if device is None:
                await asyncio.sleep(2)
                continue
            self._lost.clear()
            try:
                async with BleakClient(device, disconnected_callback=lambda _c: self._lost.set()) as client:
                    self._button = PTTButtonState()
                    self._last_packet = 0.0
                    await client.start_notify(STATE_UUID, self._receive)
                    self._receive(None, await client.read_gatt_char(STATE_UUID))
                    name = device.name or "ESP32 PTT"
                    self._set("connected", name)
                    if self.remember and device.address != self.address:
                        self.address = device.address
                        self.remember(device.address)
                    while not self._lost.is_set():
                        await asyncio.sleep(0.5)
                        if self._last_packet and time.monotonic() - self._last_packet > STALE_SECONDS:
                            break  # board stopped answering: reconnect
            except Exception:
                pass
            self._release_lost()
            self.pressed = False
            self._set("searching")
            await asyncio.sleep(2)


__all__ = ["ESP32Button", "BEACON_UUID"]
