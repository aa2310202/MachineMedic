// =============================================================================
//  MachineMedic - CommsConfig.h  (private to src/comms)
//  Tunables of the USB / BLE links: buffer sizes, pacing and budgets.
//  The values are chosen so that comms never steals more than ~1-2 ms per
//  loop() while an ADXL capture runs (FIFO deadline MM_LOOP_MAX_GAP_MS) and
//  so that the whole comms layer stays around 18 KB of static RAM.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include <stddef.h>

namespace mm {
namespace cc {

// ------------------------------------------------------------ RAM budget ----
static const size_t USB_TX_BYTES = 5120;    // must hold one max frame (4104 B) + ~1 KB text
static const size_t BLE_TX_BYTES = 6144;    // ~1.2 s of BLE at 5 KB/s (one max frame + 2 KB)
static const size_t BLE_RX_BYTES = 512;     // filled by the NUS RX write handler
static const size_t SCRATCH_BYTES = 4096;   // JSON / payload build buffer (== MAX_PAYLOAD)
static const uint16_t USB_STAGE_SAMPLES = 384;   // raw-stream staging (int16) per link
static const uint16_t BLE_STAGE_SAMPLES = 228;   // 76 xyz frames: 8+16+456 = 480 B = 2 notifications

// Each TX ring must take one maximum frame (MAX_PAYLOAD 4096 + framing) with
// room to spare, otherwise commandRoom() falls back to half the ring and a
// 4 KB schema / get-all reply could no longer be queued in one piece.
//
// BLE ring = 6 KB (v1.0 RAM budget, was 8 KB).  Worst case the pacing rules
// allow: bulk data is queued only while <= BLE_BULK_LOW_WATER (1 KB) is
// pending, plus one bulk frame (FEATURES ~2.5 KB, never > 4104 B) = 5.1 KB,
// with BULK_RESERVE kept free for LIVE / EVENT frames.  A command runs once
// commandRoom() = 4168 B are free (<= 1976 B pending), i.e. it waits for at
// most ~3 KB to drain (~0.6 s at 5 KB/s) behind a FEATURES frame; with 8 KB
// it waited ~1 KB.  Raw streams stop STREAM_RESERVE_BLE short of full and
// yield to a waiting command (roomForStream), so "stream off" always runs.
static_assert(USB_TX_BYTES > 4096 + 72 + 256 && BLE_TX_BYTES > 4096 + 72 + 256,
              "a TX ring must hold one maximum-size frame (see commandRoom())");

// --------------------------------------------------------------- USB link ---
static const uint16_t USB_PACKET = 64;               // CDC full-speed bulk packet
static const uint32_t USB_BUDGET_BYTES_CAPTURE = 1024;
static const uint32_t USB_BUDGET_US_CAPTURE = 600;   // spin budget per poll while capturing
static const uint32_t USB_BUDGET_BYTES_IDLE = 8192;
static const uint32_t USB_BUDGET_US_IDLE = 3000;
static const uint32_t USB_STALL_MS = 250;            // host open (DTR) but not reading
static const uint32_t USB_PUBLISH_FLUSH_US = 30000;  // max blocking flush after an analysis

// --------------------------------------------------------------- BLE link ---
static const uint16_t BLE_MAX_CHUNK = 244;           // ATT MTU 247 - 3 (ArduinoBLE limit)
static const uint16_t BLE_MIN_CHUNK = 20;            // default ATT MTU 23 - 3
static const uint8_t  BLE_NOTIFY_PER_POLL = 6;       // when no capture runs
static const uint16_t BLE_CAPTURE_GAP_MS = 20;       // min spacing of notifications while capturing
static const uint16_t BLE_CAPTURE_GAP_MAX_MS = 320;  // adaptive back-off limit
static const uint32_t BLE_SLOW_WRITE_US = 2000;      // writeValue slower than this = controller full
static const uint32_t BLE_DLE_DELAY_MS = 600;        // request long LL packets this long after connect
static const uint32_t BLE_BATT_PERIOD_MS = 5000;     // Battery Service update check
static const uint16_t BLE_CONN_MIN_INTERVAL = 12;    // x 1.25 ms = 15 ms
static const uint16_t BLE_CONN_MAX_INTERVAL = 24;    // x 1.25 ms = 30 ms
static const uint16_t BLE_DLE_OCTETS = 251;          // LE Data Length Extension (max)
static const uint16_t BLE_DLE_TIME_US = 2120;        // (251 + 14) * 8 us on the 1M PHY

// ------------------------------------------------------ protocol pacing -----
static const size_t CMD_MIN_TX_FREE = 1600;          // execute a command only with this much room
static const size_t BULK_RESERVE = 640;              // keep free for LIVE/EVENT/responses
static const size_t BLE_BULK_LOW_WATER = 1024;       // queue bulk only when <= this is pending
static const size_t STREAM_RESERVE_BLE = 2048;       // raw stream never fills the last 2 KB
static const size_t STREAM_RESERVE_USB = 1024;
static const uint16_t SPEC_CHUNK_USB = 2000;         // bins per SPECTRUM frame (protocol max 2000)
static const uint16_t SPEC_CHUNK_BLE = 480;          // ~1 KB frames keep BLE latency low
static const uint16_t WAVE_CHUNK_USB = 2000;         // samples per WAVEFORM frame
static const uint16_t WAVE_CHUNK_BLE = 480;
static const uint16_t TREND_CHUNK_USB = 120;         // records per TREND frame (protocol max 120)
static const uint16_t TREND_CHUNK_BLE = 30;
static const uint32_t BLE_RAW_BUDGET_BPS = 6000;     // decimate raw streams above this on BLE
static const uint32_t TEXT_CSV_MAX_HZ_USB = 1000;    // "stream <src> csv" line rate limits
static const uint32_t TEXT_CSV_MAX_HZ_BLE = 100;
static const uint32_t PLOT_MAX_HZ = 200;             // Serial Plotter line rate
static const uint32_t STAGE_FLUSH_MS = 50;           // max latency of a partly filled RAW frame
static const uint8_t  JOBS_PER_POLL_CAPTURE = 1;     // deferred frames per link per poll
static const uint8_t  JOBS_PER_POLL_IDLE = 6;
static const uint32_t JOB_BUDGET_US_IDLE = 4000;
static const uint32_t POWER_ACTION_DELAY_MS = 300;   // reply first, then reboot / DFU / sleep

} // namespace cc
} // namespace mm
