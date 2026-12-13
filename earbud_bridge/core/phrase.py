"""End-of-phrase detection.

The earbuds stream audio until told to stop: they have no "the user stopped talking"
signal of their own. So the app decides, by level: loud packets in a row mean speech
started; a pause of ``quiet_seconds`` after speech closes the phrase. With push-to-talk
the release closes the phrase instead and pauses are ignored.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np


@dataclass
class PhraseSettings:
    quiet_seconds: float = 1.4       # a pause this long after speech ends the phrase
    speech_level: float = 0.20       # 0..1 level that counts as speech
    speech_ticks_to_start: int = 10  # 10 × 30 ms of speech in a row: a cough is not speech
    no_speech_timeout: float = 6.0   # nothing said this long: accidental trigger, cancel
    max_seconds: float = 25.0        # hard limit for one phrase
    min_seconds: float = 0.25        # shorter phrases are not sent anywhere
    tick_seconds: float = 0.03       # one earbud packet = 30 ms


def level(samples: np.ndarray) -> float:
    """Same scale as the iPhone app: −50 dB and quieter → 0, 0 dB → 1."""
    if not len(samples):
        return 0.0
    rms = math.sqrt(float(np.mean(np.square(samples.astype(np.float64)))))
    db = 20 * math.log10(rms / 32768 + 1e-9)
    return min(1.0, max(0.0, (db + 50) / 50))


@dataclass
class Endpointer:
    """Feed it audio chunks; it tells you when (and why) the phrase is over."""

    settings: PhraseSettings = field(default_factory=PhraseSettings)
    push_to_talk: bool = False
    elapsed: float = 0.0
    spoke: bool = False
    _speech_ticks: int = 0
    _quiet_ticks: int = 0
    last_level: float = 0.0

    def feed(self, samples: np.ndarray, sample_rate: int = 16_000) -> str | None:
        """Returns None to keep listening, "done:<why>" to send, "cancel:<why>" to drop."""
        s = self.settings
        self.elapsed += len(samples) / sample_rate
        self.last_level = level(samples)
        if self.last_level >= s.speech_level:
            self._speech_ticks += 1
            self._quiet_ticks = 0
        else:
            self._quiet_ticks += 1
        if self._speech_ticks >= s.speech_ticks_to_start:
            self.spoke = True
        if self.elapsed >= s.max_seconds:
            return f"done:limit {int(s.max_seconds)} s"
        if self.push_to_talk:
            return None
        chunk = len(samples) / sample_rate or s.tick_seconds
        if self.spoke and self._quiet_ticks * chunk >= s.quiet_seconds:
            return "done:pause"
        if not self.spoke and self.elapsed >= s.no_speech_timeout:
            return "cancel:no speech"
        return None
