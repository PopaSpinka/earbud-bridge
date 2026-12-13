"""macOS launcher: run the server inside a generated .app bundle.

macOS terminates any process that touches Bluetooth (or the microphone) unless the
"responsible" app declares why in its Info.plist. A plain `python` started from a
terminal has no such Info.plist, so `earbud-bridge` writes a tiny bundle whose
executable is a shell script that execs this same Python, then starts it with `open`.
The bundle is ad-hoc signed and only rewritten when something changes, so the
system asks for Bluetooth permission once.
"""
from __future__ import annotations

import os
import plistlib
import signal
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

import httpx

from .config import DATA_DIR, LOG_FILE

BUNDLE = DATA_DIR / "Earbud Bridge.app"
PID_FILE = DATA_DIR / "server.pid"

INFO = {
    "CFBundleIdentifier": "dev.earbud-bridge.server",
    "CFBundleName": "Earbud Bridge",
    "CFBundleExecutable": "earbud-bridge",
    "CFBundlePackageType": "APPL",
    "CFBundleVersion": "1",
    "LSUIElement": True,  # no Dock icon
    "NSBluetoothAlwaysUsageDescription": "Earbud Bridge connects to your earbuds and the ESP32 push-to-talk button.",
    "NSMicrophoneUsageDescription": "Earbud Bridge can record from the computer microphone when no earbuds are connected.",
}


def _write_if_changed(path: Path, data: bytes) -> bool:
    if path.exists() and path.read_bytes() == data:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return True


def ensure_bundle() -> Path:
    script = (
        "#!/bin/sh\n"
        "export EARBUD_BRIDGE_IN_BUNDLE=1\n"
        'cd "$HOME"\n'
        f'exec "{sys.executable}" -m earbud_bridge --serve "$@" >> "{LOG_FILE}" 2>&1\n'
    ).encode()
    exe = BUNDLE / "Contents" / "MacOS" / "earbud-bridge"
    changed = _write_if_changed(BUNDLE / "Contents" / "Info.plist", plistlib.dumps(INFO))
    changed |= _write_if_changed(exe, script)
    os.chmod(exe, 0o755)
    if changed:
        subprocess.run(["codesign", "--force", "--sign", "-", str(BUNDLE)], capture_output=True)
    return BUNDLE


def _alive(url: str) -> bool:
    try:
        return httpx.get(f"{url}/api/state", timeout=0.5).status_code == 200
    except httpx.HTTPError:
        return False


def _stop_server() -> None:
    try:
        os.kill(int(PID_FILE.read_text()), signal.SIGTERM)
    except (OSError, ValueError):
        pass


def launch(host: str, port: int, open_browser: bool) -> int:
    url = f"http://{'localhost' if host in ('127.0.0.1', '0.0.0.0') else host}:{port}"
    if _alive(url):
        print(f"earbud-bridge is already running: {url}")
        if open_browser:
            webbrowser.open(url)
        return 0
    bundle = ensure_bundle()
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    LOG_FILE.write_text("")
    proc = subprocess.Popen(["open", "-W", "-n", "-a", str(bundle), "--args", "--host", host, "--port", str(port)])
    print(f"Starting earbud-bridge (macOS app wrapper: {bundle})")
    print("If macOS asks for Bluetooth access, allow it.\n")
    opened = False
    position = 0
    try:
        while proc.poll() is None:
            with LOG_FILE.open() as f:
                f.seek(position)
                chunk = f.read()
                position = f.tell()
            if chunk:
                print(chunk, end="", flush=True)
            if not opened and _alive(url):
                opened = True
                print(f"\n  ▶ Open {url}  (Ctrl+C to stop)\n", flush=True)
                if open_browser:
                    webbrowser.open(url)
            time.sleep(0.3)
    except KeyboardInterrupt:
        print("\nStopping…")
        _stop_server()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    return proc.returncode or 0
