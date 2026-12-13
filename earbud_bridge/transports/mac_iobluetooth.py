"""macOS transport: RFCOMM through IOBluetooth (via PyObjC).

Two macOS specifics:

* IOBluetooth delivers callbacks through the main thread's run loop, so the asyncio
  loop (which runs on the main thread) pumps it every few milliseconds.
* macOS kills any process touching Bluetooth unless the *responsible app* has an
  NSBluetoothAlwaysUsageDescription. The CLI therefore starts the server inside a tiny
  generated .app bundle (see macbundle.py).
"""
from __future__ import annotations

import asyncio
import time

import objc
from CoreFoundation import CFRunLoopRunInMode, kCFRunLoopDefaultMode
from Foundation import NSObject
import IOBluetooth

from ..core.protocol import SERVICE_UUID
from .base import Transport, looks_like_earbuds

_UUID_BYTES = bytes.fromhex(SERVICE_UUID.replace("-", ""))


def pump_runloop() -> None:
    """Deliver pending IOBluetooth / CoreFoundation events without blocking."""
    CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0, False)


class _ChannelDelegate(NSObject):
    def initWithOwner_(self, owner):
        self = objc.super(_ChannelDelegate, self).init()
        if self is None:
            return None
        self.owner = owner
        return self

    def rfcommChannelOpenComplete_status_(self, channel, status):
        self.owner._opened(channel, status)

    def rfcommChannelData_data_length_(self, channel, data, length):
        if isinstance(data, (bytes, bytearray, memoryview)):
            chunk = bytes(data[:length])
        else:
            chunk = bytes(data.as_buffer(length))
        self.owner.on_data(chunk)

    def rfcommChannelClosed_(self, channel):
        self.owner._closed()

    def sdpQueryComplete_status_(self, device, status):
        self.owner._sdp_done = True


class MacRFCOMM(Transport):
    name = "IOBluetooth RFCOMM"

    def __init__(self, on_data, on_state) -> None:
        super().__init__(on_data, on_state)
        self._delegate = _ChannelDelegate.alloc().initWithOwner_(self)
        self._uuid = IOBluetooth.IOBluetoothSDPUUID.uuidWithBytes_length_(_UUID_BYTES, 16)
        self._channel = None
        self._open_status: int | None = None
        self._sdp_done = False
        self._last_sdp = 0.0

    @property
    def connected(self) -> bool:
        return self._channel is not None and self._open_status == 0

    # ── delegate callbacks (main thread, inside pump_runloop) ──

    def _opened(self, channel, status) -> None:
        self._open_status = int(status)

    def _closed(self) -> None:
        was = self.connected
        self._channel = None
        self._open_status = None
        if was:
            self.on_state("closed", "earbuds closed the channel")

    # ── connection loop ──

    def _find(self):
        paired = IOBluetooth.IOBluetoothDevice.pairedDevices() or []
        connected = [d for d in paired if d.isConnected()]
        for d in connected:
            if d.getServiceRecordForUUID_(self._uuid) is not None:
                return d, None
        likely = [d for d in connected if looks_like_earbuds(d.name())]
        return None, likely

    async def _sdp(self, devices) -> None:
        if time.monotonic() - self._last_sdp < 30:
            return
        self._last_sdp = time.monotonic()
        self._sdp_done = False
        for d in devices:
            d.performSDPQuery_(self._delegate)
        for _ in range(60):
            if self._sdp_done:
                break
            await asyncio.sleep(0.1)

    async def _pump(self) -> None:
        while True:
            pump_runloop()
            await asyncio.sleep(0.005)

    async def run(self) -> None:
        pump = asyncio.create_task(self._pump())
        try:
            while True:
                if self.connected:
                    await asyncio.sleep(0.5)
                    continue
                device, likely = self._find()
                if device is None and likely:
                    await self._sdp(likely)
                    device, _ = self._find()
                if device is None:
                    self.on_state("closed", "earbuds not connected to this computer")
                    await asyncio.sleep(3)
                    continue
                await self._open(device)
                if not self.connected:
                    await asyncio.sleep(3)
        finally:
            pump.cancel()
            self.close()

    async def _open(self, device) -> None:
        record = device.getServiceRecordForUUID_(self._uuid)
        status, channel_id = record.getRFCOMMChannelID_(None)
        if status != 0:
            self.on_state("closed", "no RFCOMM channel in the soundcore service record")
            return
        self.device_name = device.name() or "earbuds"
        self.on_state("connecting", f"{self.device_name}, channel {channel_id}")
        self._open_status = None
        status, channel = device.openRFCOMMChannelAsync_withChannelID_delegate_(None, channel_id, self._delegate)
        if status != 0 or channel is None:
            self.on_state("closed", f"open failed ({status})")
            return
        self._channel = channel
        deadline = time.monotonic() + 12
        while self._open_status is None and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        if self._open_status != 0:
            # The earbuds sometimes ignore the first attempt right after a previous session.
            channel.closeChannel()
            self._channel = None
            self._open_status = None
            self.on_state("closed", "channel did not open, retrying")
            return
        self.on_state("connected", f"{self.device_name} · MTU {channel.getMTU()}")

    def send(self, data: bytes) -> bool:
        if not self.connected:
            return False
        return self._channel.writeSync_length_(data, len(data)) == 0

    def close(self) -> None:
        if self._channel is not None:
            self._channel.closeChannel()
        self._channel = None
        self._open_status = None
