"""Command line entry point: `earbud-bridge`."""
from __future__ import annotations

import argparse
import asyncio
import os
import platform
import sys
import webbrowser

from . import config


def parse(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="earbud-bridge", description=(
        "Earbud microphone, buttons and an ESP32 push-to-talk button for dictation, "
        "voice memos and your own voice assistant. Opens a web UI."))
    p.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to open the UI from your phone")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true", help="don't open the browser")
    p.add_argument("--no-bundle", action="store_true", help="macOS: run in this process (needs Bluetooth permission for the terminal)")
    p.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    return p.parse_args(argv)


async def serve(args: argparse.Namespace) -> None:
    import uvicorn

    from .bridge import Bridge
    from .server import create_app

    config.ensure_dirs()
    settings = config.Settings.load()
    settings.save()
    bridge = Bridge(settings)
    app = create_app(bridge)
    server = uvicorn.Server(uvicorn.Config(app, host=args.host, port=args.port, log_level="warning"))
    await bridge.start()
    url = f"http://{'localhost' if args.host in ('127.0.0.1', '0.0.0.0') else args.host}:{args.port}"
    bridge.log(f"earbud-bridge on {url} · data in {config.DATA_DIR}")
    if not args.no_browser and not os.environ.get("EARBUD_BRIDGE_IN_BUNDLE"):
        asyncio.get_running_loop().call_later(1.0, webbrowser.open, url)
    try:
        await server.serve()
    finally:
        await bridge.stop()


def main(argv: list[str] | None = None) -> None:
    args = parse(argv)
    in_bundle = bool(os.environ.get("EARBUD_BRIDGE_IN_BUNDLE"))
    if platform.system() == "Darwin" and not in_bundle and not args.no_bundle and not args.serve:
        from .macbundle import launch
        sys.exit(launch(args.host, args.port, not args.no_browser))
    if in_bundle:
        config.ensure_dirs()
        from .macbundle import PID_FILE
        PID_FILE.write_text(str(os.getpid()))
    try:
        asyncio.run(serve(args))
    except KeyboardInterrupt:
        pass
