#include <Arduino.h>
#include <BLEDevice.h>
#include <BLEServer.h>
#include <BLE2902.h>
#include <atomic>
#include "PTTAdvertising.h"

// XIAO ESP32S3: normally-open switch between D1 (GPIO2) and GND.
// BOOT (GPIO0) is a second input for testing before soldering.
constexpr uint8_t buttonPin = D1;
constexpr uint8_t bootPin = 0;
constexpr uint32_t debounceMs = 25;
constexpr uint32_t heartbeatMs = 1000;
constexpr char serviceUUID[] = "B40A0001-9E76-4C31-A1C5-9D524E414F4D";
constexpr char stateUUID[] = "B40A0002-9E76-4C31-A1C5-9D524E414F4D";
constexpr char beaconInfoUUID[] = "B40A0003-9E76-4C31-A1C5-9D524E414F4D";

BLECharacteristic *buttonState;
std::atomic<bool> connected{false};
std::atomic<bool> restartAdvertising{false};
std::atomic<bool> reportConnection{false};
bool rawDown = false;
bool stableDown = false;
bool armed = false;
uint32_t changedAt = 0;
uint32_t lastReportAt = 0;
uint16_t sequence = 0;

class ServerCallbacks : public BLEServerCallbacks {
  void onConnect(BLEServer *) override {
    connected = true;
    reportConnection = true;
  }
  void onDisconnect(BLEServer *) override {
    connected = false;
    restartAdvertising = true;
  }
};

void reportState() {
  // Version, pressed (0/1), monotonically increasing uint16 little-endian counter.
  const uint16_t counter = sequence++;
  uint8_t packet[] = {1, uint8_t(armed && stableDown), uint8_t(counter), uint8_t(counter >> 8)};
  buttonState->setValue(packet, sizeof(packet));
  if (connected) buttonState->notify();
  lastReportAt = millis();
}

void setup() {
  pinMode(buttonPin, INPUT_PULLUP);
  pinMode(bootPin, INPUT_PULLUP);
  pinMode(LED_BUILTIN, OUTPUT);
  digitalWrite(LED_BUILTIN, HIGH); // active-low LED
  Serial.begin(115200);
  // Do not wait for USB: this must also boot from a power bank/battery.
  rawDown = stableDown = digitalRead(buttonPin) == LOW || digitalRead(bootPin) == LOW;
  armed = !stableDown;
  changedAt = millis();

  const uint64_t chip = ESP.getEfuseMac();
  char name[24];
  snprintf(name, sizeof(name), "Earbud PTT %04X", unsigned((chip >> 32) & 0xffff));
  BLEDevice::init(name);
  PTTAdvertising::init(chip, name);
  BLEServer *server = BLEDevice::createServer();
  server->setCallbacks(new ServerCallbacks());
  BLEService *service = server->createService(serviceUUID);
  buttonState = service->createCharacteristic(stateUUID, BLECharacteristic::PROPERTY_READ | BLECharacteristic::PROPERTY_NOTIFY);
  buttonState->addDescriptor(new BLE2902());
  auto *beaconInfo = service->createCharacteristic(beaconInfoUUID, BLECharacteristic::PROPERTY_READ);
  beaconInfo->setValue(PTTAdvertising::identity, sizeof(PTTAdvertising::identity));
  reportState();
  service->start();

  Serial.printf("Earbud PTT v2 ready: %s; iBeacon %u/%u; D1/GPIO2 -> button -> GND; BOOT also works\n", name,
                unsigned((chip >> 16) & 0xffff), unsigned((chip >> 32) & 0xffff));
}

void loop() {
  const uint32_t now = millis();
  if (Serial.available() && Serial.read() == '?') {
    Serial.printf("PTT v2 name=%s advertising=%d connected=%d D1=%d BOOT=%d armed=%d beacon=%d\n",
                  BLEDevice::getDeviceName().c_str(), BLEDevice::getAdvertising()->isAdvertising(),
                  bool(connected), digitalRead(buttonPin), digitalRead(bootPin), armed, PTTAdvertising::configuredBeacon);
  }
  if (restartAdvertising.exchange(false)) {
    Serial.println("BLE disconnected; advertising again");
  }
  if (reportConnection.exchange(false)) {
    Serial.println("BLE connected");
    reportState();
  }
  const bool down = digitalRead(buttonPin) == LOW || digitalRead(bootPin) == LOW;
  if (down != rawDown) { rawDown = down; changedAt = now; }
  if (now - changedAt >= debounceMs && stableDown != rawDown) {
    stableDown = rawDown;
    if (!stableDown) armed = true;
    reportState();
    Serial.println(stableDown && armed ? "PRESS" : "RELEASE");
  }
  if (millis() - lastReportAt >= heartbeatMs) reportState();
  PTTAdvertising::tick(connected, now);
  // Slow blink = waiting for iPhone; steady = connected; fast blink = held.
  const bool lit = armed && stableDown ? (now / 100) % 2 == 0 : connected ? true : now % 2000 < 100;
  digitalWrite(LED_BUILTIN, lit ? LOW : HIGH);
  delay(5);
}
