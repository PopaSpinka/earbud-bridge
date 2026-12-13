"""Settings and storage locations. Everything lives in one per-user data folder."""
from __future__ import annotations

import json
import os
import platform
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from platformdirs import user_data_dir

DATA_DIR = Path(os.environ.get("EARBUD_BRIDGE_HOME") or user_data_dir("earbud-bridge", appauthor=False))
RECORDINGS_DIR = DATA_DIR / "recordings"
MODELS_DIR = DATA_DIR / "models"
SETTINGS_FILE = DATA_DIR / "settings.json"
HISTORY_FILE = DATA_DIR / "history.json"
DICTATION_FILE = DATA_DIR / "dictation.md"
LOG_FILE = DATA_DIR / "earbud-bridge.log"


def is_raspberry_pi() -> bool:
    try:
        return "raspberry pi" in Path("/proc/device-tree/model").read_text().lower()
    except OSError:
        return False


DEFAULT_OLLAMA_MODEL = "qwen3:0.6b"
DEFAULT_SYSTEM_PROMPT = (
    "You are a voice assistant speaking through earbuds. Reply in the user's language "
    "with ONE short sentence, at most 15 words. Plain text, no markdown, no lists, no emoji."
)
# Values earlier versions wrote to settings.json as defaults: treat them as "not set".
_LEGACY_DEFAULTS = {
    "ollama_model": {""},
    "system_prompt": {
        "You are a voice assistant speaking through earbuds. Answer in the user's language, "
        "in one to three short sentences, plain text without markdown or lists.",
    },
}


@dataclass
class Settings:
    mode: str = "assistant"              # memo | dictation | assistant
    language: str = "auto"               # whisper language code or "auto"
    stt_model: str = "base" if is_raspberry_pi() else "small"
    # Assistant: demo (built in) | ollama | openai (any OpenAI-compatible server) | webhook
    agent: str = "auto"                  # auto = ollama if running, else demo
    ollama_url: str = "http://localhost:11434"
    # The smallest model that still answers in Russian: ~520 MB, replies in ~0.1 s on a laptop.
    # Downloaded automatically when Ollama is running and the model is missing.
    ollama_model: str = DEFAULT_OLLAMA_MODEL
    reply_max_tokens: int = 60           # hard cap on reply length (≈ one or two sentences)
    # Earlier exchanges sent with each question. 0 = every question stands alone: tiny models
    # answer better that way and don't echo their last reply. Raise it for bigger models.
    memory_turns: int = 0
    openai_url: str = "https://api.openai.com/v1"
    openai_key: str = ""
    openai_model: str = "gpt-4o-mini"
    webhook_agent_url: str = ""          # POST {"text": ...} → {"reply": ...}
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    voice_ru: str = "ru_RU-irina-medium"
    voice_en: str = "en_US-lessac-medium"
    speak_replies: bool = True
    follow_up_seconds: float = 0.0       # keep listening after a reply (0 = off)
    # Dictation sinks
    copy_to_clipboard: bool = True
    append_to_file: bool = True
    webhook_url: str = ""                # POST {"text", "source", "ts"} for every dictation
    # Phrase end detection
    quiet_seconds: float = 1.4
    speech_level: float = 0.20
    # Hardware
    earbuds_enabled: bool = True
    earbuds_address: str = ""            # Linux/Windows: MAC if auto-detect fails
    earbuds_channel: int = 0             # 0 = ask SDP / default 5
    use_system_mic: bool = True          # fall back to the computer microphone without earbuds
    esp32_enabled: bool = True
    esp32_address: str = ""              # remembered after the first connection
    wifi_button_enabled: bool = True     # ESP32 button over Wi-Fi: UDP on the local network
    wifi_button_port: int = 8766
    cues: bool = True                    # short beeps when listening starts / fails

    @classmethod
    def load(cls) -> "Settings":
        try:
            raw = json.loads(SETTINGS_FILE.read_text())
        except (OSError, ValueError):
            raw = {}
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in raw.items()
                      if k in known and v not in _LEGACY_DEFAULTS.get(k, ())})

    def save(self) -> None:
        """Store only what the user changed, so new defaults reach existing installs."""
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        default = Settings()
        changed = {k: v for k, v in asdict(self).items() if v != getattr(default, k)}
        SETTINGS_FILE.write_text(json.dumps(changed, ensure_ascii=False, indent=2))

    def update(self, values: dict) -> None:
        for f in fields(self):
            if f.name in values:
                value = values[f.name]
                kind = type(getattr(self, f.name))
                try:
                    setattr(self, f.name, kind(value) if not isinstance(value, kind) else value)
                except (TypeError, ValueError):
                    pass
        self.save()

    def public(self) -> dict:
        data = asdict(self)
        data["openai_key"] = "••••" if self.openai_key else ""
        return data


def ensure_dirs() -> None:
    for d in (DATA_DIR, RECORDINGS_DIR, MODELS_DIR):
        d.mkdir(parents=True, exist_ok=True)


SYSTEM = platform.system()  # Darwin | Linux | Windows
