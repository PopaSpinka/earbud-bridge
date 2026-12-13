"""Computer audio: playback (replies, memos, cues) and the system microphone fallback.

Replies play through the computer's current output. When the earbuds are connected
to this computer, that output *is* the earbuds (A2DP).
"""
from __future__ import annotations

import asyncio
import threading
from typing import Callable

import numpy as np
import sounddevice as sd

from .transports.base import looks_like_earbuds


def tone(notes: list[tuple[float, int]], rate: int = 16_000, volume: float = 0.25) -> np.ndarray:
    parts = []
    for hz, ms in notes:
        t = np.arange(int(rate * ms / 1000)) / rate
        env = np.minimum(1, np.minimum(t, t[::-1]) * 200)  # 5 ms fade in/out
        parts.append(np.sin(2 * np.pi * hz * t) * env if hz else np.zeros_like(t))
    return (np.concatenate(parts) * volume * 32767).astype(np.int16)


CUES = {
    "listen": tone([(660, 70), (0, 30), (880, 90)]),
    "done": tone([(880, 60), (0, 20), (660, 60)]),
    "error": tone([(330, 120), (0, 60), (330, 120)]),
}


class Player:
    """Plays int16 mono PCM one clip at a time; ``stop()`` interrupts."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._stopped = False

    async def play(self, pcm: np.ndarray, rate: int, lead_ms: int = 120) -> bool:
        """Returns False if interrupted. A short silence first lets Bluetooth output wake up."""
        lead = np.zeros(int(rate * lead_ms / 1000), dtype=np.int16)
        data = np.concatenate([lead, np.asarray(pcm, dtype=np.int16)])
        async with self._lock:
            self._stopped = False
            try:
                await asyncio.to_thread(self._blocking_play, data, rate)
            except sd.PortAudioError:
                return False
            return not self._stopped

    @staticmethod
    def _blocking_play(data: np.ndarray, rate: int) -> None:
        sd.play(data, rate)
        sd.wait()

    async def cue(self, name: str) -> None:
        await self.play(CUES[name], 16_000, lead_ms=60)

    def stop(self) -> None:
        self._stopped = True
        sd.stop()


class SystemMic:
    """Computer microphone delivering 16 kHz int16 chunks of ~30 ms to ``on_chunk``.

    Avoids the earbuds' own input: opening it would switch them to the hands-free
    (HFP) profile and ruin playback quality.
    """

    def __init__(self, on_chunk: Callable[[np.ndarray], None]) -> None:
        self.on_chunk = on_chunk
        self._stream: sd.InputStream | None = None
        self.device_name = ""

    @staticmethod
    def pick_device() -> tuple[int | None, str]:
        try:
            default = sd.default.device[0]
            devices = sd.query_devices()
        except sd.PortAudioError:
            return None, ""

        def usable(i: int) -> bool:
            name = devices[i]["name"].lower()
            # Skip the earbuds (HFP) and phones reached through Continuity / Phone Link.
            return (devices[i]["max_input_channels"] > 0 and not looks_like_earbuds(name)
                    and "iphone" not in name and "phone" not in name.split())

        builtin = [i for i in range(len(devices)) if usable(i) and any(
            k in devices[i]["name"].lower() for k in ("macbook", "built-in", "internal", "встроен"))]
        if builtin:
            return builtin[0], devices[builtin[0]]["name"]
        if default is not None and default >= 0 and usable(default):
            return default, devices[default]["name"]
        for i in range(len(devices)):
            if usable(i):
                return i, devices[i]["name"]
        return None, ""

    def start(self) -> bool:
        index, name = self.pick_device()
        if index is None:
            return False
        rate = int(sd.query_devices(index)["default_samplerate"])
        loop = asyncio.get_running_loop()
        block = int(rate * 0.03)
        positions = np.linspace(0, block - 1, 480)

        def callback(indata, frames, time_info, status):
            mono = indata[:, 0].astype(np.float32)
            chunk = np.interp(positions, np.arange(len(mono)), mono) if rate != 16_000 else mono
            loop.call_soon_threadsafe(self.on_chunk, chunk.astype(np.int16))

        try:
            self._stream = sd.InputStream(device=index, channels=1, samplerate=rate,
                                          dtype="int16", blocksize=block, callback=callback)
            self._stream.start()
        except sd.PortAudioError:
            self._stream = None
            return False
        self.device_name = name
        return True

    def stop(self) -> None:
        if self._stream is not None:
            stream, self._stream = self._stream, None
            threading.Thread(target=lambda: (stream.stop(), stream.close()), daemon=True).start()
