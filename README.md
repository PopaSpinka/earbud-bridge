# earbud-bridge

Use the microphone of **Soundcore AeroFit 2 AI** earbuds with your own software: talk to your own AI
assistant, dictate text or record voice memos. Start a phrase by saying **“Hey Anka”**, holding the
earbud stem, clicking or pressing Space on the computer, or with a **button on an ESP32** over Wi-Fi.
Music keeps playing while you talk.

Everything runs on your computer and is free: speech recognition (Whisper), the voice of the answer
(Piper) and the assistant (a small local model in Ollama). No accounts, no API keys, no cloud.

[![Video: how it works](https://img.youtube.com/vi/ES66j9E5c4M/hqdefault.jpg)](https://youtu.be/ES66j9E5c4M)

▶️ **Video:** https://youtu.be/ES66j9E5c4M · 🇷🇺 **По-русски:** [README.ru.md](README.ru.md)

![earbud-bridge web UI](docs/images/ui-light.png)

> **Unofficial project.** Not affiliated with, endorsed by or sponsored by Anker Innovations or
> Soundcore. It does not modify the earbuds and contains no code from the manufacturer. See
> [Legal](#legal).

## Contents

- [What it does](#what-it-does)
- [Why these earbuds](#why-these-earbuds)
- [Install](#install)
- [First run](#first-run)
- [Using it](#using-it)
- [ESP32 button](#esp32-button)
- [Your own assistant](#your-own-assistant)
- [Use it from your own app](#use-it-from-your-own-app)
- [Settings and files](#settings-and-files)
- [Troubleshooting](#troubleshooting)
- [How it works](#how-it-works)
- [Development](#development)
- [Legal](#legal)
- [Support the project](#support-the-project)
- [License](#license)

## What it does

| Mode | What happens |
| --- | --- |
| **Assistant** | voice → text → your assistant → the answer is spoken in the earbuds |
| **Dictation** | voice → text → clipboard, `dictation.md` and/or your webhook |
| **Memo** | the phrase is saved as a WAV file; play it back in the feed |

| Start a phrase | How | The phrase ends |
| --- | --- | --- |
| Earbuds | say “Hey Anka”, or hold the stem | after a pause (adjustable), or a tap on the stem |
| Screen | hold the big microphone button, or click it once | release, or a pause |
| Keyboard | hold Space | release |
| ESP32 over Wi-Fi | hold the button, or tap once to start and again to stop | release / second tap |
| ESP32 over Bluetooth LE | hold the button | release |
| Typing | type a question under the feed | — |

## Why these earbuds

Most Bluetooth earbuds expose their microphone through the “phone call” profile (HFP). The moment an
app opens the microphone, the earbuds leave the music profile (A2DP) and music drops to call quality
or stops.

AeroFit 2 AI send the microphone as **data** over a separate channel, the one the vendor app uses
for its AI assistant (16 kHz mSBC over RFCOMM). So:

- music and podcasts keep playing in full quality while you talk;
- the earbuds' own wake word (“Hey Anka”) and stem gestures become triggers for *your* software;
- the microphone opens on demand: from a button, a script or a timer.

Other earbuds work too, through the computer's own microphone, but without these extras.

## Install

**1. Install [uv](https://docs.astral.sh/uv/)** (once). It installs the right Python by itself.

macOS, Linux, Raspberry Pi:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Windows (PowerShell):

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

**2. Install earbud-bridge:**

```bash
uv tool install --python 3.12 git+https://github.com/PopaSpinka/earbud-bridge
```

**3. Optional, for real AI answers:** install [Ollama](https://ollama.com) and start it.
earbud-bridge downloads the model it needs by itself. Without Ollama a small built-in demo assistant
answers.

**Linux / Raspberry Pi** also need PortAudio and BlueZ:

```bash
sudo apt install libportaudio2 bluez
```

| Platform | Status |
| --- | --- |
| macOS (Apple Silicon) | tested with the earbuds |
| Linux, Raspberry Pi, Windows | same code over standard RFCOMM sockets, **not tested on hardware yet**: reports and fixes are welcome |

## First run

1. Pair the earbuds with the computer in the system Bluetooth settings and connect them, as you
   would for music.
2. Start it:

   ```bash
   earbud-bridge
   ```

   The browser opens http://localhost:8765.
3. The first launch downloads the speech recognition model (Whisper `small`, ~460 MB) and two voices
   (~60 MB each); with Ollama running, also the assistant model (~520 MB). A banner shows the
   progress. After that everything works offline.
4. **macOS:** allow Bluetooth when asked. macOS only lets apps with a declared reason use Bluetooth,
   so earbud-bridge runs its server inside a small app it generates
   (`~/Library/Application Support/earbud-bridge/Earbud Bridge.app`). If you use the Wi-Fi button,
   also allow incoming network connections when asked.
5. The top bar shows green dots: earbuds, `Whisper`, `Voice`, `Ollama`.

Stop it with Ctrl+C. Update later with `uv tool upgrade earbud-bridge`.

## Using it

- Pick a mode at the top left: **Memo**, **Dictation** or **Assistant**.
- **Hold** the microphone button (or Space) and talk; release to send. A **click** instead of a hold
  listens until you pause.
- Say **“Hey Anka”** or hold the earbud stem, talk, then stop talking: the phrase is sent after the
  pause. A tap on the stem ends it right away.
- The **Pipeline** card shows every step with its time: microphone, transcription, assistant,
  spoken reply.
- The **Feed** keeps the last 200 phrases: play recordings, copy text, replay answers.
- While the assistant is speaking, any trigger interrupts it so you can ask again.

## ESP32 button

A button on any ESP32 starts and stops a phrase. Two firmwares are in [firmware/](firmware/README.md):

- **Wi-Fi** ([EarbudButtonWiFi](firmware/EarbudButtonWiFi/EarbudButtonWiFi.ino)): any ESP32 with
  Wi-Fi and any push button. Set your Wi-Fi, the button pin and the mode at the top of the sketch and
  flash it from the Arduino IDE. The board finds the computer by itself, no IP address needed. Two
  modes: hold to talk, or tap on / tap off. The board also receives the app's state (listening,
  thinking, speaking, microphone level) for an LED or a screen.
- **Bluetooth LE** ([EarbudPTT](firmware/EarbudPTT/EarbudPTT.ino)): Seeed XIAO ESP32S3, no network
  needed.

The button in the video is a round touch screen, Waveshare ESP32-S3-Touch-AMOLED-1.75, with the
button drawn on the screen. It speaks the same Wi-Fi protocol.

The protocol is in [firmware/README.md](firmware/README.md), with an 8-line Python example: anything
that can send a UDP packet can be a button (a Raspberry Pi GPIO, a Stream Deck, a foot pedal).

## Your own assistant

Settings → Assistant → **Who answers**:

| Choice | Who answers |
| --- | --- |
| `auto` (default) | Ollama if it is running, otherwise the built-in demo |
| `ollama` | any local model in [Ollama](https://ollama.com). Default `qwen3:0.6b`: the smallest model that still answers in Russian and English, in ~0.1 s, with reasoning off and one sentence per answer. Pick a bigger one (`gemma3:4b`, `qwen3:4b`…) for better answers |
| `openai` | any OpenAI-compatible server: LM Studio, llama.cpp, vLLM, OpenAI, Groq… |
| `webhook` | your own service: `POST {"text": "...", "history": [...]}` → `{"reply": "..."}` |

The webhook is the easiest way to plug in an agent (Hermes, OpenClaw, n8n or your own code): it
receives the recognised text and returns the text to speak. A complete agent in Python:

```python
# pip install fastapi uvicorn   then   uvicorn my_agent:app --port 9000
# Settings → Assistant: webhook, URL http://localhost:9000/ask
from fastapi import FastAPI

app = FastAPI()

@app.post("/ask")
def ask(body: dict):
    return {"reply": "You said: " + body["text"]}
```

Other assistant settings: the system prompt, spoken replies on/off, the reply length cap, how many
earlier exchanges to send along (0 by default: tiny models answer better without them), and a
follow-up window that keeps the earbud microphone open after a reply.

Dictation can also POST every text to a webhook: `{"text", "source", "ts"}`.

## Use it from your own app

**The server is an API.** Connect to `ws://localhost:8765/ws`: the first message is a full snapshot,
then every event as it happens.

Events (`type`): `stage` (idle, listening, transcribing, thinking, speaking), `step` (pipeline steps
with timings), `level` (microphone level), `feed` (a finished phrase: text, reply, recording),
`devices`, `setup`, `settings`, `log`.

Commands:

```json
{"cmd": "start", "source": "myapp", "ptt": true, "mode": "dictation"}
{"cmd": "stop", "source": "myapp"}
{"cmd": "ask", "text": "What time is it?"}
{"cmd": "settings", "values": {"mode": "assistant"}}
{"cmd": "cancel"}
```

A minimal client (`pip install websockets`): it starts listening and prints the first phrase.

```python
import asyncio, json, websockets

async def main():
    async with websockets.connect("ws://localhost:8765/ws") as ws:
        await ws.send(json.dumps({"cmd": "start", "source": "script", "ptt": False, "mode": "dictation"}))
        async for message in ws:
            event = json.loads(message)
            if event["type"] == "feed":
                print("You said:", event["item"]["text"])
                break

asyncio.run(main())
```

HTTP: `GET /api/state` (the same snapshot), `GET /api/dictation.md`, `GET /recordings/<id>.wav`.

**Or take only the parts you need.** Every folder has one job:

```
earbud_bridge/
  core/          protocol frames, mSBC decoder, end-of-phrase detection, ESP32 packet logic
                 (no I/O, only NumPy: the reference when porting to Swift, Kotlin or C)
  transports/    RFCOMM: macOS IOBluetooth, Linux and Windows sockets
  earbuds.py     handshake, keepalive, microphone on/off, events (wake word, stem, audio)
  triggers/      ESP32 buttons: Wi-Fi (UDP) and Bluetooth LE
  pipeline/      stt.py (Whisper), tts.py (Piper), agent.py (assistants), sinks.py (clipboard, file, webhook)
  bridge.py      the flow: trigger → microphone → phrase → memo / dictation / assistant
  server.py      HTTP + WebSocket API and the web UI (web/)
firmware/        ESP32 button firmware
docs/            the earbud protocol
tests/           reference tests with a real recording from the earbuds
```

Reading the earbuds without the app, given any RFCOMM connection to them (`send` and
`received_bytes` are yours):

```python
from earbud_bridge.core import protocol as P
from earbud_bridge.core.msbc import MSBCDecoder

for cmd, payload, _why in P.HANDSHAKE:
    send(P.build(cmd, payload))
send(P.mic_on())

decoder, assembler = MSBCDecoder(), P.Assembler()
for chunk in received_bytes():
    for frame in assembler.feed(chunk):
        audio = P.msbc_payload(frame)       # 228 bytes = 4 mSBC frames = 30 ms
        if audio:
            pcm = decoder.decode(audio)     # int16, 16 kHz mono
        elif P.conversation_started(frame):
            print("Hey Anka / stem held")
```

The full protocol (frames, commands, handshake, audio, multipoint):
[docs/PROTOCOL.md](docs/PROTOCOL.md).

## Settings and files

Settings are in the web UI (Settings, top right) and are saved in the per-user data folder:

| macOS | Linux | Windows |
| --- | --- | --- |
| `~/Library/Application Support/earbud-bridge` | `~/.local/share/earbud-bridge` | `%LOCALAPPDATA%\earbud-bridge` |

Inside: `settings.json` (only what you changed), `history.json`, `recordings/`, `dictation.md`,
`models/`, `earbud-bridge.log`. Set `EARBUD_BRIDGE_HOME` to use another folder.

Command line: `earbud-bridge [--port 8765] [--host 127.0.0.1] [--no-browser]`. The web UI listens on
this computer only. The Wi-Fi button uses UDP port 8766 on the local network; turn it off in
Settings if you don't need it.

## Troubleshooting

| Problem | Try |
| --- | --- |
| `earbuds not connected` | Connect the earbuds in the system Bluetooth settings first. If they are connected but silent, close the soundcore app on your phone: it may hold the channel. earbud-bridge retries by itself |
| macOS: nothing happens / the app quits | System Settings → Privacy & Security → Bluetooth: allow “Earbud Bridge” |
| “Hey Anka” does nothing | The earbuds must be connected to this computer (green in the top bar). Say it as you would for the vendor app |
| Music switches to call quality | Another app opened the earbuds as a system microphone (HFP). earbud-bridge reads them over the data channel |
| Slow transcription | Pick a smaller Whisper model in Settings (`base`, `tiny`). On Apple Silicon it runs on the GPU |
| ESP32 button not found | Same network, 2.4 GHz Wi-Fi; on macOS allow incoming connections for Python |
| Port 8765 is busy | `earbud-bridge --port 8770` |

The log is in Settings → Log and in `earbud-bridge.log` in the data folder. Found a bug? Open an
[issue](https://github.com/PopaSpinka/earbud-bridge/issues) with your OS, earbud firmware version and
the log.

## How it works

- **Earbuds:** a classic Bluetooth serial channel (RFCOMM), the one the vendor app uses, opened with
  IOBluetooth on macOS and plain sockets on Linux and Windows. After a short handshake the earbuds
  report “conversation started” (wake word or stem) and stream 16 kHz mSBC audio while the
  microphone is open.
- **End of phrase:** decided on the computer from the microphone level (`core/phrase.py`): speech
  starts a phrase, a 1.4 s pause ends it (adjustable). The earbuds only stream audio.
- **Speech to text:** [faster-whisper](https://github.com/SYSTRAN/faster-whisper) with voice
  activity detection; on Apple Silicon on the GPU, ~0.5 s per phrase.
- **Answer:** Ollama, an OpenAI-compatible server, a webhook or the demo; spoken with
  [Piper](https://github.com/OHF-Voice/piper1-gpl) sentence by sentence.
- **Multipoint:** while the microphone is open, the earbuds' audio follows this computer; it closes
  after the answer has been spoken.

## Development

```bash
git clone https://github.com/PopaSpinka/earbud-bridge
cd earbud-bridge
uv venv -p 3.12 && uv pip install -e ".[dev]"
.venv/bin/pytest
.venv/bin/earbud-bridge
```

Pull requests are welcome, especially tests on Linux, Raspberry Pi and Windows, and other earbuds
that send the microphone as data.

## Legal

**Not affiliated.** earbud-bridge is an independent, unofficial project. It is not affiliated with,
endorsed by or sponsored by Anker Innovations Limited or Soundcore. “Soundcore”, “AeroFit” and
“Anker” are trademarks of their owners and are used only to say which device this software works
with. The project uses no logos or other brand assets.

**No vendor code.** The repository contains no code, firmware, apps, binaries, keys or other
material from the manufacturer. The protocol notes were written from observing the Bluetooth traffic
between the author's own earbuds and phone, for interoperability: making the earbuds work with other
software and devices.

**No modification.** earbud-bridge does not change the earbuds' firmware or settings, does not bypass
encryption, DRM or other protection, and does not connect to the manufacturer's servers or accounts.
It sends the same commands the official app sends, over a channel the earbuds offer to a connected
device. The built-in assistant is not removed: it is simply not used while earbud-bridge holds the
connection. The official app keeps working as before.

**Your responsibility.** Use it with your own devices and at your own risk. A firmware update may
change the protocol and stop it working. Check the manufacturer's warranty and terms if that matters
to you. Nothing here is legal advice.

**Privacy.** Audio, transcripts and answers stay on your computer, unless you choose a cloud
assistant or a webhook, in which case the text goes there.

**Third-party software and models** keep their own licenses. earbud-bridge depends on them but does
not include them:

| Component | License |
| --- | --- |
| [piper-tts](https://github.com/OHF-Voice/piper1-gpl) (voice of the answer) | GPL-3.0-or-later |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper), CTranslate2, Whisper models | MIT |
| FastAPI, sounddevice, bleak, platformdirs, ONNX Runtime, pyobjc | MIT |
| uvicorn, httpx, NumPy, PyAV | BSD |
| Hugging Face Hub, tokenizers | Apache-2.0 |
| Piper voices, downloaded on first run | per voice, see each voice's [model card](https://huggingface.co/rhasspy/piper-voices). Some are trained on datasets with non-commercial terms: for a commercial product, pick a voice whose dataset allows it |
| Ollama models | per model: Qwen3 Apache-2.0, Gemma under the Gemma Terms of Use |

If you distribute a product that bundles piper-tts, the GPL applies to that combination.

## Support the project

earbud-bridge is free and open source. If you'd like to say thanks and help it grow, you can
support it through [GitHub Sponsors](https://github.com/sponsors/PopaSpinka) (monthly or once,
any amount), on [Buy Me a Coffee](https://buymeacoffee.com/popaspinka) (by card, no account
needed) or on [Boosty](https://boosty.to/popaspinka). The **Sponsor** button at the top of this
page on GitHub leads there too.

## License

[MIT](LICENSE): free for any use, including commercial, with no warranty. Contributions are
accepted under the same license.
