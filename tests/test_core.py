"""Reference tests for the platform-independent core. Use them to validate a port."""
from pathlib import Path

import numpy as np

from earbud_bridge.core import protocol as P
from earbud_bridge.core.msbc import MSBCDecoder
from earbud_bridge.core.phrase import Endpointer, PhraseSettings
from earbud_bridge.core.ptt import PTTButtonState

DATA = Path(__file__).parent / "data"


def test_build_matches_vendor_bytes():
    # Captured from the vendor app / the iPhone implementation.
    assert P.build(0x0101).hex() == "08ee00000001010a0002"
    assert P.mic_on().hex() == "08ee00000018840c0001009f"
    assert P.mic_off().hex() == "08ee00000018840c0000009e"


def test_assembler_splits_and_joins():
    frames = bytes.fromhex("09ff00000110780a009b") + bytes.fromhex("09ff0000010b0211000092447b5f3e6075")
    asm = P.Assembler()
    out = asm.feed(b"\x00\x01garbage" + frames[:7]) + asm.feed(frames[7:])
    assert [f.cmd for f in out] == [0x1078, 0x0B02]
    assert all(f.checksum_ok for f in out)
    assert P.active_host(out[1]) == bytes.fromhex("92447b5f3e60")


def test_audio_frame_and_decoder_match_ffmpeg():
    raw = (DATA / "aerofit-ambient.msbc").read_bytes()
    pcm = MSBCDecoder().decode(raw)
    ref = np.frombuffer((DATA / "aerofit-ambient.ffmpeg.s16le").read_bytes(), dtype=np.int16)
    assert len(pcm) == len(ref) == len(raw) // 57 * 120
    assert np.abs(pcm.astype(int) - ref.astype(int)).max() <= 16  # ffmpeg's own integer rounding


def test_msbc_payload_rejects_wrong_length():
    body = (DATA / "aerofit-ambient.msbc").read_bytes()[:228]
    payload = b"\x01\x00\xad\x00" + len(body).to_bytes(2, "little") + body
    frame = P.Frame(P.AI_AUDIO, payload, b"", True)
    assert P.msbc_payload(frame) == body  # packet counter 0x00AD must not confuse the parser
    assert P.msbc_payload(P.Frame(P.AI_AUDIO, payload[:-1], b"", True)) is None


def test_ptt_needs_release_first_and_drops_stale():
    b = PTTButtonState()
    assert b.receive(bytes([1, 1, 1, 0])) == "unchanged"   # held on connect: ignored
    assert b.receive(bytes([1, 0, 2, 0])) == "unchanged"   # first release arms
    assert b.receive(bytes([1, 1, 3, 0])) == "pressed"
    assert b.receive(bytes([1, 0, 2, 0])) is None          # late packet
    assert b.receive(bytes([1, 1, 4, 0])) == "unchanged"   # heartbeat
    assert b.receive(bytes([1, 0, 5, 0])) == "released"
    assert b.receive(bytes([2, 0, 6, 0])) is None          # wrong version


def test_endpointer_pause_and_ptt():
    loud = (np.sin(np.arange(480) / 3) * 12000).astype(np.int16)
    quiet = np.zeros(480, dtype=np.int16)
    ep = Endpointer(PhraseSettings())
    results = [ep.feed(loud) for _ in range(15)] + [ep.feed(quiet) for _ in range(50)]
    assert "done:pause" in results
    ptt = Endpointer(PhraseSettings(), push_to_talk=True)
    assert not any(ptt.feed(c) for c in [loud] * 15 + [quiet] * 100)


def test_wifi_button_protocol():
    from earbud_bridge.triggers.wifi_button import WiFiButton

    class FakeTransport:
        def __init__(self):
            self.sent = []

        def sendto(self, data, addr):
            self.sent.append((data, addr))

    edges = []
    b = WiFiButton(edges.append, lambda info: None)
    b.transport = FakeTransport()
    board = ("192.168.1.50", 8766)
    pkt = lambda on, seq, flags=0: b"EBTN" + bytes([1, on, seq & 255, seq >> 8, flags])
    b.datagram_received(pkt(1, 0), board)       # held at boot: not armed, ignored
    b.datagram_received(pkt(0, 1), board)       # arms
    b.datagram_received(pkt(1, 2, 1), board)
    b.datagram_received(pkt(1, 2, 1), board)    # heartbeat
    b.datagram_received(pkt(0, 1), board)       # late packet
    b.datagram_received(b"junk", board)
    b.notify(stage="listening", level=0.5)
    b.datagram_received(pkt(0, 3, 1), board)
    assert edges == ["pressed", "released"]
    assert b.info()["mode"] == "toggle" and b.info()["state"] == "connected"
    reply, addr = b.transport.sent[-2]           # the reply sent right after notify()
    assert addr == board and reply[:4] == b"EBST" and reply[4:8] == bytes([1, 1, 127, 0])
    assert b.transport.sent[-1][0][8:10] == bytes([3, 0])  # acknowledges seq 3
    # A second board does not disturb the first one's sequence numbers
    other = ("192.168.1.51", 50000)
    b.datagram_received(pkt(0, 0), other)
    b.datagram_received(pkt(1, 1), other)
    b.datagram_received(pkt(1, 4), board)       # first board: heartbeat-free press still counts
    b.datagram_received(pkt(0, 2), other)
    assert edges == ["pressed", "released", "pressed", "pressed", "released"]
    assert b.info()["count"] == 2
