// =============================================================================
//  MachineMedic - Protocol.h
//  Wire protocol shared by USB (CDC serial) and BLE (Nordic UART Service).
//  Authoritative description: docs/protocol.md  (keep both in sync!)
//
//  Host -> device : ASCII command lines terminated by '\n' (optional "#<id> " prefix)
//  Device -> host : TEXT mode (default, human readable) or BINARY mode
//                   (after "mode bin"): every output is a frame
//
//    +------+------+------+-----+---------+-------------+---------+
//    | 0xA5 | 0x5A | type | seq | len u16 | payload ... | crc u16 |
//    +------+------+------+-----+---------+-------------+---------+
//    crc = CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF) over type..payload
//    All multi-byte fields little-endian, floats IEEE-754 binary32.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include <stddef.h>

namespace mm {
namespace proto {

static const uint8_t SOF1 = 0xA5;
static const uint8_t SOF2 = 0x5A;
static const uint16_t MAX_PAYLOAD = 4096;
static const uint8_t HEADER_LEN = 6;     // SOF1 SOF2 type seq lenLo lenHi
static const uint8_t TRAILER_LEN = 2;    // crc

// BLE Nordic UART Service
#define MM_NUS_SERVICE_UUID "6E400001-B5A3-F393-E0A9-E50E24DCCA9E"
#define MM_NUS_RX_UUID      "6E400002-B5A3-F393-E0A9-E50E24DCCA9E"   // host writes commands
#define MM_NUS_TX_UUID      "6E400003-B5A3-F393-E0A9-E50E24DCCA9E"   // device notifies frames/text

enum FrameType : uint8_t {
  F_HELLO    = 0x01,   // JSON device info (reply to "info", sent on "mode bin")
  F_TEXT     = 0x02,   // UTF-8 text (console output while in binary mode)
  F_JSON     = 0x03,   // JSON command response {"re":cmd,"ok":bool,...}
  F_LIVE     = 0x10,   // LivePacket
  F_SPECTRUM = 0x11,   // SpectrumHeader + int16 centi-dB[count]
  F_WAVEFORM = 0x12,   // WaveformHeader + int16[count]
  F_DIAG     = 0x13,   // JSON diagnosis
  F_FEATURES = 0x14,   // JSON features of one sensor
  F_TREND    = 0x15,   // TrendHeader + LogRecord[count]
  F_RAW      = 0x16,   // RawHeader + int16[frames*channels]
  F_EVENT    = 0x17,   // JSON event
};

// LivePacket.flags
enum LiveFlags : uint8_t {
  LIVE_CAPTURING = 0x01, LIVE_HOLD = 0x02, LIVE_ALARM_LATCHED = 0x04, LIVE_BASELINE = 0x08,
  LIVE_USB_POWER = 0x10, LIVE_XMIC_PLUGGED = 0x20, LIVE_TIME_SYNCED = 0x40, LIVE_STREAMING = 0x80
};

#pragma pack(push, 1)
struct LivePacket {          // 100 bytes, version 1
  uint8_t  version;          // = 1
  uint8_t  mode;             // AppMode
  uint8_t  flags;            // LiveFlags
  uint8_t  alarmLevel;       // Severity
  uint32_t uptimeS;
  uint32_t captureCount;
  float    velRms;           // mm/s overall (ISO)
  float    accRms;           // g, primary axis
  float    accPeak;          // g
  float    crest;
  float    kurtosis;
  float    rpm;              // NAN unknown
  float    speedConf;        // 0..1
  float    amp1x;            // mm/s
  float    amp2x;            // mm/s
  float    hfRms;            // g
  float    xmicDbA;          // NAN n/a
  float    pdmDbA;           // NAN n/a
  float    tempC;            // NAN n/a
  float    humidity;         // NAN n/a
  float    pressureHpa;      // NAN n/a
  float    battV;
  uint8_t  battPct;
  uint8_t  isoZone;          // 0..3, 255 n/a
  uint8_t  topFault;         // FaultId
  uint8_t  topConf;          // 0..100
  uint8_t  health;           // 0..100
  uint8_t  sensorsPresent;   // sensorBit mask
  uint8_t  sensorsEnabled;
  uint8_t  activeProfile;    // 0..3
  float    anomaly;          // NAN if no baseline
  float    progress;         // 0..1 current task
  float    tiltPitch;        // deg
  float    tiltRoll;         // deg
};

struct SpectrumHeader {      // 24 bytes, followed by int16 cdb[count]
  uint8_t  slot;             // SpecSlot
  uint8_t  source;           // SensorId
  uint8_t  axis;             // 0..2, 255 none
  uint8_t  kind;             // SpecKind as stored (0 acc g, 2 envelope, 3 audio Pa)
  uint32_t captureId;
  float    df;               // Hz per bin
  float    speedHz;          // NAN unknown
  uint16_t totalBins;
  uint16_t startBin;
  uint16_t count;
  uint8_t  averages;
  uint8_t  reserved;
};

struct WaveformHeader {      // 24 bytes, followed by int16 samples[count]
  uint8_t  source;           // SensorId
  uint8_t  axis;             // 0..2, 255 mono
  uint8_t  decimation;       // 1 = full rate
  uint8_t  reserved;
  uint32_t captureId;
  float    fs;               // effective sample rate (after decimation)
  float    scale;            // physical units per count: g (accel) or Pa (audio)
  uint32_t startIndex;       // first sample index of this chunk (decimated)
  uint16_t count;
  uint16_t totalCount;
};

struct RawHeader {           // 16 bytes, followed by int16 data[frames*channels]
  uint8_t  sensor;           // SensorId
  uint8_t  channels;         // 3 for ADXL/IMU (x,y,z), 1 for audio
  uint16_t frames;
  uint32_t seq;              // chunk counter (detect drops)
  float    fs;
  float    scale;            // units per count (g or Pa; audio uncalibrated -> FS=1.0)
};

struct TrendHeader {         // 8 bytes, followed by LogRecord[count] (32 bytes each)
  uint16_t total;            // records stored on the device
  uint16_t start;            // index of the first record in this frame (0 = oldest)
  uint16_t count;
  uint16_t recordSize;       // 32
};
#pragma pack(pop)

static_assert(sizeof(LivePacket) == 100, "LivePacket layout");
static_assert(sizeof(SpectrumHeader) == 24, "SpectrumHeader layout");
static_assert(sizeof(WaveformHeader) == 24, "WaveformHeader layout");
static_assert(sizeof(RawHeader) == 16, "RawHeader layout");
static_assert(sizeof(TrendHeader) == 8, "TrendHeader layout");

uint16_t crc16(const uint8_t* data, size_t len, uint16_t crc = 0xFFFF);
// Build a complete frame into out (capacity >= len+8). Returns frame length.
size_t buildFrame(uint8_t type, uint8_t seq, const uint8_t* payload, uint16_t len,
                  uint8_t* out, size_t cap);

} // namespace proto
} // namespace mm
