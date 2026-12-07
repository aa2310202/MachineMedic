// =============================================================================
//  MachineMedic - Links.cpp
//  USB CDC and BLE (Nordic UART Service) transports behind mm::Link.
//
//  USB (mbed core facts, arduino:mbed_nano 4.5.0):
//   * Serial.write() blocks once per 64-byte packet until the host has read
//     it, and Serial.availableForWrite() is always 0 - neither can be used
//     for non-blocking output.  USBCDC::send_nb() copies at most one packet
//     into the CDC buffer and returns at once (0 bytes while the previous
//     packet is still in flight), so output goes through a ring buffer and
//     send_nb(), with a time/byte budget per poll.
//   * The CDC "terminal connected" flag follows DTR; send_nb() discards data
//     without it.  A DTR edge starts/ends a host session.
//   * "if (Serial)" costs a 1 ms delay() - never used here.
//
//  BLE (ArduinoBLE 2.1.1 facts, see the research notes in docs/protocol.md):
//   * writeValue() on a subscribed notify characteristic busy-waits while the
//     controller's 4 ACL buffers are full, so notifications are paced: while a
//     capture/stream runs at most one per BLE_CAPTURE_GAP_MS (adaptive), else
//     up to BLE_NOTIFY_PER_POLL, stopping early when a write was slow.
//   * Notification payload = ATT MTU - 3 (<= 244 with the Cordio controller).
//     ArduinoBLE has no MTU accessor; the peer's MTU is read from the ATT
//     layer (utility/ATT.h, therefore ArduinoBLE is pinned to 2.1.1).
//   * Event handlers run inside BLE.poll(): they only set flags or copy the
//     received bytes into a ring; all replies happen in service().
//   * Known library issue (ArduinoBLE #45): a link loss while all controller
//     buffers are full can leave writeValue() spinning forever - the App's
//     hardware watchdog recovers from that.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "Links.h"
#include "CommsInternal.h"
#include "Protocol.h"
#include "../config/Version.h"
#include "../app/App.h"
#include <ArduinoBLE.h>
#include <utility/ATT.h>
#include <utility/HCI.h>
#include "USB/PluggableUSBSerial.h"
#include <stdio.h>
#include <string.h>

