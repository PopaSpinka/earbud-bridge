"""ESP32 push-to-talk packet logic (BLE protocol v1), independent of any Bluetooth stack.

Packet: ``[version=1, pressed=0/1, seq_lo, seq_hi]``. The board sends it on every change
and once a second as a heartbeat. The first *released* sample arms the button, so a
button held during reconnect never starts a recording. Sequence numbers (mod 65536)
drop late reads and duplicates.
"""
from __future__ import annotations

SERVICE_UUID = "b40a0001-9e76-4c31-a1c5-9d524e414f4d"
STATE_UUID = "b40a0002-9e76-4c31-a1c5-9d524e414f4d"
BEACON_UUID = "b40a0003-9e76-4c31-a1c5-9d524e414f4d"


class PTTButtonState:
    PRESSED, RELEASED, UNCHANGED = "pressed", "released", "unchanged"

    def __init__(self) -> None:
        self.is_pressed = False
        self._armed = False
        self._sequence: int | None = None

    @property
    def sequence(self) -> int | None:
        """The last accepted sequence number (None before the first packet)."""
        return self._sequence

    def receive(self, data: bytes) -> str | None:
        """Returns PRESSED / RELEASED / UNCHANGED, or None for an invalid or stale packet."""
        if len(data) != 4 or data[0] != 1 or data[1] > 1:
            return None
        seq = data[2] | data[3] << 8
        if self._sequence is not None:
            distance = (seq - self._sequence) & 0xFFFF
            if not 0 < distance < 0x8000:
                return None
        self._sequence = seq
        down = data[1] == 1
        if not self._armed:
            if not down:
                self._armed = True
            return self.UNCHANGED
        if down == self.is_pressed:
            return self.UNCHANGED
        self.is_pressed = down
        return self.PRESSED if down else self.RELEASED
