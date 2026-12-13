"""Where dictated text goes: clipboard, a Markdown file, a webhook. Add your own here."""
from __future__ import annotations

import datetime as dt
import platform
import shutil
import subprocess

import httpx

from ..config import DICTATION_FILE


def copy_to_clipboard(text: str) -> bool:
    system = platform.system()
    if system == "Darwin":
        cmd = ["pbcopy"]
    elif system == "Windows":
        cmd = ["clip"]
    elif shutil.which("wl-copy"):
        cmd = ["wl-copy"]
    elif shutil.which("xclip"):
        cmd = ["xclip", "-selection", "clipboard"]
    else:
        return False
    try:
        data = text.encode("utf-16le" if system == "Windows" else "utf-8")
        subprocess.run(cmd, input=data, check=True, timeout=5)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def append_to_file(text: str, source: str) -> bool:
    try:
        DICTATION_FILE.parent.mkdir(parents=True, exist_ok=True)
        with DICTATION_FILE.open("a", encoding="utf-8") as f:
            f.write(f"- {dt.datetime.now():%Y-%m-%d %H:%M} · {source}: {text}\n")
        return True
    except OSError:
        return False


async def post_webhook(url: str, text: str, source: str) -> bool:
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.post(url, json={"text": text, "source": source,
                                        "ts": dt.datetime.now().isoformat(timespec="seconds")})
            return r.is_success
    except httpx.HTTPError:
        return False
