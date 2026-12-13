// EarbudButtonWiFi — a talk button for earbud-bridge over Wi-Fi. Any ESP32 board (ESP32, S2, S3, C3, C6…) and any
// push button: no screen, no Bluetooth, nothing to configure on the computer.
//
//   Hold mode (BUTTON_MODE_HOLD): hold the button and talk, release to send.
//   Tap mode  (BUTTON_MODE_TAP):  press once to start, press again to stop.
//
// Wiring: a normally-open button between BUTTON_PIN and GND (the internal pull-up is used).
// The board finds earbud-bridge by itself: it broadcasts on the local network until the app answers.
//
// Protocol v1, UDP port 8766 (docs: firmware/README.md):
//   board -> computer:  "EBTN" 1 on seq_lo seq_hi flags   — on every change and once a second (heartbeat)
//   computer -> board:  "EBST" 1 stage level earbuds seq_lo seq_hi
//                        stage 0 idle, 1 listening, 2 working, 3 speaking; level 0..255 while listening
#include <WiFi.h>
#include <WiFiUdp.h>

// ───── settings ─────
const char *WIFI_SSID = "your-network";       // 2.4 GHz network the computer is on
const char *WIFI_PASSWORD = "your-password";
const int BUTTON_PIN = 0;                     // BOOT button on most dev boards; or any GPIO wired to GND
#ifdef LED_BUILTIN
const int LED_PIN = LED_BUILTIN;              // or another GPIO; -1 for none
#else
const int LED_PIN = -1;                       // this board defines no LED: set a GPIO here if it has one
#endif
const bool LED_ACTIVE_LOW = false;
#define BUTTON_MODE_HOLD 0
#define BUTTON_MODE_TAP 1
const int BUTTON_MODE = BUTTON_MODE_HOLD;
// ────────────────────

const uint16_t BRIDGE_PORT = 8766;
const uint32_t DEBOUNCE_MS = 25, HEARTBEAT_MS = 1000, LINK_TIMEOUT_MS = 3000;

WiFiUDP udp;
IPAddress bridge;
uint32_t replyAt = 0, sentAt = 0, changedAt = 0;
uint16_t seq = 0, sentSeq = 0xFFFF, ackSeq = 0;
uint8_t micOn = 0, stage = 0, earbuds = 0;
bool rawDown = false, stableDown = false, seenActive = false;

bool linked() { return replyAt && millis() - replyAt < LINK_TIMEOUT_MS; }

void setMic(uint8_t on) {
  if (on == micOn) return;
  micOn = on;
  seq++;
  seenActive = false;
  Serial.println(on ? "mic ON" : "mic OFF");
}

void sendState() {
  const uint8_t pkt[9] = {'E', 'B', 'T', 'N', 1, micOn, (uint8_t)(seq & 0xFF), (uint8_t)(seq >> 8),
                          (uint8_t)(BUTTON_MODE == BUTTON_MODE_TAP ? 1 : 0)};
  udp.beginPacket(linked() ? bridge : IPAddress(255, 255, 255, 255), BRIDGE_PORT);
  udp.write(pkt, sizeof pkt);
  udp.endPacket();
  sentSeq = seq, sentAt = millis();
}

void readReplies() {
  while (udp.parsePacket()) {
    uint8_t b[16];
    const int len = udp.read(b, sizeof b);
    if (len < 10 || memcmp(b, "EBST", 4) || b[4] != 1) continue;
    if (!linked()) Serial.printf("earbud-bridge found at %s\n", udp.remoteIP().toString().c_str());
    bridge = udp.remoteIP();
    stage = b[5], earbuds = b[7], ackSeq = b[8] | b[9] << 8;
    replyAt = millis();
  }
}

void readButton() {
  const bool down = digitalRead(BUTTON_PIN) == LOW;
  if (down != rawDown) rawDown = down, changedAt = millis();
  if (rawDown == stableDown || millis() - changedAt < DEBOUNCE_MS) return;
  stableDown = rawDown;
  if (BUTTON_MODE == BUTTON_MODE_HOLD) setMic(stableDown);
  else if (stableDown) setMic(!micOn);
}

void syncTapMode() {
  // Tap mode: the app may end the phrase by itself (time limit, error). Once it has seen our "on" and gone
  // back to idle, turn the button off too, so the next press starts a new phrase.
  if (BUTTON_MODE != BUTTON_MODE_TAP || !micOn || ackSeq != seq) return;
  if (stage >= 1) seenActive = true;
  else if (seenActive) setMic(0);
}

void showLed() {
  if (LED_PIN < 0) return;
  bool on;
  if (WiFi.status() != WL_CONNECTED) on = (millis() / 100) % 2;         // fast blink: no Wi-Fi
  else if (!linked()) on = (millis() / 500) % 2;                         // slow blink: looking for the app
  else if (micOn || stage == 1) on = true;                               // on: listening
  else if (stage >= 2) on = (millis() / 250) % 2;                        // blink: thinking / speaking
  else on = (millis() % 2000) < 60;                                      // short flash: ready
  digitalWrite(LED_PIN, on != LED_ACTIVE_LOW);
}

void setup() {
  Serial.begin(115200);
  pinMode(BUTTON_PIN, INPUT_PULLUP);
  if (LED_PIN >= 0) pinMode(LED_PIN, OUTPUT);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);  // a press reaches the computer in a few milliseconds
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.printf("EarbudButtonWiFi: connecting to %s, %s mode\n", WIFI_SSID,
                BUTTON_MODE == BUTTON_MODE_TAP ? "tap" : "hold");
}

void loop() {
  readButton();
  showLed();
  if (WiFi.status() != WL_CONNECTED) {
    delay(5);
    return;
  }
  static bool udpStarted = false;
  if (!udpStarted) {
    udpStarted = udp.begin(BRIDGE_PORT);
    Serial.printf("Wi-Fi ok, ip %s\n", WiFi.localIP().toString().c_str());
  }
  if (seq != sentSeq || millis() - sentAt >= HEARTBEAT_MS) sendState();
  readReplies();
  syncTapMode();
  delay(5);
}
