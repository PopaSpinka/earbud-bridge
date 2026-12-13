"""A transport moves raw protocol bytes between this computer and the earbuds.

Implementations: IOBluetooth RFCOMM on macOS, RFCOMM sockets on Linux and Windows.
On iPhone the same bytes go through External Accessory (see docs/PORTING.md).
"""
from __future__ import annotations

from typing import Callable

DataHandler = Callable[[bytes], None]
StateHandler = Callable[[str, str], None]  # (state, detail): connecting | connected | closed


class Transport:
    name = "transport"

    def __init__(self, on_data: DataHandler, on_state: StateHandler) -> None:
        self.on_data = on_data
        self.on_state = on_state
        self.device_name = ""

    async def run(self) -> None:
        """Connect and keep reconnecting until cancelled."""
        raise NotImplementedError

    def send(self, data: bytes) -> bool:
        raise NotImplementedError

    @property
    def connected(self) -> bool:
        raise NotImplementedError

    def close(self) -> None:
        pass


def looks_like_earbuds(name: str) -> bool:
    n = (name or "").lower()
    return any(k in n for k in ("soundcore", "aerofit", "anker", "a3874"))


def create(on_data: DataHandler, on_state: StateHandler, address: str = "", channel: int = 0) -> Transport:
    import platform

    if platform.system() == "Darwin":
        from .mac_iobluetooth import MacRFCOMM
        return MacRFCOMM(on_data, on_state)
    from .rfcomm_socket import SocketRFCOMM
    return SocketRFCOMM(on_data, on_state, address=address, channel=channel)
