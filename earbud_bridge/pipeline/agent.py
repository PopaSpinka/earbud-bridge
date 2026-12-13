"""The assistant: text in, text out. This is the part you replace with your own.

Backends:
  demo    built in, no AI: answers a few questions so the whole chain can be shown offline
  ollama  a local model through Ollama (https://ollama.com), free and offline
  openai  any OpenAI-compatible server: LM Studio, llama.cpp, vLLM, OpenAI, Groq…
  webhook your own service: POST {"text", "history"} → {"reply"}
"""
from __future__ import annotations

import asyncio
import datetime as dt
import random
import re

import httpx

from ..config import Settings

_CYR = re.compile(r"[а-яё]", re.I)
_THINK = re.compile(r"<think>.*?(</think>|$)", re.S)
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]")


def clean_reply(text: str, truncated: bool = False) -> str:
    """Make a model reply speakable: no reasoning blocks, markdown or emoji."""
    text = _THINK.sub("", text)
    text = re.sub(r"[*_#`>]+", "", text)
    text = _EMOJI.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    # Cut off by the length cap: end at the last full sentence instead of mid-word.
    if truncated and text and text[-1] not in ".!?…»\"" and re.search(r"[.!?…]", text[:-1]):
        text = text[: max(text.rfind(c) for c in ".!?…") + 1]
    return text


async def ollama_models(url: str) -> list[str]:
    try:
        async with httpx.AsyncClient(timeout=1.5) as c:
            r = await c.get(f"{url.rstrip('/')}/api/tags")
            r.raise_for_status()
            return [m["name"] for m in r.json().get("models", [])]
    except (httpx.HTTPError, ValueError, KeyError):
        return []


class Agent:
    def __init__(self, settings: Settings) -> None:
        self.s = settings
        self.history: list[dict] = []
        self._truncated = False
        self.backend = "demo"
        self.model = ""
        self.status = ""                 # e.g. "downloading qwen3:0.6b"
        self._pull: asyncio.Task | None = None
        self._warm = ""

    async def resolve(self) -> str:
        """Pick the backend for "auto" and remember what is actually used."""
        choice = self.s.agent
        if choice in ("auto", "ollama"):
            models = await ollama_models(self.s.ollama_url)
            if models or await self._ollama_running():
                self.backend = "ollama"
                wanted = self.s.ollama_model
                if wanted in models or f"{wanted}:latest" in models:
                    self.model = wanted
                    self._warm_up()
                else:
                    self._start_pull(wanted)
                    if models:  # answer with what is installed until the download ends
                        self.model = models[0]
                    else:
                        self.backend, self.model = "demo", ""
                return self.backend
            if choice == "ollama":
                self.backend, self.model = "ollama", "(Ollama is not running)"
                return self.backend
            self.backend, self.model = "demo", ""
            return self.backend
        self.backend = choice
        self.model = {"openai": self.s.openai_model, "webhook": self.s.webhook_agent_url}.get(choice, "")
        return self.backend

    async def _ollama_running(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=1.5) as c:
                return (await c.get(f"{self.s.ollama_url.rstrip('/')}/api/version")).is_success
        except httpx.HTTPError:
            return False

    def _start_pull(self, model: str) -> None:
        """Download the configured model once, in the background."""
        if not model or (self._pull and not self._pull.done()):
            return

        async def pull() -> None:
            self.status = f"downloading {model}"
            try:
                async with httpx.AsyncClient(timeout=None) as c:
                    r = await c.post(f"{self.s.ollama_url.rstrip('/')}/api/pull",
                                     json={"model": model, "stream": False})
                    r.raise_for_status()
                self.status = ""
                if self.on_change:
                    await self.on_change()
            except httpx.HTTPError as e:
                self.status = f"download of {model} failed: {e}"

        self._pull = asyncio.create_task(pull())

    def _warm_up(self) -> None:
        """Load the model into memory now, so the first answer is fast."""
        if self._warm == self.model:
            return
        self._warm = self.model

        async def warm() -> None:
            try:
                async with httpx.AsyncClient(timeout=120) as c:
                    await c.post(f"{self.s.ollama_url.rstrip('/')}/api/generate",
                                 json={"model": self.model, "prompt": "", "keep_alive": "30m"})
            except httpx.HTTPError:
                self._warm = ""

        asyncio.create_task(warm())

    on_change = None  # async callback the bridge sets: the model set changed

    def label(self) -> str:
        names = {"demo": "Demo assistant", "ollama": "Ollama", "openai": "OpenAI-compatible", "webhook": "Webhook"}
        label = names.get(self.backend, self.backend) + (f" · {self.model}" if self.model else "")
        return f"{label} ({self.status})" if self.status else label

    async def reply(self, text: str) -> str:
        await self.resolve()
        answer = await self._ask(text, self._context())
        previous = next((m["content"] for m in reversed(self.history) if m["role"] == "assistant"), None)
        if answer == previous and self._context():
            # Tiny models tend to echo their own last reply from the context: ask again without it.
            answer = await self._ask(text, [])
        self.history = (self.history + [{"role": "user", "content": text},
                                        {"role": "assistant", "content": answer}])[-24:]
        return answer

    def _context(self) -> list[dict]:
        """Earlier exchanges sent along with the question (settings: memory_turns)."""
        turns = max(0, int(self.s.memory_turns))
        return self.history[-2 * turns:] if turns else []

    async def _ask(self, text: str, context: list[dict]) -> str:
        if self.backend == "demo":
            answer = demo_reply(text)
        elif self.backend == "ollama":
            answer = await self._ollama(text, context)
        elif self.backend == "openai":
            answer = await self._openai(text, context)
        else:
            answer = await self._webhook(text, context)
        answer = clean_reply(answer, self._truncated)
        self._truncated = False
        return answer

    def _messages(self, text: str, context: list[dict]) -> list[dict]:
        now = dt.datetime.now().astimezone()
        system = f"{self.s.system_prompt}\nCurrent local date and time: {now:%A, %Y-%m-%d %H:%M %Z}."
        return [{"role": "system", "content": system}, *context, {"role": "user", "content": text}]

    async def _ollama(self, text: str, context: list[dict]) -> str:
        async with httpx.AsyncClient(timeout=120) as c:
            r = await c.post(f"{self.s.ollama_url.rstrip('/')}/api/chat", json={
                "model": self.model, "messages": self._messages(text, context), "stream": False,
                "think": False,          # no reasoning pass: answer right away
                "keep_alive": "30m",     # stay in memory between questions
                "options": {"num_predict": self.s.reply_max_tokens, "temperature": 0.3},
            })
            r.raise_for_status()
            data = r.json()
            self._truncated = data.get("done_reason") == "length"
            return data["message"]["content"]

    async def _openai(self, text: str, context: list[dict]) -> str:
        headers = {"Authorization": f"Bearer {self.s.openai_key}"} if self.s.openai_key else {}
        async with httpx.AsyncClient(timeout=120) as c:
            r = await c.post(f"{self.s.openai_url.rstrip('/')}/chat/completions", headers=headers,
                             json={"model": self.s.openai_model, "messages": self._messages(text, context),
                                   "max_tokens": self.s.reply_max_tokens})
            r.raise_for_status()
            choice = r.json()["choices"][0]
            self._truncated = choice.get("finish_reason") == "length"
            return choice["message"]["content"]

    async def _webhook(self, text: str, context: list[dict]) -> str:
        async with httpx.AsyncClient(timeout=120) as c:
            r = await c.post(self.s.webhook_agent_url, json={"text": text, "history": self.history[-12:]})
            r.raise_for_status()
            data = r.json()
            return data.get("reply") or data.get("text") or ""

    def forget(self) -> None:
        self.history.clear()


