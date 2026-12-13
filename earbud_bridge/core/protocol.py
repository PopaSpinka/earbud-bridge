"""Soundcore AeroFit 2 AI control protocol (unofficial, reverse engineered).

The same frames travel over every transport: RFCOMM on Mac/Linux/Windows/Android and
the MFi External Accessory channel on iPhone. See docs/PROTOCOL.md for the full map.

Frame layout::

    to earbuds:   08 EE 00 00 00 | cmd(2, BE) | len(2, LE, whole frame) | payload | sum(1)
    from earbuds: 09 FF 00 00 01 | cmd(2, BE) | len(2, LE, whole frame) | payload | sum(1)

``sum`` is the sum of every preceding byte, modulo 256.
"""
from __future__ import annotations

from dataclasses import dataclass

OUT_HEADER = bytes([0x08, 0xEE, 0x00, 0x00, 0x00])
IN_HEADER = bytes([0x09, 0xFF, 0x00, 0x00, 0x01])

# RFCOMM service of the soundcore app (channel 5 on AeroFit 2, but ask SDP when you can).
SERVICE_UUID = "0cf12d31-fac3-4553-bd80-d6832e7b387a"
DEFAULT_RFCOMM_CHANNEL = 5

# Commands
REQUEST_STATE = 0x0101
DEVICE_INFO = 0x0501
AI_EVENT = 0x1803        # <- earbuds started (01) / ended (00) a conversation
AI_AUDIO = 0x1804        # <- microphone audio: four 57-byte mSBC frames
AI_MIC = 0x1884          # -> open (01 00) / close (00 00) the earbud microphone
AI_READY = 0x1885        # -> "this app is ready to run the assistant"
HOST_LIST = 0x0B01       # host list: flag, MAC, name (multipoint)
STATUS = 0x0B02          # <- first byte: audio playing; then MAC of the active host
HOSTS_CHANGED = 0x0B03   # <- multipoint membership changed

NAMES = {
    0x0101: "state", 0x0102: "state update", 0x0103: "state update", 0x0104: "state update",
    0x0501: "device info", 0x0581: "0581", 0x048A: "048A", 0x1078: "1078",
    0x0B01: "host list", 0x0B02: "status", 0x0B03: "hosts changed",
    0x1803: "conversation event", 0x1804: "mic audio", 0x1884: "mic on/off", 0x1885: "AI ready",
}

# Handshake in the exact order the vendor app uses. 1078 is sent twice: 01 first, 00 last.
# Without the trailing 00 the earbuds acknowledge everything but ignore "Hey Anka".
HANDSHAKE: list[tuple[int, bytes, str]] = [
    (0x0101, b"", "request state"),
    (0x1078, b"\x01", "1078 = 01"),
    (0x0501, b"\x01", "device info"),
    (0x1885, b"\x01", "AI ready"),
    (0x0581, b"", "0581"),
    (0x048A, b"\x00", "048A"),
    (0x1078, b"\x00", "1078 = 00"),
    (0x0B01, b"", "host list"),
    (0x0B02, b"", "status"),
]

MSBC_FRAME = 57
MSBC_SYNC = 0xAD
AUDIO_SUBHEADER = 6  # "01 00", packet counter (2), audio length (2)


def checksum(data: bytes) -> int:
    return sum(data) & 0xFF


def build(cmd: int, payload: bytes = b"") -> bytes:
    """Frame a command for the earbuds."""
    total = len(OUT_HEADER) + 2 + 2 + len(payload) + 1
    head = OUT_HEADER + bytes([cmd >> 8, cmd & 0xFF, total & 0xFF, total >> 8]) + payload
    return head + bytes([checksum(head)])


def mic_on() -> bytes:
    return build(AI_MIC, b"\x01\x00")


def mic_off() -> bytes:
    return build(AI_MIC, b"\x00\x00")


def ai_ready() -> bytes:
    return build(AI_READY, b"\x01")


@dataclass(frozen=True)
class Frame:
    cmd: int
    payload: bytes
    raw: bytes
    checksum_ok: bool

    @property
    def name(self) -> str:
        return NAMES.get(self.cmd, f"{self.cmd:04X}")

    @property
    def hex(self) -> str:
        return self.raw.hex().upper()


def conversation_started(frame: Frame) -> bool | None:
    """1803: True when the earbuds start a conversation ("Hey Anka" or long press), False on tap."""
    if frame.cmd != AI_EVENT or not frame.payload:
        return None
    return frame.payload[0] == 0x01


def msbc_payload(frame: Frame) -> bytes | None:
    """Clean mSBC bytes from an audio frame.

    The declared length is taken from the frame itself: the packet counter can equal the
    0xAD sync byte (packets 173, 429, …), so scanning for sync would find false starts.
    """
    if frame.cmd != AI_AUDIO or len(frame.payload) <= AUDIO_SUBHEADER:
        return None
    declared = frame.payload[4] | frame.payload[5] << 8
    body = frame.payload[AUDIO_SUBHEADER:]
    if len(body) != declared or not body or len(body) % MSBC_FRAME:
        return None
    if any(body[i] != MSBC_SYNC for i in range(0, len(body), MSBC_FRAME)):
        return None
    return bytes(body)


def active_host(frame: Frame) -> bytes | None:
    """MAC of the host that currently owns the earbuds' audio (from 0B02)."""
    if frame.cmd != STATUS or len(frame.payload) < 7:
        return None
    return bytes(frame.payload[1:7])


def hosts(frame: Frame) -> list[dict]:
    """Parse 0B01: 40-byte records of 0x28, connected flag, MAC(6), name(32)."""
    if frame.cmd != HOST_LIST or len(frame.payload) <= 2:
        return []
    p = frame.payload
    out, i = [], 1
    while i + 1 < len(p):
        if p[i] != 0x28:
            i += 1
            continue
        start = i + 1
        if start + 39 > len(p):
            break
        name = bytes(p[start + 7:start + 39]).split(b"\x00", 1)[0].decode("utf-8", "replace")
        out.append({"mac": bytes(p[start + 1:start + 7]), "name": name, "connected": p[start] == 1})
        i = start + 39
    return out


def mac_text(mac: bytes) -> str:
    return ":".join(f"{b:02X}" for b in mac)


class Assembler:
    """Reassembles frames from a byte stream that may split or merge them."""

    def __init__(self) -> None:
        self.buffer = bytearray()
        self.dropped = 0

    def reset(self) -> None:
        self.buffer.clear()
        self.dropped = 0

    def feed(self, data: bytes) -> list[Frame]:
        self.buffer += data
        frames: list[Frame] = []
        while True:
            start = self.buffer.find(IN_HEADER)
            if start < 0:
                if len(self.buffer) > 4:  # the tail may be the beginning of a header
                    self.dropped += len(self.buffer) - 4
                    del self.buffer[:-4]
                break
            if start:
                self.dropped += start
                del self.buffer[:start]
            if len(self.buffer) < 9:
                break
            total = self.buffer[7] | self.buffer[8] << 8
            if not 10 <= total <= 4096:
                self.dropped += 1
                del self.buffer[:1]
                continue
            if len(self.buffer) < total:
                break
            raw = bytes(self.buffer[:total])
            del self.buffer[:total]
            frames.append(Frame(
                cmd=raw[5] << 8 | raw[6],
                payload=raw[9:total - 1],
                raw=raw,
                checksum_ok=checksum(raw[:-1]) == raw[-1],
            ))
        return frames
