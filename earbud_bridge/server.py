"""HTTP + WebSocket API and the web UI. Any app can drive the bridge through /ws."""
from __future__ import annotations

import asyncio
import json
from importlib import resources

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles

from .bridge import Bridge
from .config import RECORDINGS_DIR, DICTATION_FILE


def create_app(bridge: Bridge) -> FastAPI:
    app = FastAPI(title="earbud-bridge", docs_url="/api/docs")
    web = resources.files("earbud_bridge") / "web"
    app.mount("/static", StaticFiles(directory=str(web)), name="static")

    @app.get("/", response_class=HTMLResponse)
    async def index():
        return (web / "index.html").read_text(encoding="utf-8")

    @app.get("/recordings/{name}")
    async def recording(name: str):
        path = (RECORDINGS_DIR / name).resolve()
        if path.parent != RECORDINGS_DIR.resolve() or not path.exists():
            return Response(status_code=404)
        return FileResponse(path, media_type="audio/wav")

    @app.get("/api/state")
    async def state():
        return bridge.snapshot()

    @app.get("/api/dictation.md")
    async def dictation():
        if not DICTATION_FILE.exists():
            return Response("", media_type="text/markdown")
        return FileResponse(DICTATION_FILE, media_type="text/markdown")

    @app.websocket("/ws")
    async def ws(socket: WebSocket):
        """Events out (see bridge.emit), commands in:

        {"cmd": "start", "source": "screen", "ptt": true, "mode": "assistant"}
        {"cmd": "stop", "source": "screen"}     end push-to-talk
        {"cmd": "ask", "text": "...", "mode": "assistant"}
        {"cmd": "settings", "values": {...}}
        {"cmd": "replay", "id": "..."} · {"cmd": "cancel"} · {"cmd": "clear"}
        """
        await socket.accept()
        queue: asyncio.Queue = asyncio.Queue()
        bridge.subscribers.add(queue)
        await socket.send_text(json.dumps(bridge.snapshot(), ensure_ascii=False))

        async def pump():
            while True:
                await socket.send_text(json.dumps(await queue.get(), ensure_ascii=False))

        sender = asyncio.create_task(pump())
        try:
            while True:
                msg = json.loads(await socket.receive_text())
                await handle(msg)
        except (WebSocketDisconnect, RuntimeError, ValueError):
            pass
        finally:
            sender.cancel()
            bridge.subscribers.discard(queue)

    async def handle(msg: dict) -> None:
        cmd = msg.get("cmd")
        if cmd == "start":
            bridge.start_turn(msg.get("source", "screen"), bool(msg.get("ptt", True)), msg.get("mode"))
        elif cmd == "stop":
            bridge.end_ptt(msg.get("source", "screen"))
        elif cmd == "unlatch":
            bridge.unlatch(msg.get("source", "screen"))
        elif cmd == "finish":
            bridge.finish_turn("stopped by button")
        elif cmd == "ask" and msg.get("text", "").strip():
            asyncio.create_task(bridge.ask_text(msg["text"].strip(), msg.get("mode")))
        elif cmd == "settings":
            bridge.update_settings(msg.get("values", {}))
        elif cmd == "replay":
            asyncio.create_task(bridge.replay(msg.get("id", "")))
        elif cmd == "cancel":
            bridge.stop_all()
        elif cmd == "clear":
            bridge.clear_history()
            bridge.emit("snapshot_reset", history=[])

    return app
