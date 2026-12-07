// =============================================================================
//  MachineMedic - NumFormat.h  (private to src/comms)
//  Fast, allocation-free number -> text conversion for JSON and text output.
//
//  Why not snprintf("%f")?  newlib formats floats through double-precision
//  dtoa, which is software-emulated on the Cortex-M4F (~20-50 us per value).
//  A FEATURES frame holds ~150 numbers and may be generated while a capture
//  is running (5 ms loop budget), so the comms layer uses this integer-based
//  formatter instead (~2-3 us per value).  Pure C++, host-testable.
//
//  fmtFloat rules
//   * `decimals` digits after the point (clamped to 0..9), trailing zeros and
//     a trailing '.' removed when trimZeros is set ("2.310" -> "2.31").
//   * small magnitudes keep >= 3 significant digits (0.000312 with 3 decimals
//     -> "0.000312"), so envelope amplitudes in g do not collapse to "0".
//   * at most 8 significant digits are printed (float holds ~7.2), larger
//     values lose decimals first; |v| >= 1e9 or 0 < |v| < 1e-8 use exponent
//     notation ("1.23e+10", "4.5e-9") which is valid JSON.
//   * NaN / Inf are NOT formatted (returns 0) - the caller decides ("null",
//     "-", "n/a").
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include <stddef.h>

namespace mm {
namespace fmt {

// All functions write a NUL-terminated string and return its length, or 0 if
// it did not fit into `cap` bytes (out is then set to "" when cap > 0).
size_t fmtFloat(char* out, size_t cap, float v, uint8_t decimals, bool trimZeros = true);
size_t fmtU32(char* out, size_t cap, uint32_t v);
size_t fmtI32(char* out, size_t cap, int32_t v);

} // namespace fmt
} // namespace mm
