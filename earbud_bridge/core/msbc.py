"""mSBC → PCM decoder (16 kHz, mono, 8 subbands, 15 blocks, bitpool 26, 57-byte frames).

Pure Python + NumPy so it runs anywhere. Header parsing, bit allocation and inverse
quantisation follow the SBC spec; the synthesis filter bank is one 80×8 matrix
(see msbc_matrix.py).
"""
from __future__ import annotations

import io
import wave

import numpy as np

from .msbc_matrix import SYNTHESIS

FRAME_SIZE = 57
SYNC = 0xAD
BLOCKS = 15
SUBBANDS = 8
BITPOOL = 26
SAMPLE_RATE = 16_000
SAMPLES_PER_FRAME = BLOCKS * SUBBANDS
_OFFSET8 = (-2, 0, 0, 0, 0, 0, 0, 1)
_MATRIX = np.asarray(SYNTHESIS, dtype=np.float32).reshape(80, 8)


def _allocate(scale: list[int]) -> list[int]:
    """Loudness bit allocation, straight from the SBC spec."""
    bitneed = []
    for sb in range(SUBBANDS):
        if scale[sb] == 0:
            bitneed.append(-5)
        else:
            loud = scale[sb] - _OFFSET8[sb]
            bitneed.append(loud // 2 if loud > 0 else loud)
    bitcount = slicecount = 0
    bitslice = max(bitneed) + 1
    while True:
        bitslice -= 1
        bitcount += slicecount
        slicecount = 0
        for need in bitneed:
            if bitslice + 1 < need < bitslice + 16:
                slicecount += 1
            elif need == bitslice + 1:
                slicecount += 2
        if bitcount + slicecount >= BITPOOL:
            break
    if bitcount + slicecount == BITPOOL:
        bitcount += slicecount
        bitslice -= 1
    bits = [0 if need < bitslice + 2 else min(need - bitslice, 16) for need in bitneed]
    sb = 0
    while bitcount < BITPOOL and sb < SUBBANDS:
        if 2 <= bits[sb] < 16:
            bits[sb] += 1
            bitcount += 1
        elif bitneed[sb] == bitslice + 1 and BITPOOL > bitcount + 1:
            bits[sb] = 2
            bitcount += 2
        sb += 1
    sb = 0
    while bitcount < BITPOOL and sb < SUBBANDS:
        if bits[sb] < 16:
            bits[sb] += 1
            bitcount += 1
        sb += 1
    return bits


class MSBCDecoder:
    """Stateful decoder: feed frames as they arrive; it keeps the filter history."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._history = np.zeros((10, SUBBANDS), dtype=np.float32)  # row 0 = newest

    def decode_frame(self, frame: bytes) -> np.ndarray:
        if len(frame) != FRAME_SIZE or frame[0] != SYNC:
            return np.zeros(0, dtype=np.int16)
        value = int.from_bytes(frame, "big")
        total_bits = FRAME_SIZE * 8
        pos = 32  # four header bytes

        def read(n: int) -> int:
            nonlocal pos
            out = (value >> (total_bits - pos - n)) & ((1 << n) - 1)
            pos += n
            return out

        scale = [read(4) for _ in range(SUBBANDS)]
        bits = _allocate(scale)
        levels = [(1 << b) - 1 for b in bits]
        out = np.empty(SAMPLES_PER_FRAME, dtype=np.float32)
        band = np.zeros(SUBBANDS, dtype=np.float32)
        hist = self._history
        for blk in range(BLOCKS):
            for sb in range(SUBBANDS):
                if bits[sb] == 0:
                    band[sb] = 0.0
                    continue
                raw = read(bits[sb])
                num = ((raw << 1) | 1) << scale[sb]
                band[sb] = num // levels[sb] - (1 << scale[sb])
            hist[1:] = hist[:-1].copy()
            hist[0] = band
            out[blk * 8:(blk + 1) * 8] = hist.reshape(80) @ _MATRIX
        return np.clip(np.rint(out), -32768, 32767).astype(np.int16)

    def decode(self, data: bytes) -> np.ndarray:
        """Decode any whole number of frames."""
        chunks = [self.decode_frame(data[i:i + FRAME_SIZE])
                  for i in range(0, len(data) - FRAME_SIZE + 1, FRAME_SIZE)]
        return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.int16)


def wav_bytes(pcm: np.ndarray, rate: int = SAMPLE_RATE) -> bytes:
    """16-bit mono WAV."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.asarray(pcm, dtype=np.int16).tobytes())
    return buf.getvalue()
