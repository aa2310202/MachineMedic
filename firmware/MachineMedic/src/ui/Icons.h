// =============================================================================
//  MachineMedic - Icons.h  (private to src/ui)
//  Hand-drawn XBM bitmaps for the status bar and the menus.  XBM rows are
//  LSB-first ((w + 7) / 8 bytes per row), exactly what U8G2::drawXBM expects.
//  The ASCII art above each array IS the source: edit the art, then update the
//  bytes (bit x of a row byte = pixel x).  Larger graphics (splash gear, gauges,
//  plots) are drawn procedurally in Widgets.cpp / Screens*.cpp.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>

namespace mm {
namespace ui {

// PLAY 5x7  (monitoring)
//   X
//   XX
//   XXX
//   XXXX
//   XXX
//   XX
//   X
static const uint8_t ICON_PLAY_W = 5, ICON_PLAY_H = 7;
static const uint8_t ICON_PLAY[] = { 0x01, 0x03, 0x07, 0x0f, 0x07, 0x03, 0x01 };

// HOURGLASS 5x7  (task running: bump test, baseline, calibration, self-test)
//   XXXXX
//   X   X
//    X X
//     X
//    X X
//   X   X
//   XXXXX
static const uint8_t ICON_HOURGLASS_W = 5, ICON_HOURGLASS_H = 7;
static const uint8_t ICON_HOURGLASS[] = { 0x1f, 0x11, 0x0a, 0x04, 0x0a, 0x11, 0x1f };

// STREAM 5x7  (raw data streaming)
//   X
//    X
//   X X
//    X X
//   X X
//    X
//   X
static const uint8_t ICON_STREAM_W = 5, ICON_STREAM_H = 7;
static const uint8_t ICON_STREAM[] = { 0x01, 0x02, 0x05, 0x0a, 0x05, 0x02, 0x01 };

// BELL 7x7  (alarm / warning active)
//      X
//     XXX
//    XXXXX
//    XXXXX
//    XXXXX
//   XXXXXXX
//      X
static const uint8_t ICON_BELL_W = 7, ICON_BELL_H = 7;
static const uint8_t ICON_BELL[] = { 0x08, 0x1c, 0x3e, 0x3e, 0x3e, 0x7f, 0x08 };

// MIC 7x7  (external microphone module detected)
//     XXX
//     XXX
//     XXX
//   X XXX X
//    X   X
//     XXX
//      X
static const uint8_t ICON_MIC_W = 7, ICON_MIC_H = 7;
static const uint8_t ICON_MIC[] = { 0x1c, 0x1c, 0x1c, 0x5d, 0x22, 0x1c, 0x08 };

// BLE 5x7  (Bluetooth rune; drawn inverted in a filled box when connected)
//     X
//     XX
//   X X X
//    XXX
//   X X X
//     XX
//     X
static const uint8_t ICON_BLE_W = 5, ICON_BLE_H = 7;
static const uint8_t ICON_BLE[] = { 0x04, 0x0c, 0x15, 0x0e, 0x15, 0x0c, 0x04 };

// PLUG 5x7  (USB host connected)
//    X X
//    X X
//   XXXXX
//   XXXXX
//    XXX
//     X
//     X
static const uint8_t ICON_PLUG_W = 5, ICON_PLUG_H = 7;
static const uint8_t ICON_PLUG[] = { 0x0a, 0x0a, 0x1f, 0x1f, 0x0e, 0x04, 0x04 };

// PAUSE 5x7  (HOLD: results frozen)
//   XX XX
//   XX XX
//   XX XX
//   XX XX
//   XX XX
//   XX XX
//   XX XX
static const uint8_t ICON_PAUSE_W = 5, ICON_PAUSE_H = 7;
static const uint8_t ICON_PAUSE[] = { 0x1b, 0x1b, 0x1b, 0x1b, 0x1b, 0x1b, 0x1b };

// ARROW 3x5  (submenu marker)
//   X
//   XX
//   XXX
//   XX
//   X
static const uint8_t ICON_ARROW_W = 3, ICON_ARROW_H = 5;
static const uint8_t ICON_ARROW[] = { 0x01, 0x03, 0x07, 0x03, 0x01 };

// BOLT 4x6  (charging, drawn next to the battery gauge)
//     X
//    X
//   XXX
//    XX
//    X
//   X
static const uint8_t ICON_BOLT_W = 4, ICON_BOLT_H = 6;
static const uint8_t ICON_BOLT[] = { 0x04, 0x02, 0x07, 0x06, 0x02, 0x01 };

} // namespace ui
} // namespace mm
