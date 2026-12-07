// SPDX-License-Identifier: MIT
// =============================================================================
//  MachineMedic - CorePrivate.h  (private to src/core: Settings.cpp,
//  SettingsRecord.cpp, Storage.cpp)
//  The two things these files must agree on byte for byte: the magic word that
//  starts a Settings record and the CRC-32 that protects every flash record.
// =============================================================================
#pragma once
#include <stdint.h>
#include <stddef.h>

namespace mm {
namespace core {

// Settings::magic - the bytes "MMS1" in memory order (little-endian uint32).
static const uint32_t SETTINGS_MAGIC = 0x31534D4DUL;

// CRC-32/IEEE 802.3 (the zlib / PNG / Ethernet CRC): reflected polynomial
// 0xEDB88320, initial value and final XOR 0xFFFFFFFF; crc32("123456789") ==
// 0xCBF43926.  Nibble-table variant: 64 bytes of table instead of 1 KB, still
// ~4x faster than bit-by-bit.  Pass the previous result as `crc` to checksum
// data in several pieces (e.g. streamed straight out of flash).
inline uint32_t crc32(const void* data, size_t len, uint32_t crc = 0) {
  static const uint32_t kNibble[16] = {
    0x00000000UL, 0x1DB71064UL, 0x3B6E20C8UL, 0x26D930ACUL,
    0x76DC4190UL, 0x6B6B51F4UL, 0x4DB26158UL, 0x5005713CUL,
    0xEDB88320UL, 0xF00F9344UL, 0xD6D6A3E8UL, 0xCB61B38CUL,
    0x9B64C2B0UL, 0x86D3D2D4UL, 0xA00AE278UL, 0xBDBDF21CUL
  };
  const uint8_t* p = static_cast<const uint8_t*>(data);
  crc = ~crc;
  while (len--) {
    crc ^= *p++;
    crc = (crc >> 4) ^ kNibble[crc & 0x0Fu];
    crc = (crc >> 4) ^ kNibble[crc & 0x0Fu];
  }
  return ~crc;
}

} // namespace core
} // namespace mm
