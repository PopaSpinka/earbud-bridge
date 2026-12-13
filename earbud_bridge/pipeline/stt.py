"""Speech to text: faster-whisper, fully local. The model downloads on first use.

Replace this module (one function: ``transcribe(pcm16k) -> text``) to plug in any other
engine: a cloud API, whisper.cpp, Apple Speech, Vosk…
"""
from __future__ import annotations

import os
import platform
import threading

import numpy as np

from ..config import MODELS_DIR


class WhisperSTT:
    def __init__(self, model: str = "small", language: str = "auto") -> None:
        self.model_name = model
        self.language = language
        self._model = None
        self._lock = threading.Lock()
        self.state = "missing"   # missing | loading | ready | error
        self.error = ""
        self.device = ""

    def configure(self, model: str, language: str) -> None:
        if model != self.model_name:
            with self._lock:
                self._model = None
                self.state = "missing"
            self.model_name = model
        self.language = language

    def load(self) -> None:
        """Blocking: downloads (first time) and loads the model."""
        with self._lock:
            if self._model is not None:
                return
            self.state = "loading"
            try:
                from faster_whisper import WhisperModel

                root = str(MODELS_DIR / "whisper")
                self._model = None
                if platform.system() == "Darwin" and platform.machine() == "arm64":
                    try:  # Apple GPU: ~3× faster than the CPU on an M-series Mac
                        self._model = WhisperModel(self.model_name, device="mps", compute_type="float16",
                                                   download_root=root)
                        self.device = "Apple GPU"
                    except Exception:
                        self._model = None
                if self._model is None:
                    self._model = WhisperModel(self.model_name, device="cpu", compute_type="int8",
                                               cpu_threads=os.cpu_count() or 4, download_root=root)
                    self.device = "CPU"
                # The first run compiles kernels: do it now, not on the user's first phrase.
                list(self._model.transcribe(np.zeros(16_000, dtype=np.float32), beam_size=1)[0])
                self.state = "ready"
            except Exception as e:  # network, disk, unsupported CPU…
                self.state, self.error = "error", str(e)
                raise

    def transcribe(self, pcm: np.ndarray) -> tuple[str, str]:
        """Blocking. Returns (text, detected_language)."""
        self.load()
        audio = np.asarray(pcm, dtype=np.float32) / 32768.0
        segments, info = self._model.transcribe(
            audio,
            language=None if self.language == "auto" else self.language,
            beam_size=1,
            # No temperature fallback: on silence it retries up to 5 times and takes ~15 s.
            temperature=0.0,
            # Silero VAD drops silence before decoding: no hallucinated text, fast on empty input.
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500},
            condition_on_previous_text=False,
        )
        text = " ".join(s.text.strip() for s in segments).strip()
        return text, info.language