namespace mm {

namespace {

uint8_t s_usbTx[cc::USB_TX_BYTES];
uint8_t s_bleTx[cc::BLE_TX_BYTES];
uint8_t s_bleRx[cc::BLE_RX_BYTES];

// GATT table (ArduinoBLE keeps pointers to these objects: they must be static)
BLEService s_nus(MM_NUS_SERVICE_UUID);
BLECharacteristic s_rx(MM_NUS_RX_UUID, BLEWrite | BLEWriteWithoutResponse, cc::BLE_MAX_CHUNK);
BLECharacteristic s_tx(MM_NUS_TX_UUID, BLENotify, cc::BLE_MAX_CHUNK);
BLEService s_bas("180F");
BLEUnsignedCharCharacteristic s_battLevel("2A19", BLERead | BLENotify);
BLEService s_dis("180A");
BLECharacteristic s_manufacturer("2A29", BLERead, MM_PRODUCT_NAME);
BLECharacteristic s_model("2A24", BLERead, MM_PRODUCT_NAME " v1");
BLECharacteristic s_firmware("2A26", BLERead, MM_FW_VERSION);
BLECharacteristic s_hardware("2A27", BLERead, 28);   // written once the board revision is known
// (no Serial Number String 0x2A25: it is on the Web Bluetooth blocklist; the
//  unit id travels in the HELLO frame instead)

inline uint32_t msSince(uint32_t t) { return (uint32_t)(millis() - t); }

const uint16_t HCI_LE_SET_DATA_LENGTH = (0x08 << 10) | 0x22;
const uint16_t HCI_LE_WRITE_SUGGESTED_DEFAULT_DATA_LENGTH = (0x08 << 10) | 0x24;

void putLe16(uint8_t* p, uint16_t v) {
  p[0] = (uint8_t)(v & 0xFFu);
  p[1] = (uint8_t)(v >> 8);
}

} // namespace

UsbLink& usbLink() {
  static UsbLink s_usb;
  return s_usb;
}

BleLink& bleLink() {
  static BleLink s_ble;
  return s_ble;
}

namespace {
void onBleConnected(BLEDevice) { bleLink().onConnectEvent(); }
void onBleDisconnected(BLEDevice) { bleLink().onDisconnectEvent(); }
void onRxWritten(BLEDevice, BLECharacteristic c) { bleLink().onRxBytes(c.value(), c.valueLength()); }
} // namespace

// ================================================================= USB ======
UsbLink::UsbLink() : tx_(s_usbTx, sizeof s_usbTx) {}

void UsbLink::begin() {
  // main() of the mbed core has already started the CDC device.
  host_ = false;
  stalled_ = false;
  tx_.clear();
  lastProgressMs_ = millis();
}

size_t UsbLink::write(const uint8_t* d, size_t n) {
  if (!host_ || !d) return 0;
  return tx_.write(d, n);
}

void UsbLink::drain(uint32_t maxBytes, uint32_t maxUs) {
  const uint32_t t0 = micros();
  const uint32_t spinUs = stalled_ ? 0u : maxUs;   // a stalled host gets one try per poll
  uint32_t sent = 0;
  while (!tx_.empty() && sent < maxBytes) {
    const uint8_t* p;
    size_t n = tx_.peek(&p);
    if (n > cc::USB_PACKET) n = cc::USB_PACKET;
    uint32_t actual = 0;
    _SerialUSB.send_nb(const_cast<uint8_t*>(p), (uint32_t)n, &actual, true);
    if (actual) {
      tx_.consume(actual);
      sent += actual;
      lastProgressMs_ = millis();
      stalled_ = false;
      continue;
    }
    if ((uint32_t)(micros() - t0) >= spinUs) break;   // previous packet still in flight
  }
  if (tx_.empty()) {
    lastProgressMs_ = millis();
  } else if (msSince(lastProgressMs_) > cc::USB_STALL_MS) {
    // The host holds DTR but does not read (a terminal left open in the
    // background, a crashed tool): drop the queue so it cannot block command
    // replies forever.  A reading host resynchronises on the frame CRC.
    stalled_ = true;
    tx_.clear();
    lastProgressMs_ = millis();
  }
}

void UsbLink::flushFor(uint32_t us) {
  if (host_ && !tx_.empty()) drain(0xFFFFFFFFu, us);
}

void UsbLink::service() {
  const bool host = _SerialUSB.connected();        // DTR set by the host (no 1 ms delay)
  if (host != host_) {
    host_ = host;
    tx_.clear();
    stalled_ = false;
    lastProgressMs_ = millis();
    commsSessionReset(*this);                      // new terminal / dashboard: text mode
  }
  // RX also without DTR (some tools never set it); replies are dropped then.
  for (int budget = 256; budget > 0 && !lineReady; --budget) {
    if (_SerialUSB.available() <= 0) break;
    const int c = _SerialUSB.read();
    if (c < 0) break;
    feed((uint8_t)c);
  }
  if (host_ && !tx_.empty()) {
    const bool rt = realtime();
    drain(rt ? cc::USB_BUDGET_BYTES_CAPTURE : cc::USB_BUDGET_BYTES_IDLE,
          rt ? cc::USB_BUDGET_US_CAPTURE : cc::USB_BUDGET_US_IDLE);
  }
}

// ================================================================= BLE ======
BleLink::BleLink() : tx_(s_bleTx, sizeof s_bleTx), rx_(s_bleRx, sizeof s_bleRx) {}

bool BleLink::begin(const char* advName) {
  ready_ = false;
  // GAP Device Name holds at most 20 bytes, the scan-response name 29: keep
  // one copy that fits both (setLocalName() stores only the pointer).
  size_t n = 0;
  if (advName) while (advName[n] && n < 20 && n + 1 < sizeof advName_) { advName_[n] = advName[n]; ++n; }
  advName_[n] = '\0';
  if (!n) strcpy(advName_, MM_PRODUCT_NAME);

  // Public address = FICR DEVICEADDR (what the Cordio driver programs), shown
  // MSB first like BLE.address() - without its heap String.
  const uint32_t a0 = NRF_FICR->DEVICEADDR[0], a1 = NRF_FICR->DEVICEADDR[1];
  snprintf(addr_, sizeof addr_, "%02x:%02x:%02x:%02x:%02x:%02x",
           (unsigned)((a1 >> 8) & 0xFFu), (unsigned)(a1 & 0xFFu), (unsigned)((a0 >> 24) & 0xFFu),
           (unsigned)((a0 >> 16) & 0xFFu), (unsigned)((a0 >> 8) & 0xFFu), (unsigned)(a0 & 0xFFu));

  if (!BLE.begin()) return false;                  // USB keeps working without BLE
  BLE.setDeviceName(advName_);
  BLE.setLocalName(advName_);
  BLE.setConnectionInterval(cc::BLE_CONN_MIN_INTERVAL, cc::BLE_CONN_MAX_INTERVAL);

  s_nus.addCharacteristic(s_rx);
  s_nus.addCharacteristic(s_tx);
  s_bas.addCharacteristic(s_battLevel);
  s_dis.addCharacteristic(s_manufacturer);
  s_dis.addCharacteristic(s_model);
  s_dis.addCharacteristic(s_firmware);
  s_dis.addCharacteristic(s_hardware);
  BLE.addService(s_nus);
  BLE.addService(s_bas);
  BLE.addService(s_dis);
  BLE.setAdvertisedService(s_nus);

  s_rx.setEventHandler(BLEWritten, onRxWritten);
  BLE.setEventHandler(BLEConnected, onBleConnected);
  BLE.setEventHandler(BLEDisconnected, onBleDisconnected);

  lastBatt_ = g_state.batt.percent;
  s_battLevel.writeValue((uint8_t)lastBatt_);
  updateHardwareRevision();

  // Ask the controller to use long link-layer packets on new connections
  // (Cordio defaults to 27 bytes: a 244-byte notification would need 10 LL
  // fragments).  The central may refuse; nothing depends on it.
  uint8_t p[4];
  putLe16(p, cc::BLE_DLE_OCTETS);
  putLe16(p + 2, cc::BLE_DLE_TIME_US);
  HCI.sendCommand(HCI_LE_WRITE_SUGGESTED_DEFAULT_DATA_LENGTH, sizeof p, p);

  if (!BLE.advertise()) return false;
  ready_ = true;
  lastBattMs_ = millis();
  return true;
}

size_t BleLink::txFree() const {
  return (ready_ && connected_ && s_tx.subscribed()) ? tx_.space() : 0;
}

size_t BleLink::write(const uint8_t* d, size_t n) {
  if (!d || !txFree()) return 0;
  return tx_.write(d, n);
}

uint16_t BleLink::chunk() const {
  uint16_t c = attMtu_ > 3 ? (uint16_t)(attMtu_ - 3u) : cc::BLE_MIN_CHUNK;
  if (c < cc::BLE_MIN_CHUNK) c = cc::BLE_MIN_CHUNK;
  if (c > cc::BLE_MAX_CHUNK) c = cc::BLE_MAX_CHUNK;
  return c;
}

bool BleLink::subscribed() const { return s_tx.subscribed(); }

void BleLink::onRxBytes(const uint8_t* d, int n) {
  if (!d || n <= 0) return;
  if (rx_.write(d, (size_t)n) < (size_t)n) rxOverflow_ = true;
}

void BleLink::findConnectionHandle() {
  // Single-connection peripheral: the only ATT peer with a valid handle is
  // our central (Cordio hands out small handle numbers).
  uint8_t addr[6];
  for (uint16_t h = 0; h < 16; ++h) {
    if (ATT.getPeerAddr(h, addr)) { handle_ = h; return; }
  }
}

void BleLink::requestDataLength() {
  dlePending_ = false;
  if (handle_ == 0xFFFF) return;
  uint8_t p[6];
  putLe16(p, handle_);
  putLe16(p + 2, cc::BLE_DLE_OCTETS);
  putLe16(p + 4, cc::BLE_DLE_TIME_US);
  HCI.sendCommand(HCI_LE_SET_DATA_LENGTH, sizeof p, p);   // status ignored: harmless if refused
}

void BleLink::handleSessionChange() {
  bool start = false, end = false;
  if (discEvent_) { discEvent_ = false; if (connected_) end = true; connected_ = false; }
  if (connEvent_) { connEvent_ = false; connected_ = true; start = true; }
  const bool c = ATT.connected();                  // in case an event was missed
  if (c != connected_) {
    if (c) start = true; else end = true;
    connected_ = c;
  }
  if (end || start) {
    tx_.clear();
    rx_.clear();
    rxOverflow_ = false;
    handle_ = 0xFFFF;
    attMtu_ = 23;
    gapMs_ = cc::BLE_CAPTURE_GAP_MS;
    lastNotifyMs_ = 0;
    dlePending_ = connected_;
    connMs_ = millis();
    commsSessionReset(*this);                      // text mode, default subs, no jobs
  }
}

void BleLink::updateBattery() {
  if (msSince(lastBattMs_) < cc::BLE_BATT_PERIOD_MS) return;
  const int16_t pct = g_state.batt.percent;
  if (pct == lastBatt_) { lastBattMs_ = millis(); return; }
  if (connected_ && realtime()) return;            // a notification may block: later
  lastBattMs_ = millis();
  lastBatt_ = pct;
  s_battLevel.writeValue((uint8_t)pct);
}

void BleLink::updateHardwareRevision() {
  if (hwRevWritten_ == g_state.boardRev) return;
  hwRevWritten_ = g_state.boardRev;
  char b[28];
  const uint8_t rev = g_state.boardRev;
  if (rev) snprintf(b, sizeof b, "Nano 33 BLE Sense Rev%u", (unsigned)rev);
  else snprintf(b, sizeof b, "Nano 33 BLE Sense");
  s_hardware.writeValue(b);
}

void BleLink::drainTx() {
  if (!connected_) { tx_.clear(); return; }
  if (tx_.empty() || !s_tx.subscribed()) return;
  const bool rt = realtime();
  uint8_t maxN = cc::BLE_NOTIFY_PER_POLL;
  if (rt) {
    if (msSince(lastNotifyMs_) < gapMs_) return;
    maxN = 1;
  }
  uint8_t buf[cc::BLE_MAX_CHUNK];
  for (uint8_t k = 0; k < maxN && !tx_.empty(); ++k) {
    const size_t n = tx_.copyOut(buf, chunk());
    const uint32_t t0 = micros();
    const int w = s_tx.writeValue(buf, (int)n);
    const uint32_t dt = (uint32_t)(micros() - t0);
    lastNotifyMs_ = millis();
    if (w <= 0) break;                             // central gone / unsubscribed
    tx_.consume((size_t)w);
    if ((size_t)w < n && w >= (int)cc::BLE_MIN_CHUNK) attMtu_ = (uint16_t)(w + 3);   // smaller MTU than read
    const bool slow = dt > cc::BLE_SLOW_WRITE_US;  // writeValue waited for a free controller buffer
    if (rt) {
      if (slow) gapMs_ = (uint16_t)((gapMs_ * 2u > cc::BLE_CAPTURE_GAP_MAX_MS) ? cc::BLE_CAPTURE_GAP_MAX_MS : gapMs_ * 2u);
      else if (gapMs_ > cc::BLE_CAPTURE_GAP_MS) gapMs_ = (uint16_t)(gapMs_ - 5u < cc::BLE_CAPTURE_GAP_MS ? cc::BLE_CAPTURE_GAP_MS : gapMs_ - 5u);
    }
    if (slow) break;                               // controller full: let the loop run
  }
}

void BleLink::service() {
  if (!ready_) return;
  BLE.poll();                                      // runs the event handlers above
  handleSessionChange();
  if (connected_) {
    if (handle_ == 0xFFFF) findConnectionHandle();
    if (handle_ != 0xFFFF) {
      // the central's Exchange MTU request arrives shortly after connecting
      const uint16_t m = ATT.mtu(handle_);
      if (m >= 23 && m != attMtu_) attMtu_ = m;
    }
    if (dlePending_ && msSince(connMs_) >= cc::BLE_DLE_DELAY_MS && !realtime()) requestDataLength();
  }
  updateBattery();
  updateHardwareRevision();
  drainTx();
  if (rxOverflow_) {                               // bytes were lost: drop the damaged input
    rxOverflow_ = false;
    rx_.clear();
    lineLen = 0;
  }
  while (!lineReady && !rx_.empty()) feed((uint8_t)rx_.pop());
}

} // namespace mm
