// =============================================================================
//  MachineMedic - hardware test 09: Bluetooth LE, Nordic UART Service echo
//
//  No wiring: the radio is inside the NINA-B306 module. Keep the module's
//  antenna end (the end opposite the USB connector) clear of metal and of
//  the battery when you build the case.
//
//  The sketch advertises as "MM-BLE-Test-XXXX" with the same Nordic UART
//  Service the firmware uses (docs/protocol.md):
//    service 6E400001-B5A3-F393-E0A9-E50E24DCCA9E
//    RX      6E400002-...  write / write-without-response (phone -> board)
//    TX      6E400003-...  notify                         (board -> phone)
//  Every write is echoed back on TX. A few words are commands:
//    ping  -> pong            info -> board details
//    tick  -> toggles a heartbeat line every second
//    flood -> sends 4000 bytes as fast as possible and reports the throughput
//  Anything typed in the Serial Monitor is sent to the phone as well.
//
//  Use nRF Connect for Mobile (Android/iOS) or any "BLE UART" terminal app:
//  scan, connect to MM-BLE-Test-XXXX, enable notifications on TX, write
//  text to RX. RGB LED: blue blinking = advertising, blue = connected,
//  green flash = data received.
//
//  PASS when: the name shows up in the scan, connecting turns the LED solid
//  blue, "ping" returns "pong", echoes come back unchanged, RSSI at 1 m is
//  better than about -70 dBm and "flood" reaches >= 2 kB/s.
//
//  Board : Arduino Nano 33 BLE Sense Rev1/Rev2, core arduino:mbed_nano
//  Libs  : ArduinoBLE
//  Usage : Serial Monitor 115200 baud (optional).
//  Docs  : docs/bring-up.md (step 11)
// =============================================================================
// SPDX-License-Identifier: MIT

#include <Arduino.h>
#include <ArduinoBLE.h>
#include <stdarg.h>
#include "nrf.h"

#define NUS_SERVICE "6E400001-B5A3-F393-E0A9-E50E24DCCA9E"
#define NUS_RX      "6E400002-B5A3-F393-E0A9-E50E24DCCA9E"
#define NUS_TX      "6E400003-B5A3-F393-E0A9-E50E24DCCA9E"

static const int CHUNK = 20;                // always fits the default ATT MTU (23 - 3)

BLEService g_nus(NUS_SERVICE);
BLECharacteristic g_rx(NUS_RX, BLEWrite | BLEWriteWithoutResponse, 244);
BLECharacteristic g_tx(NUS_TX, BLENotify, 244);

static char g_name[24];
static bool g_connected = false;
static bool g_subscribed = false;
static bool g_tick = false;
static uint32_t g_rxBytes = 0, g_txBytes = 0;
static uint32_t g_greenOff = 0;

static void say(const char* fmt, ...) {
  char buf[200];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(buf, sizeof(buf), fmt, ap);
  va_end(ap);
  Serial.print(buf);
}

static void rgb(bool r, bool g, bool b) {          // active LOW
  digitalWrite(LEDR, r ? LOW : HIGH);
  digitalWrite(LEDG, g ? LOW : HIGH);
  digitalWrite(LEDB, b ? LOW : HIGH);
}

// Sends bytes on TX in 20-byte notifications. Returns bytes accepted.
static int sendBytes(const uint8_t* data, int len) {
  if (!g_connected || !g_tx.subscribed()) return 0;
  int sent = 0;
  while (sent < len) {
    const int n = (len - sent) > CHUNK ? CHUNK : (len - sent);
    if (!g_tx.writeValue(data + sent, n)) break;
    sent += n;
    BLE.poll();
  }
  g_txBytes += (uint32_t)sent;
  return sent;
}

static void sendf(const char* fmt, ...) {
  char buf[160];
  va_list ap;
  va_start(ap, fmt);
  const int n = vsnprintf(buf, sizeof(buf), fmt, ap);
  va_end(ap);
  if (n > 0) sendBytes((const uint8_t*)buf, n < (int)sizeof(buf) ? n : (int)sizeof(buf) - 1);
}

static void onConnect(BLEDevice central) {
  g_connected = true;
  g_subscribed = false;
  say("[BLE] connected: %s\n", central.address().c_str());
}

static void onDisconnect(BLEDevice central) {
  g_connected = false;
  g_subscribed = false;
  g_tick = false;
  say("[BLE] disconnected: %s (rx %lu B, tx %lu B) - advertising again\n",
      central.address().c_str(), (unsigned long)g_rxBytes, (unsigned long)g_txBytes);
}

static void flood() {
  static char pkt[CHUNK + 1];                      // 20 characters + terminating NUL
  const int total = 4000;
  int sent = 0;
  const uint32_t t0 = millis();
  for (int i = 0; i < total / CHUNK; i++) {
    snprintf(pkt, sizeof(pkt), "%05d-flood-test...\n", i % 100000);
    const int s = sendBytes((const uint8_t*)pkt, CHUNK);
    if (s <= 0) break;
    sent += s;
  }
  const uint32_t ms = millis() - t0;
  const float bps = ms > 0 ? sent * 1000.0f / (float)ms : 0.0f;
  say("[BLE] flood: %d of %d bytes in %lu ms = %.0f B/s\n", sent, total, (unsigned long)ms, bps);
  sendf("flood: %d B in %lu ms = %.0f B/s\n", sent, (unsigned long)ms, bps);
}

