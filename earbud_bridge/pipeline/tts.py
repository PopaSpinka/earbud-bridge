"""Text to speech: Piper, fully local. Voices download on first use (~60 MB each).

Falls back to the operating system voice (macOS ``say``, Linux ``espeak-ng``, Windows
SAPI) if Piper is unavailable. Replace ``synthesize(text) -> (pcm, rate)`` to plug in
anything else.
"""
from __future__ import annotations

import os
import platform
import re
import subprocess
import tempfile
import threading
import wave
from pathlib import Path

import numpy as np

from ..config import MODELS_DIR

VOICE_DIR = MODELS_DIR / "piper"
_CYRILLIC = re.compile(r"[а-яё]", re.I)


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?…])\s+", text.strip())
    out, buf = [], ""
    for p in parts:
        buf = f"{buf} {p}".strip()
        if len(buf) >= 40:  # don't synthesize tiny fragments separately
            out.append(buf)
            buf = ""
    if buf:
        out.append(buf)
    return out


class PiperTTS:
    def __init__(self, voice_ru: str, voice_en: str) -> None:
        self.voices = {"ru": voice_ru, "en": voice_en}
        self._loaded: dict[str, object] = {}
        self._lock = threading.Lock()
        self.state = "missing"
        self.error = ""

    def configure(self, voice_ru: str, voice_en: str) -> None:
        self.voices = {"ru": voice_ru, "en": voice_en}

    def _voice(self, lang: str):
        name = self.voices[lang]
        with self._lock:
            if name in self._loaded:
                return self._loaded[name]
            from piper_tts import PiperVoice
            from piper_tts.download_voices import download_voice

            VOICE_DIR.mkdir(parents=True, exist_ok=True)
            model = VOICE_DIR / f"{name}.onnx"
            if not model.exists():
                self.state = "loading"
                download_voice(name, VOICE_DIR)
            voice = PiperVoice.load(model)
            self._loaded[name] = voice
            self.state = "ready"
            return voice

    def prepare(self) -> None:
        """Blocking: download and load both voices."""
        try:
            for lang in self.voices:
                self._voice(lang)
        except Exception as e:
            self.state, self.error = "error", str(e)
            raise

    def synthesize(self, text: str) -> tuple[np.ndarray, int]:
        lang = "ru" if _CYRILLIC.search(text) else "en"
        try:
            voice = self._voice(lang)
            chunks = [c.audio_int16_array for c in voice.synthesize(text)]
            pcm = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.int16)
            return pcm.astype(np.int16), int(voice.config.sample_rate)
        except Exception:
            return system_voice(text)


def system_voice(text: str) -> tuple[np.ndarray, int]:
    """OS voice as a last resort."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "say.wav"
        system = platform.system()
        if system == "Darwin":
            subprocess.run(["say", "-o", str(out), "--data-format=LEI16@22050", text], check=True)
        elif system == "Windows":
            script = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                      f"$s.SetOutputToWaveFile('{out}'); $s.Speak($env:EB_TEXT); $s.Dispose()")
            subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True,
                           env={**os.environ, "EB_TEXT": text})
        else:
            subprocess.run(["espeak-ng", "-w", str(out), text], check=True)
        with wave.open(str(out)) as w:
            pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
            if w.getnchannels() > 1:
                pcm = pcm.reshape(-1, w.getnchannels())[:, 0]
            return pcm.copy(), w.getframerate()
