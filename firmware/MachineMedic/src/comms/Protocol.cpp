// =============================================================================
//  MachineMedic - Protocol.cpp
//  Frame CRC and frame builder of the wire protocol (docs/protocol.md 2.1).
//
//  CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF, no reflection, no final XOR,
//  check value of "123456789" = 0x29B1.  Table driven: raw streaming pushes up
//  to ~90 KB/s through this function, where a bitwise CRC would cost ~8 % CPU.
//  The 512-byte table is generated at compile time (C++14 constexpr) so it
//  lives in flash and cannot drift from the polynomial.
//
//  Pure C++ (no Arduino.h): compiled by the host tests as well.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "Protocol.h"
#include <string.h>

namespace mm {
namespace proto {

namespace {

struct CrcTable {
  uint16_t v[256];
  constexpr CrcTable() : v() {
    for (int i = 0; i < 256; ++i) {
      uint16_t c = (uint16_t)(i << 8);
      for (int b = 0; b < 8; ++b) {
        c = (c & 0x8000u) ? (uint16_t)((uint16_t)(c << 1) ^ 0x1021u) : (uint16_t)(c << 1);
      }
      v[i] = c;
    }
  }
};

constexpr CrcTable kCrcTable;

} // namespace

uint16_t crc16(const uint8_t* data, size_t len, uint16_t crc) {
  if (!data) return crc;
  while (len--) {
    crc = (uint16_t)((uint16_t)(crc << 8) ^ kCrcTable.v[((crc >> 8) ^ *data++) & 0xFFu]);
  }
  return crc;
}

size_t buildFrame(uint8_t type, uint8_t seq, const uint8_t* payload, uint16_t len,
                  uint8_t* out, size_t cap) {
  if (!out || len > MAX_PAYLOAD || (len && !payload)) return 0;
  const size_t total = (size_t)HEADER_LEN + len + TRAILER_LEN;
  if (cap < total) return 0;

  // memmove: callers may build the payload in place at out + HEADER_LEN.
  if (len && payload != out + HEADER_LEN) memmove(out + HEADER_LEN, payload, len);
  out[0] = SOF1;
  out[1] = SOF2;
  out[2] = type;
  out[3] = seq;
  out[4] = (uint8_t)(len & 0xFFu);
  out[5] = (uint8_t)(len >> 8);
  const uint16_t crc = crc16(out + 2, (size_t)4 + len);   // type, seq, len, payload
  out[HEADER_LEN + len] = (uint8_t)(crc & 0xFFu);
  out[HEADER_LEN + len + 1] = (uint8_t)(crc >> 8);
  return total;
}

} // namespace proto
} // namespace mm