static bool isCommand(const char* text, int len, const char* word) {
  const int w = (int)strlen(word);
  while (len > 0 && (text[len - 1] == '\n' || text[len - 1] == '\r' || text[len - 1] == ' ')) len--;
  if (len != w) return false;
  for (int i = 0; i < w; i++) {
    char c = text[i];
    if (c >= 'A' && c <= 'Z') c = (char)(c - 'A' + 'a');
    if (c != word[i]) return false;
  }
  return true;
}

static void handleRx() {
  const int len = g_rx.valueLength();
  if (len <= 0) return;
  char buf[245];
  memcpy(buf, g_rx.value(), (size_t)len);
  buf[len] = 0;
  g_rxBytes += (uint32_t)len;
  rgb(false, true, true);                          // green flash (blue stays on)
  g_greenOff = millis() + 80;

  say("[BLE] rx %3d B: \"", len);
  for (int i = 0; i < len; i++) {
    const char c = buf[i];
    if (c >= 32 && c < 127) {
      Serial.write(c);
    } else {
      say("\\x%02X", (uint8_t)c);
    }
  }
  say("\"\n");

  if (isCommand(buf, len, "ping")) {
    sendf("pong\n");
  } else if (isCommand(buf, len, "info")) {
    sendf("%s, nRF52840 id %08lX%08lX, up %lu s\n", g_name, (unsigned long)NRF_FICR->DEVICEID[1],
          (unsigned long)NRF_FICR->DEVICEID[0], (unsigned long)(millis() / 1000));
  } else if (isCommand(buf, len, "tick")) {
    g_tick = !g_tick;
    sendf("heartbeat %s\n", g_tick ? "on" : "off");
  } else if (isCommand(buf, len, "flood")) {
    flood();
  } else {
    sendBytes((const uint8_t*)buf, len);           // plain echo
  }
}

void setup() {
  Serial.begin(115200);
  const uint32_t t0 = millis();
  while (!Serial && millis() - t0 < 3000) {}
  pinMode(LEDR, OUTPUT);
  pinMode(LEDG, OUTPUT);
  pinMode(LEDB, OUTPUT);
  rgb(false, false, false);

  say("\n==================== MachineMedic BLE test ====================\n");
  if (!BLE.begin()) {
    say("[FAIL] BLE.begin() failed. Update ArduinoBLE and the mbed_nano core,\n"
        "       power-cycle the board and try again.\n");
    rgb(true, false, false);
    while (true) delay(1000);
  }
  snprintf(g_name, sizeof(g_name), "MM-BLE-Test-%04X", (unsigned)(NRF_FICR->DEVICEID[0] & 0xFFFF));
  BLE.setLocalName(g_name);
  BLE.setDeviceName(g_name);
  BLE.setAdvertisedService(g_nus);
  g_nus.addCharacteristic(g_rx);
  g_nus.addCharacteristic(g_tx);
  BLE.addService(g_nus);
  BLE.setEventHandler(BLEConnected, onConnect);
  BLE.setEventHandler(BLEDisconnected, onDisconnect);
  BLE.advertise();
  say("[PASS] BLE stack up. Advertising as \"%s\" (address %s)\n", g_name, BLE.address().c_str());
  say("Connect with nRF Connect, enable TX notifications, write 'ping'.\n");
}

void loop() {
  BLE.poll();
  const uint32_t now = millis();

  if (g_rx.written()) handleRx();

  // first subscription -> welcome line, so the phone sees TX working at once
  const bool sub = g_connected && g_tx.subscribed();
  if (sub && !g_subscribed) {
    say("[BLE] TX notifications enabled by the phone\n");
    sendf("MachineMedic BLE test %s. Commands: ping info tick flood\n", g_name);
  }
  g_subscribed = sub;

  // Serial Monitor -> phone
  if (Serial.available() > 0) {
    uint8_t buf[64];
    int n = 0;
    while (Serial.available() > 0 && n < (int)sizeof(buf)) buf[n++] = (uint8_t)Serial.read();
    if (sendBytes(buf, n) == 0) say("[BLE] (not sent: no phone connected/subscribed)\n");
  }

  static uint32_t lastStat = 0;
  if (now - lastStat >= 1000) {
    lastStat = now;
    if (g_connected) {
      BLEDevice c = BLE.central();
      const int rssi = c ? c.rssi() : 0;
      if (g_tick) sendf("tick %lu s, rssi %d dBm\n", (unsigned long)(now / 1000), rssi);
      static uint8_t n = 0;
      if (++n >= 5) {                              // RSSI to Serial every 5 s
        n = 0;
        say("[BLE] connected, RSSI %d dBm, rx %lu B, tx %lu B\n", rssi,
            (unsigned long)g_rxBytes, (unsigned long)g_txBytes);
      }
    }
  }

  // LED: blink blue while advertising, solid blue when connected
  if (g_greenOff != 0 && (int32_t)(now - g_greenOff) >= 0) g_greenOff = 0;
  if (g_greenOff == 0) {
    if (g_connected) {
      rgb(false, false, true);
    } else {
      rgb(false, false, (now / 500) % 2 == 0);
    }
  }
}
