"""The orchestrator: triggers → microphone → phrase → memo / dictation / assistant.

Every step is announced as an event, which the web UI renders live. To embed the
system in your own software you typically keep this file's flow and swap the pieces in
pipeline/ (speech recognition, assistant, speech, sinks).
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import time
import uuid
from typing import Any

import numpy as np

from . import config
from .audio import Player, SystemMic
from .config import HISTORY_FILE, RECORDINGS_DIR, Settings
from .core.msbc import SAMPLE_RATE, wav_bytes
from .core.phrase import Endpointer, PhraseSettings
from .pipeline import sinks
from .pipeline.agent import Agent
from .pipeline.stt import WhisperSTT
from .pipeline.tts import PiperTTS, split_sentences

SOURCES = {"screen": "Screen", "earbuds": "Earbuds", "esp32": "ESP32", "keyboard": "Keyboard", "text": "Text"}
REPLY_TAIL = 1.5      # keep the earbud mic open this long after the reply (see docs/PROTOCOL.md)
MIC_HOLD_LIMIT = 60   # never hold the earbud mic longer than this waiting for a reply


class Turn:
    def __init__(self, source: str, mode: str, ptt: bool, audio: str, ps: PhraseSettings) -> None:
        self.id = uuid.uuid4().hex[:10]
        self.source = source
        self.mode = mode
        self.ptt = ptt
        self.audio = audio  # earbuds | system
        self.chunks: list[np.ndarray] = []
        self.endpointer = Endpointer(settings=ps, push_to_talk=ptt)
        self.started = time.monotonic()
        self.got_audio = False
        self.follow_up = False


class Bridge:
    def __init__(self, settings: Settings) -> None:
        self.s = settings
        self.subscribers: set[asyncio.Queue] = set()
        self.player = Player()
        self.mic = SystemMic(self._on_system_audio)
        self.stt = WhisperSTT(settings.stt_model, settings.language)
        self.tts = PiperTTS(settings.voice_ru, settings.voice_en)
        self.agent = Agent(settings)
        self.earbuds = None
        self.esp32 = None
        self.wifi_button = None
        self.stage = "idle"     # idle | listening | transcribing | thinking | speaking | saving
        self.turn: Turn | None = None
        self.history: list[dict] = self._load_history()
        self.logs: list[str] = []
        self._tasks: dict[str, asyncio.Task] = {}
        self._level_tick = 0
        self._hold_task: asyncio.Task | None = None

    # ── events ──

    def emit(self, kind: str, **data: Any) -> None:
        message = {"type": kind, **data}
        if self.wifi_button:  # the Wi-Fi button animates with the app
            if kind == "stage":
                self.wifi_button.notify(stage=data["stage"])
            elif kind == "level":
                self.wifi_button.notify(level=data["value"])
            elif kind == "devices":
                self.wifi_button.notify(earbuds=(data.get("earbuds") or {}).get("state") == "ready")
        for q in list(self.subscribers):
            if q.qsize() < 500:
                q.put_nowait(message)

    def log(self, text: str) -> None:
        line = f"{dt.datetime.now():%H:%M:%S} {text}"
        self.logs = (self.logs + [line])[-300:]
        print(line, flush=True)
        self.emit("log", line=line)

    def snapshot(self) -> dict:
        return {
            "type": "snapshot",
            "stage": self.stage,
            "turn": self._turn_info(),
            "settings": self.s.public(),
            "devices": self.devices(),
            "setup": self.setup_info(),
            "history": self.history[-100:],
            "logs": self.logs[-100:],
            "platform": config.SYSTEM,
        }

    def devices(self) -> dict:
        mic_index, mic_name = SystemMic.pick_device() if self.s.use_system_mic else (None, "")
        return {
            "earbuds": self.earbuds.info() if self.earbuds else {"state": "disabled"},
            "esp32": self.esp32.info() if self.esp32 else {"state": "disabled"},
            "wifi_button": self.wifi_button.info() if self.wifi_button else {"state": "disabled"},
            "system_mic": mic_name if mic_index is not None else "",
        }

    def setup_info(self) -> dict:
        return {
            "stt": {"state": self.stt.state, "model": self.stt.model_name, "device": self.stt.device,
                    "error": self.stt.error},
            "tts": {"state": self.tts.state, "voices": list(self.tts.voices.values()), "error": self.tts.error},
            "agent": {"backend": self.agent.backend, "label": self.agent.label()},
        }

    def _turn_info(self) -> dict | None:
        t = self.turn
        return {"id": t.id, "source": t.source, "mode": t.mode, "ptt": t.ptt, "audio": t.audio} if t else None

    def _set_stage(self, stage: str) -> None:
        self.stage = stage
        self.emit("stage", stage=stage, turn=self._turn_info())

    def _step(self, turn: Turn, step: str, status: str, detail: str = "") -> None:
        self.emit("step", turn=turn.id, step=step, status=status, detail=detail)

    # ── lifecycle ──

    async def start(self) -> None:
        config.ensure_dirs()
        self._tasks["prepare"] = asyncio.create_task(self._prepare_models())
        self.apply_hardware()

    def apply_hardware(self) -> None:
        if self.s.earbuds_enabled and "earbuds" not in self._tasks:
            from .earbuds import Earbuds
            self.earbuds = Earbuds(self._on_earbuds, self.s.earbuds_address, self.s.earbuds_channel)
            self._tasks["earbuds"] = asyncio.create_task(self.earbuds.run())
        elif not self.s.earbuds_enabled and "earbuds" in self._tasks:
            self._tasks.pop("earbuds").cancel()
            self.earbuds.close()
            self.earbuds = None
        if self.s.esp32_enabled and "esp32" not in self._tasks:
            from .triggers.esp32 import ESP32Button
            self.esp32 = ESP32Button(self._on_esp32_edge, lambda info: self.emit("devices", **self.devices()),
                                     self.s.esp32_address, self._remember_esp32)
            self._tasks["esp32"] = asyncio.create_task(self.esp32.run())
        elif not self.s.esp32_enabled and "esp32" in self._tasks:
            self._tasks.pop("esp32").cancel()
            self.esp32 = None
        self.emit("devices", **self.devices())

        if self.s.wifi_button_enabled and "wifi_button" not in self._tasks:
            from .triggers.wifi_button import WiFiButton
            self.wifi_button = WiFiButton(self._on_esp32_edge, lambda info: self.emit("devices", **self.devices()),
                                          self.s.wifi_button_port)
            self.wifi_button.earbuds = bool(self.earbuds and self.earbuds.info().get("state") == "ready")
            self._tasks["wifi_button"] = asyncio.create_task(self.wifi_button.run())
        elif not self.s.wifi_button_enabled and "wifi_button" in self._tasks:
            self._tasks.pop("wifi_button").cancel()
            self.wifi_button = None

    def _remember_esp32(self, address: str) -> None:
        self.s.update({"esp32_address": address})

    async def stop(self) -> None:
        self.player.stop()
        self.mic.stop()
        for task in self._tasks.values():
            task.cancel()
        if self.earbuds:
            self.earbuds.close()

    async def _prepare_models(self) -> None:
        """Download and load everything on first launch, so the first phrase is fast."""
        self.agent.on_change = self._refresh_agent
        await self.agent.resolve()
        if self.agent.status:
            self.log(f"assistant: {self.agent.status}")
        self.emit("setup", **self.setup_info())
        for name, job in (("speech recognition", self.stt.load), ("voice", self.tts.prepare)):
            self.log(f"preparing {name}…")
            self.emit("setup", **self.setup_info())
            try:
                await asyncio.to_thread(job)
                self.log(f"{name} ready")
            except Exception as e:
                self.log(f"{name} failed: {e}")
            self.emit("setup", **self.setup_info())

    def update_settings(self, values: dict) -> None:
        if values.get("openai_key") == "••••":
            values.pop("openai_key")
        self.s.update(values)
        self.stt.configure(self.s.stt_model, self.s.language)
        self.tts.configure(self.s.voice_ru, self.s.voice_en)
        self.apply_hardware()
        if {"stt_model", "voice_ru", "voice_en"} & values.keys():
            self._tasks["prepare"] = asyncio.create_task(self._prepare_models())
        else:
            asyncio.create_task(self._refresh_agent())
        self.emit("settings", settings=self.s.public())

    async def _refresh_agent(self) -> None:
        await self.agent.resolve()
        self.log(f"assistant: {self.agent.label()}")
        self.emit("setup", **self.setup_info())

    # ── triggers ──

    def _on_earbuds(self, kind: str, data: Any) -> None:
        if kind == "audio":
            self._on_audio("earbuds", data)
        elif kind == "wake":
            self.start_turn("earbuds", ptt=False)
        elif kind == "tap_end":
            if self.stage == "listening" and self.turn and self.turn.audio == "earbuds":
                asyncio.get_running_loop().call_later(0.5, self.finish_turn, "tap on the stem")
            elif self.stage == "speaking":
                self.player.stop()
        elif kind == "state":
            self.emit("devices", **self.devices())
        elif kind == "log":
            self.log(str(data))

    def _on_esp32_edge(self, edge: str) -> None:
        if edge == "pressed":
            self.log("ESP32 button pressed")
            self.start_turn("esp32", ptt=True)
        elif edge == "released":
            self.log("ESP32 button released")
            self.end_ptt("esp32")
        else:
            self.log("ESP32 button lost: cancelling")
            if self.turn and self.turn.source == "esp32" and self.stage == "listening":
                self.finish_turn("button connection lost", cancel=True)

    def start_turn(self, source: str, ptt: bool, mode: str | None = None) -> bool:
        if self.stage == "speaking":
            self.player.stop()  # barge in: a new question interrupts the reply
            self._cancel_hold()  # the earbud mic stays open and is reused
            self.turn = None
            self._set_stage("idle")
        if self.stage != "idle":
            self.log(f"{SOURCES.get(source, source)}: busy ({self.stage}), ignored")
            return False
        if self.earbuds and self.earbuds.ready:
            audio = "earbuds"
        elif self.s.use_system_mic:
            audio = "system"
        else:
            self.log("no microphone: connect the earbuds or allow the system microphone")
            return False
        ps = PhraseSettings(quiet_seconds=self.s.quiet_seconds, speech_level=self.s.speech_level)
        turn = Turn(source, mode or self.s.mode, ptt, audio, ps)
        self.turn = turn
        self._set_stage("listening")
        self._step(turn, "mic", "active", "earbud mic (mSBC)" if audio == "earbuds" else self.mic.pick_device()[1])
        self.log(f"listening: {SOURCES.get(source, source)}, {turn.mode}, {'hold to talk' if ptt else 'pause ends'}")
        if audio == "earbuds":
            self._cancel_hold()
            if not self.earbuds.mic_open:
                self.earbuds.open_mic()
            self._tasks[f"watch-{turn.id}"] = asyncio.create_task(self._watch_earbud_mic(turn))
        elif not self.mic.start():
            self.log("system microphone did not open")
            self._fail(turn, "microphone did not open")
            return False
        if self.s.cues and source != "earbuds":  # the earbuds play their own tone on wake
            asyncio.create_task(self.player.cue("listen"))
        return True

    def end_ptt(self, source: str) -> None:
        if self.turn and self.turn.ptt and self.turn.source == source and self.stage == "listening":
            self.finish_turn("released")

    def unlatch(self, source: str) -> None:
        """A quick click instead of a hold: let a pause end the phrase."""
        if self.turn and self.turn.source == source and self.stage == "listening":
            self.turn.ptt = False
            self.turn.endpointer.push_to_talk = False
            self.emit("stage", stage=self.stage, turn=self._turn_info())

    async def _watch_earbud_mic(self, turn: Turn) -> None:
        """No audio after open: ask again (up to 3 times), give up after 4 s."""
        kicks = 0
        while self.turn is turn and self.stage == "listening":
            await asyncio.sleep(0.5)
            if turn.got_audio:
                return
            waited = time.monotonic() - turn.started
            if waited >= 4 and not turn.follow_up:
                self.finish_turn("earbud mic did not open", cancel=True)
                return
            if waited >= 1.5 * (kicks + 1) and kicks < 3:
                kicks += 1
                self.earbuds.kick_mic()

    # ── audio in ──

    def _on_system_audio(self, pcm: np.ndarray) -> None:
        self._on_audio("system", pcm)

    def _on_audio(self, origin: str, pcm: np.ndarray) -> None:
        turn = self.turn
        if turn is None or self.stage != "listening" or turn.audio != origin:
            return
        turn.got_audio = True
        turn.chunks.append(pcm)
        verdict = turn.endpointer.feed(pcm, SAMPLE_RATE)
        self._level_tick += 1
        if self._level_tick % 3 == 0:
            self.emit("level", value=round(turn.endpointer.last_level, 3),
                      seconds=round(turn.endpointer.elapsed, 1))
        if verdict:
            kind, _, why = verdict.partition(":")
            if turn.follow_up and kind == "cancel":
                why = "no follow-up"
            self.finish_turn(why, cancel=kind == "cancel")

    # ── phrase done ──

    def finish_turn(self, why: str, cancel: bool = False) -> None:
        turn = self.turn
        if turn is None or self.stage != "listening":
            return
        if turn.audio == "system":
            self.mic.stop()
        pcm = np.concatenate(turn.chunks) if turn.chunks else np.zeros(0, dtype=np.int16)
        seconds = len(pcm) / SAMPLE_RATE
        spoke = turn.endpointer.spoke or turn.ptt
        if cancel or not spoke or seconds < turn.endpointer.settings.min_seconds:
            reason = why if cancel else ("too short" if spoke else "no speech")
            self.log(f"phrase dropped: {reason}")
            self._step(turn, "mic", "skip", reason)
            self._release_earbud_mic()
            self.turn = None
            self._set_stage("idle")
            if not turn.follow_up and self.s.cues:
                asyncio.create_task(self.player.cue("error"))
            return
        self.log(f"phrase done ({why}): {seconds:.1f} s")
        self._step(turn, "mic", "done", f"{seconds:.1f} s")
        # Assistant: keep the earbud mic open until the reply has played. An open mic is
        # what keeps the earbuds' audio on this computer (multipoint), and the earbuds play
        # their "end" tone when it closes; after the reply it doesn't interrupt anything.
        if not (turn.mode == "assistant" and turn.audio == "earbuds"):
            self._release_earbud_mic()
        else:
            self._hold_task = asyncio.create_task(self._hold_limit())
        self._tasks[f"turn-{turn.id}"] = asyncio.create_task(self._process(turn, pcm, seconds))

    async def _hold_limit(self) -> None:
        await asyncio.sleep(MIC_HOLD_LIMIT)
        self._release_earbud_mic()

    def _cancel_hold(self) -> None:
        if self._hold_task:
            self._hold_task.cancel()
            self._hold_task = None

    def _release_earbud_mic(self) -> None:
        self._cancel_hold()
        if self.earbuds and self.earbuds.mic_open:
            self.earbuds.close_mic()

    async def _process(self, turn: Turn, pcm: np.ndarray, seconds: float) -> None:
        item = {"id": turn.id, "ts": dt.datetime.now().isoformat(timespec="seconds"),
                "source": turn.source, "mode": turn.mode, "seconds": round(seconds, 1),
                "audio": f"/recordings/{turn.id}.wav", "timings": {}}
        await asyncio.to_thread((RECORDINGS_DIR / f"{turn.id}.wav").write_bytes, wav_bytes(pcm))
        try:
            if turn.mode == "memo":
                self._set_stage("saving")
                self._step(turn, "stt", "skip")
                self._step(turn, "out", "done", "saved")
                self._add_history(item)
                if self.s.cues:
                    await self.player.cue("done")
                return
            text = await self._transcribe(turn, pcm, item)
            if not text:
                item["error"] = "nothing recognised"
                self._add_history(item)
                if self.s.cues:
                    await self.player.cue("error")
                return
            item["text"] = text
            if turn.mode == "dictation":
                await self._deliver_dictation(turn, text, item)
            else:
                await self._answer(turn, text, item)
        except Exception as e:
            self.log(f"error: {e}")
            item["error"] = str(e)
            self._add_history(item)
            self._step(turn, "out", "error", str(e)[:80])
            if self.s.cues:
                await self.player.cue("error")
        finally:
            await self._turn_over(turn)

    async def _transcribe(self, turn: Turn, pcm: np.ndarray, item: dict) -> str:
        self._set_stage("transcribing")
        self._step(turn, "stt", "active", f"Whisper {self.stt.model_name} · {self.stt.device or 'loading'}")
        t0 = time.monotonic()
        text, lang = await asyncio.to_thread(self.stt.transcribe, pcm)
        item["timings"]["stt"] = round(time.monotonic() - t0, 2)
        item["lang"] = lang
        self._step(turn, "stt", "done" if text else "skip", f"{item['timings']['stt']:.1f} s" if text else "no speech")
        self.log(f"recognised ({lang}, {item['timings']['stt']:.1f} s): {text!r}")
        return text

    async def _deliver_dictation(self, turn: Turn, text: str, item: dict) -> None:
        self._set_stage("saving")
        self._step(turn, "out", "active")
        done = []
        if self.s.copy_to_clipboard and await asyncio.to_thread(sinks.copy_to_clipboard, text):
            done.append("clipboard")
        if self.s.append_to_file and await asyncio.to_thread(sinks.append_to_file, text, turn.source):
            done.append("file")
        if self.s.webhook_url:
            done.append("webhook" if await sinks.post_webhook(self.s.webhook_url, text, turn.source) else "webhook failed")
        item["sinks"] = done
        self._step(turn, "out", "done", ", ".join(done) or "shown only")
        self._add_history(item)
        if self.s.cues:
            await self.player.cue("done")

    async def _answer(self, turn: Turn, text: str, item: dict) -> None:
        self._set_stage("thinking")
        await self.agent.resolve()
        self._step(turn, "agent", "active", self.agent.label())
        t0 = time.monotonic()
        reply = await self.agent.reply(text)
        item["timings"]["agent"] = round(time.monotonic() - t0, 2)
        item["reply"] = reply
        item["agent"] = self.agent.label()
        self._step(turn, "agent", "done", f"{item['timings']['agent']:.1f} s")
        self._add_history(item)
        if self.s.speak_replies and reply:
            await self._speak(turn, reply, item)
        else:
            self._step(turn, "tts", "skip")

    async def _speak(self, turn: Turn, reply: str, item: dict) -> None:
        """Synthesize sentence by sentence and start playing the first one right away."""
        self._set_stage("speaking")
        self._step(turn, "tts", "active", "Piper")
        t0 = time.monotonic()
        queue: asyncio.Queue = asyncio.Queue()

        async def produce():
            for sentence in split_sentences(reply):
                await queue.put(await asyncio.to_thread(self.tts.synthesize, sentence))
            await queue.put(None)

        producer = asyncio.create_task(produce())
        first = True
        try:
            while (clip := await queue.get()) is not None:
                if first:
                    item["timings"]["tts"] = round(time.monotonic() - t0, 2)
                    self._step(turn, "tts", "active", f"first audio in {item['timings']['tts']:.1f} s")
                    first = False
                if not await self.player.play(*clip) or self.stage != "speaking":
                    break
        finally:
            producer.cancel()
        self._step(turn, "tts", "done", f"{time.monotonic() - t0:.1f} s")
        if "id" in item:
            self._add_history(item)  # now with the speech timing

    async def _turn_over(self, turn: Turn) -> None:
        if self.turn is not turn:
            return
        follow = (turn.mode == "assistant" and turn.audio == "earbuds" and not turn.ptt
                  and self.s.follow_up_seconds >= 0.5 and self.earbuds and self.earbuds.mic_open)
        if turn.mode == "assistant" and turn.audio == "earbuds":
            await asyncio.sleep(REPLY_TAIL)
            if self.turn is not turn:
                return
        self.turn = None
        self._set_stage("idle")
        if follow:
            self._start_follow_up(turn)
        else:
            self._release_earbud_mic()

    def _start_follow_up(self, previous: Turn) -> None:
        """Mic is still open: listen a little longer so the user can just keep talking."""
        ps = PhraseSettings(quiet_seconds=self.s.quiet_seconds, speech_level=self.s.speech_level,
                            no_speech_timeout=self.s.follow_up_seconds)
        turn = Turn(previous.source, "assistant", False, "earbuds", ps)
        turn.follow_up = True
        self.turn = turn
        self._set_stage("listening")
        self._step(turn, "mic", "active", f"follow-up {self.s.follow_up_seconds:.1f} s")
        self.log(f"listening for a follow-up for {self.s.follow_up_seconds:.1f} s")

    def _fail(self, turn: Turn, why: str) -> None:
        self._step(turn, "mic", "error", why)
        self.turn = None
        self._set_stage("idle")
        if self.s.cues:
            asyncio.create_task(self.player.cue("error"))

    # ── text and controls from the UI ──

    async def ask_text(self, text: str, mode: str | None = None) -> None:
        if self.stage == "speaking":
            self.player.stop()
        if self.stage not in ("idle", "speaking"):
            return
        turn = Turn("text", mode or "assistant", True, "none", PhraseSettings())
        self.turn = turn
        item = {"id": turn.id, "ts": dt.datetime.now().isoformat(timespec="seconds"), "source": "text",
                "mode": turn.mode, "text": text, "timings": {}}
        self._step(turn, "mic", "skip", "typed")
        self._step(turn, "stt", "skip", "typed")
        try:
            if turn.mode == "dictation":
                await self._deliver_dictation(turn, text, item)
            else:
                await self._answer(turn, text, item)
        except Exception as e:
            item["error"] = str(e)
            self._add_history(item)
            self.log(f"error: {e}")
        finally:
            await self._turn_over(turn)

    async def replay(self, item_id: str) -> None:
        item = next((h for h in self.history if h["id"] == item_id), None)
        if not item or not item.get("reply") or self.stage not in ("idle",):
            return
        turn = Turn("text", "assistant", True, "none", PhraseSettings())
        self.turn = turn
        try:
            await self._speak(turn, item["reply"], {"timings": {}})
        finally:
            self.turn = None
            self._set_stage("idle")

    def stop_all(self) -> None:
        self.player.stop()
        if self.stage == "listening":
            self.finish_turn("stopped", cancel=True)

    # ── history ──

    def _add_history(self, item: dict) -> None:
        self.history = ([h for h in self.history if h.get("id") != item.get("id")] + [item])[-200:]
        self.emit("feed", item=item)
        try:
            HISTORY_FILE.write_text(json.dumps(self.history, ensure_ascii=False))
        except OSError:
            pass
        self._prune_recordings()

    def _prune_recordings(self) -> None:
        keep = {h["id"] for h in self.history}
        for wav in RECORDINGS_DIR.glob("*.wav"):
            if wav.stem not in keep:
                wav.unlink(missing_ok=True)

    def clear_history(self) -> None:
        self.history = []
        HISTORY_FILE.unlink(missing_ok=True)
        self._prune_recordings()
        self.agent.forget()

    @staticmethod
    def _load_history() -> list[dict]:
        try:
            return json.loads(HISTORY_FILE.read_text())[-200:]
        except (OSError, ValueError):
            return []
