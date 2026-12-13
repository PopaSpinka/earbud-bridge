# ESP32 talk button

A button on any ESP32 starts and stops a phrase in earbud-bridge. The board sends only the button
state; audio never passes through it. Two ways to connect:

| | Wi-Fi ([EarbudButtonWiFi](EarbudButtonWiFi/)) | Bluetooth LE ([EarbudPTT](EarbudPTT/)) |
| --- | --- | --- |
| Boards | any ESP32 with Wi-Fi (ESP32, S2, S3, C3, C6) | ESP32-S3 (written for Seeed XIAO ESP32S3) |
| Setup | network name and password in the sketch | none |
| Finds the computer | by itself (UDP broadcast) | by itself (BLE service UUID) |
| Range | the whole home network | one room |
| Modes | hold to talk, or tap on / tap off | hold to talk |
| Feedback on the board | yes: listening / thinking / speaking, mic level | no |

Wi-Fi is the simpler choice when the computer and the board share a network. BLE works without
any network at all.

## Wi-Fi button

1. Wire a normally-open button between a GPIO and GND (or use the BOOT button: GPIO0 on most
   boards).
2. In `EarbudButtonWiFi.ino` set `WIFI_SSID`, `WIFI_PASSWORD`, `BUTTON_PIN` and `BUTTON_MODE`
   (`BUTTON_MODE_HOLD` or `BUTTON_MODE_TAP`). ESP32 boards only see 2.4 GHz networks.
3. Flash it with the Arduino IDE (ESP32 core 3.x) or:

   ```bash
   arduino-cli compile --fqbn esp32:esp32:esp32s3 firmware/EarbudButtonWiFi
   arduino-cli upload --fqbn esp32:esp32:esp32s3 --port /dev/cu.usbmodem101 firmware/EarbudButtonWiFi
   ```

4. Start earbud-bridge on a computer in the same network. The ESP32 chip in the web UI lights up
   as `ESP32 · Wi-Fi`. The LED blinks fast while joining Wi-Fi, slowly while looking for the app,
   flashes briefly when ready and stays on while listening.

The first time, macOS may ask whether Python may accept incoming network connections: allow it.

### Protocol v1 (UDP, port 8766)

Board → computer, broadcast (`255.255.255.255`) until the computer answers, then to its address:

```
"EBTN"  ver=1  on  seq_lo  seq_hi  flags
```

- `on`: 1 means the microphone should be open (held in hold mode, latched in tap mode);
- `seq`: +1 on every change of `on`; the same packet repeats once a second as a heartbeat;
- `flags`: bit 0 set in tap mode (shown in the UI).

Computer → board, after every packet and on every change:

```
"EBST"  ver=1  stage  level  earbuds  seq_lo  seq_hi
```

- `stage`: 0 idle, 1 listening, 2 transcribing or thinking, 3 speaking the reply;
- `level`: microphone level 0–255 while listening, about 11 times a second (for an animation);
- `earbuds`: 1 if the earbuds are connected (otherwise the computer microphone is used);
- `seq`: the last button sequence number the computer accepted.

The computer ignores old and repeated sequence numbers, starts only after it has seen the button
released once (a button held during a reboot never starts a recording) and cancels the phrase when
packets stop for 3.5 s. Tap mode: when the computer goes back to idle on its own (time limit) after
it has seen `on`, the board turns its button off too.

The `[ver, on, seq_lo, seq_hi]` core is the same as the BLE button's, so both share one
implementation on the computer: `earbud_bridge/core/ptt.py`; the Wi-Fi side is
`earbud_bridge/triggers/wifi_button.py`.

## BLE button (XIAO ESP32S3)

A normally-open switch between **D1 (GPIO2)** and **GND**; before soldering, the on-board **BOOT**
button works too (press it after the board has started).

```bash
arduino-cli compile --fqbn esp32:esp32:XIAO_ESP32S3 firmware/EarbudPTT
arduino-cli upload --fqbn esp32:esp32:XIAO_ESP32S3 --port /dev/cu.usbmodem2101 firmware/EarbudPTT
```

The board advertises as `Earbud PTT XXXX`; earbud-bridge finds it by service UUID, connects and
remembers it. No system pairing. Serial monitor at 115200 prints `PRESS` / `RELEASE`; send `?` for
status. LED: slow blink waiting, steady connected, fast blink pressed.

| | |
| --- | --- |
| Service | `B40A0001-9E76-4C31-A1C5-9D524E414F4D` |
| State characteristic | `B40A0002-…`, READ + NOTIFY, 4 bytes `[ver=1, pressed, seq_lo, seq_hi]` |
| Beacon info characteristic | `B40A0003-…`, READ, 21 bytes (iBeacon UUID, major, minor) |

The state packet is sent on every change and once a second. The board also advertises an
iBeacon, which lets a phone app wake up in the background near the button.

## Write your own

Anything that can send a UDP packet can be a button: a Raspberry Pi GPIO, a Stream Deck plugin, a
foot pedal, a smart home automation. Send `on = 1` to start and `on = 0` to stop, with a growing
sequence number, and repeat the last packet every second while held. In Python:

```python
import socket, time
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
send = lambda on, seq: s.sendto(b"EBTN" + bytes([1, on, seq & 255, seq >> 8, 0]), ("255.255.255.255", 8766))
send(0, 0)              # arm
send(1, 1)              # start talking
time.sleep(3)
send(0, 2)              # stop: the phrase goes to dictation or the assistant
```