def demo_reply(text: str) -> str:
    """A tiny rule-based assistant so the demo works with zero setup."""
    ru = bool(_CYR.search(text))
    t = text.lower()
    now = dt.datetime.now()
    months_ru = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
                 "сентября", "октября", "ноября", "декабря"]
    if re.search(r"врем|час|time|clock", t):
        return f"Сейчас {now:%H:%M}." if ru else f"It's {now:%H:%M}."
    if re.search(r"дат|числ|день|date|day", t):
        return (f"Сегодня {now.day} {months_ru[now.month - 1]}." if ru
                else f"Today is {now:%B} {now.day}.")
    if re.search(r"привет|здравствуй|hello|hi\b|hey", t):
        return "Привет! Я демо-ассистент. Спроси, который час." if ru else "Hi! I'm the demo assistant. Ask me the time."
    if re.search(r"кто ты|что ты|who are you|what are you", t):
        return ("Я встроенный демо-ассистент. Подключи Ollama или свой сервер, и отвечать будет настоящая модель."
                if ru else "I'm the built-in demo assistant. Connect Ollama or your own server for real answers.")
    if re.search(r"шутк|анекдот|joke", t):
        jokes_ru = ["Наушники сказали микрофону: открой, свои!", "Я бы рассказал шутку про UDP, но не уверен, что она дойдёт."]
        jokes_en = ["I'd tell you a UDP joke, but you might not get it.", "My earbuds and I have a great connection."]
        return random.choice(jokes_ru if ru else jokes_en)
    return (f"Ты сказал: «{text}». Это демо-режим: подключи Ollama или свой сервер, чтобы получить настоящий ответ."
            if ru else f"You said: “{text}”. This is demo mode: connect Ollama or your own server for real answers.")
