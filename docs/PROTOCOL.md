# Soundcore AeroFit 2 AI protocol

Unofficial notes, written for interoperability from Bluetooth traffic between the author's own
earbuds and phone (HCI captures) and from testing on macOS and iOS. No vendor code or firmware is
included or needed. Not affiliated with Anker or Soundcore. Model A3874, firmware 01.35. Implemented in [`earbud_bridge/core/protocol.py`](../earbud_bridge/core/protocol.py).

## Transport

- Classic Bluetooth **RFCOMM** (SPP), service UUID `0cf12d31-fac3-4553-bd80-d6832e7b387a`,
  channel 5 on AeroFit 2 (ask SDP when you can). No BLE/GATT is involved.
- macOS: IOBluetooth. Linux: BlueZ RFCOMM socket. Windows: Winsock RFCOMM. Android:
  `createRfcommSocketToServiceRecord(UUID)`.
- iPhone: classic SPP is closed to apps, but the earbuds are an MFi accessory with the External
  Accessory protocol `com.anker.soundcore`, carrying exactly the same frames. (App Store
  distribution of such an app needs the accessory maker's approval.)
- The HFP/SCO voice link is never used. Music (A2DP) keeps playing.

## Frame

```
to earbuds:   08 EE 00 00 00 | cmd (2, big endian) | length (2, little endian, whole frame) | payload | sum
from earbuds: 09 FF 00 00 01 | cmd (2, big endian) | length (2, little endian, whole frame) | payload | sum
```

`sum` is the sum of all preceding bytes modulo 256.

## Commands

| cmd | dir | payload | meaning |
| --- | --- | --- | --- |
| `0101` | → | — | request state (100-byte reply) |
| `0501` | → | `01` | device info: model `A3874`, serial, firmware; one reply per earbud |
| `1078` | → | `01` / `00` | sent twice in the handshake: `01` first, `00` last |
| `1885` | → | `01` | "the app is ready to run the assistant"; repeat every 30 s |
| `0581`, `048A 00` | → | | handshake steps |
| `0B01` | ↔ | — / list | hosts: records `28 flag MAC(6) name(32)`; active host first |
| `0B02` | ↔ | — / `flag MAC(6)` | first byte: audio is playing; then the MAC of the host that owns audio |
| `0B03` | ← | `01` / `02` | host set changed |
| **`1803`** | ← | `01 01 08` / `00 01 08` | conversation **started** (“Hey Anka” or long press) / **ended** (tap) |
| **`1884`** | → | `01 00` / `00 00` | **open / close the microphone** |
| **`1804`** | ← | 234 bytes | **microphone audio** |

Handshake, in this order: `0101`, `1078 01`, `0501 01`, `1885 01`, `0581`, `048A 00`, `1078 00`,
`0B01`, `0B02`. Without the final `1078 00` the earbuds acknowledge everything but ignore
“Hey Anka”.

`1884 01 00` opens the microphone at any time, without a preceding `1803`: this is how buttons
other than the wake word start a phrase. The earbuds sometimes acknowledge and stay silent; sending
it again after ~1.5 s helps.

## Audio (`1804`)

```
09 FF 00 00 01 | 18 04 | F4 00 | 01 00 | counter (2, LE) | length E4 00 | 228 bytes | sum
```

The 228 bytes are four **mSBC** frames of 57 bytes (`AD 00 00 …`): 16 kHz, mono, 8 subbands,
15 blocks, bitpool 26, 120 samples (7.5 ms) each, so one packet is 30 ms and there are ~33 packets
per second. Take the length from the header rather than scanning for `AD`: the packet counter
itself can be `0xAD`.

ffmpeg decodes it too: `ffmpeg -f sbc -i audio.msbc -ar 16000 out.wav`.

## End of phrase

The earbuds stream until told to stop; they have no voice activity detection of their own. The
client decides by level (see `core/phrase.py`): ~300 ms of speech starts a phrase, a 1.4 s pause
ends it. A tap on the stem sends `1803 00 01 08`.

## Multipoint: an open microphone owns the audio

With two hosts connected (say a MacBook playing video and a phone), opening the microphone makes
the earbuds move audio to the host that opened it (~0.7 s later `0B02` names it). Closing the
microphone returns audio to the previous host (~0.3 s). The vendor app keeps the microphone open
for the whole exchange, including the spoken answer, and closes it ~4 s after the answer ends.
Close it earlier and the answer plays into a line owned by someone else.

The earbuds play a short tone when the microphone closes; there is no way to disable it. Closing
after the answer (not right after the question) keeps it out of the way.

The wake word model lives in the earbud firmware and cannot be changed.
