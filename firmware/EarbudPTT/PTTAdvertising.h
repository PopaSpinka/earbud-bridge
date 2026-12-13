#pragma once
#include <BLEAdvertising.h>

// ESP32 core 3.3.8 for XIAO ESP32S3 uses NimBLE. Its raw-data/stop/start calls
// are synchronous. Do not substitute Bluedroid's async advertising implementation.
#if !defined(CONFIG_NIMBLE_ENABLED)
#error "PTT beacon scheduling requires the NimBLE configuration of ESP32 core 3.3.8"
#endif

namespace PTTAdvertising {
constexpr uint8_t beaconUUID[] = {0xb4,0x0a,0xbe,0xac,0x9e,0x76,0x4c,0x31,0xa1,0xc5,0x9d,0x52,0x4e,0x41,0x4f,0x4d};
uint8_t identity[21] = {1};
BLEAdvertisementData beaconData, serviceData, scanData;
bool configuredConnected = false, configuredBeacon = false;
uint32_t retryAt = 0;

void init(uint64_t chip, const char *name) {
  memcpy(identity + 1, beaconUUID, 16);
  const uint16_t major = (chip >> 16) & 0xffff, minor = (chip >> 32) & 0xffff;
  identity[17] = major >> 8; identity[18] = major;
  identity[19] = minor >> 8; identity[20] = minor;
  // Apple company ID LE, iBeacon type/length, UUID and major/minor BE, RSSI.
  uint8_t manufacturer[25] = {0x4c,0x00,0x02,0x15};
  memcpy(manufacturer + 4, identity + 1, 20);
  manufacturer[24] = uint8_t(-59); // nominal; presence only, not calibrated ranging
  beaconData.setFlags(0x06);
  beaconData.setManufacturerData(String(reinterpret_cast<char *>(manufacturer), sizeof(manufacturer)));
  serviceData.setFlags(0x06);
  serviceData.setCompleteServices(BLEUUID("B40A0001-9E76-4C31-A1C5-9D524E414F4D"));
  scanData.setName(name);
  auto *advertising = BLEDevice::getAdvertising();
  advertising->setMinInterval(0xa0); advertising->setMaxInterval(0xa0); // 100 ms
}

void tick(bool connected, uint32_t now) {
  if (retryAt != 0) {
    if (int32_t(now - retryAt) < 0) return;
    retryAt = 0;
  }
  auto *advertising = BLEDevice::getAdvertising();
  // Separate PRIMARY service frames keep filtered CoreBluetooth discovery intact.
  // Once connected, advertise only the beacon and reject additional connections.
  const bool wantBeacon = connected || now % 1800 >= 600;
  if (advertising->isAdvertising() && configuredConnected == connected && configuredBeacon == wantBeacon) return;
  if (!advertising->stop()) { retryAt = now + 1000; return; }
  advertising->setAdvertisementType(connected ? BLE_GAP_CONN_MODE_NON : BLE_GAP_CONN_MODE_UND);
  if (!advertising->setScanResponseData(scanData)
      || !advertising->setAdvertisementData(wantBeacon ? beaconData : serviceData)
      || !advertising->start()) {
    Serial.println("Advertising retry");
    retryAt = now + 1000;
    return;
  }
  configuredConnected = connected; configuredBeacon = wantBeacon;
}
}
