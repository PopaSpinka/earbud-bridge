"""Linux / Raspberry Pi / Windows transport: CPython's built-in RFCOMM socket.

Linux needs BlueZ; Windows uses the Winsock Bluetooth provider. Pair and connect the
earbuds in the system settings first. The address is auto-detected on Linux through
``bluetoothctl``; on Windows put it into Settings → Earbuds address if detection fails.
"""
from __future__ import annotations

import asyncio
import platform
import re
import socket
import subprocess
import threading

from ..core.protocol import DEFAULT_RFCOMM_CHANNEL
from .base import Transport, looks_like_earbuds

_MAC = re.compile(r"([0-9A-F]{2}(?::[0-9A-F]{2}){5})", re.I)


def _linux_candidates() -> list[tuple[str, str]]:
    out = []
    for args in (["bluetoothctl", "devices", "Connected"], ["bluetoothctl", "devices", "Paired"],
                 ["bluetoothctl", "devices"]):
        try:
            text = subprocess.run(args, capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return out
        for line in text.splitlines():
            m = _MAC.search(line)
            if m:
                name = line[m.end():].strip()
                if looks_like_earbuds(name):
                    out.append((m.group(1), name))
        if out:
            return out
    return out


def _windows_candidates() -> list[tuple[str, str]]:
    """Paired Bluetooth devices from PnP (instance IDs end with the address)."""
    ps = ("Get-PnpDevice -Class Bluetooth -PresentOnly | "
          "ForEach-Object { $_.FriendlyName + '|' + $_.InstanceId }")
    try:
        text = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                              capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    out = []
    for line in text.splitlines():
        name, _, instance = line.partition("|")
        m = re.search(r"_([0-9A-F]{12})\b", instance, re.I)
        if m and looks_like_earbuds(name):
            hexaddr = m.group(1)
            out.append((":".join(hexaddr[i:i + 2] for i in range(0, 12, 2)), name.strip()))
    return out


class SocketRFCOMM(Transport):
    name = "RFCOMM socket"

    def __init__(self, on_data, on_state, address: str = "", channel: int = 0) -> None:
        super().__init__(on_data, on_state)
        self.address = address
        self.channel = channel or DEFAULT_RFCOMM_CHANNEL
        self._sock: socket.socket | None = None
        self._lock = threading.Lock()

    @property
    def connected(self) -> bool:
        return self._sock is not None

    def _candidates(self) -> list[tuple[str, str]]:
        if self.address:
            return [(self.address, "earbuds")]
        return _windows_candidates() if platform.system() == "Windows" else _linux_candidates()

    async def run(self) -> None:
        if not hasattr(socket, "AF_BLUETOOTH"):
            self.on_state("closed", "this Python build has no Bluetooth sockets")
            return
        loop = asyncio.get_running_loop()
        while True:
            candidates = await asyncio.to_thread(self._candidates)
            if not candidates:
                self.on_state("closed", "earbuds not found: pair them or set the address in settings")
                await asyncio.sleep(5)
                continue
            address, name = candidates[0]
            self.device_name = name
            self.on_state("connecting", f"{name} {address}, channel {self.channel}")
            try:
                sock = await asyncio.to_thread(self._connect, address)
            except OSError as e:
                self.on_state("closed", f"connect failed: {e}")
                await asyncio.sleep(5)
                continue
            self._sock = sock
            self.on_state("connected", f"{name} · {address}")
            await asyncio.to_thread(self._read_forever, sock, loop)
            self._sock = None
            self.on_state("closed", "channel closed")
            await asyncio.sleep(2)

    def _connect(self, address: str) -> socket.socket:
        sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        sock.settimeout(15)
        sock.connect((address, self.channel))
        sock.settimeout(None)
        return sock

    def _read_forever(self, sock: socket.socket, loop: asyncio.AbstractEventLoop) -> None:
        try:
            while True:
                data = sock.recv(4096)
                if not data:
                    return
                loop.call_soon_threadsafe(self.on_data, data)
        except OSError:
            return
        finally:
            try:
                sock.close()
            except OSError:
                pass

    def send(self, data: bytes) -> bool:
        sock = self._sock
        if sock is None:
            return False
        try:
            with self._lock:
                sock.sendall(data)
            return True
        except OSError:
            return False

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
