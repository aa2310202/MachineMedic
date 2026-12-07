// =============================================================================
//  MachineMedic - JsonWriter.cpp
//  Allocation-free JSON builder (see JsonWriter.h) and the fast number
//  formatter used by all comms output (see NumFormat.h).
//
//  Design notes
//   * Comma handling: one bit per nesting level in needComma_ records "a value
//     was already written at this level".  key() writes the comma and sets
//     afterKey_ so the following value does not write another one.
//   * Overflow is sticky: the first write that does not fit clears ok_ and
//     every later write is ignored, so the buffer always holds a NUL-terminated
//     (but truncated) prefix.  Callers check ok() and fall back to a smaller
//     document - never send a truncated frame.
//   * Pure C++ (no Arduino.h): compiled by the host tests as well.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "JsonWriter.h"
#include "NumFormat.h"
#include <string.h>

namespace mm {

// ============================================================ number format ==
namespace fmt {
namespace {

const float kPow10f[] = { 1e0f, 1e1f, 1e2f, 1e3f, 1e4f, 1e5f, 1e6f, 1e7f, 1e8f, 1e9f, 1e10f };
const uint32_t kPow10u[] = { 1u, 10u, 100u, 1000u, 10000u, 100000u, 1000000u,
                             10000000u, 100000000u, 1000000000u };
const int kMaxSignificant = 8;      // float carries ~7.2 decimal digits

// Small bounded output cursor; ok=false once something did not fit.
struct Cursor {
  char* p;
  size_t cap;
  size_t n;
  bool ok;
  void put(char c) {
    if (n + 1 < cap) p[n++] = c;
    else ok = false;
  }
  void digits(uint32_t v, int minDigits) {          // decimal, zero padded
    char tmp[10];
    int k = 0;
    do { tmp[k++] = (char)('0' + v % 10u); v /= 10u; } while (v && k < 10);
    while (k < minDigits && k < 10) tmp[k++] = '0';
    while (k) put(tmp[--k]);
  }
  size_t finish() {
    if (!ok || cap == 0) { if (cap) p[0] = '\0'; return 0; }
    p[n] = '\0';
    return n;
  }
};

// m * 10^e with 3 significant digits ("1.23e-9", "4e+12").
void putExponent(Cursor& c, float a) {
  int e = 0;
  float m = a;
  while (m >= 10.0f && e < 60) { m /= 10.0f; ++e; }
  while (m < 1.0f && e > -60) { m *= 10.0f; --e; }
  uint32_t ms = (uint32_t)(m * 100.0f + 0.5f);      // 100..999 (1000 after rounding up)
  if (ms >= 1000u) { ms /= 10u; ++e; }
  c.put((char)('0' + ms / 100u));
  uint32_t frac = ms % 100u;
  if (frac) {
    c.put('.');
    c.put((char)('0' + frac / 10u));
    if (frac % 10u) c.put((char)('0' + frac % 10u));
  }
  c.put('e');
  c.put(e < 0 ? '-' : '+');
  c.digits((uint32_t)(e < 0 ? -e : e), 1);
}

} // namespace

size_t fmtU32(char* out, size_t cap, uint32_t v) {
  Cursor c = { out, cap, 0, true };
  c.digits(v, 1);
  return c.finish();
}

size_t fmtI32(char* out, size_t cap, int32_t v) {
  Cursor c = { out, cap, 0, true };
  // 0u - x is well defined for INT32_MIN (unlike -x)
  uint32_t u = v < 0 ? 0u - (uint32_t)v : (uint32_t)v;
  if (v < 0) c.put('-');
  c.digits(u, 1);
  return c.finish();
}

size_t fmtFloat(char* out, size_t cap, float v, uint8_t decimals, bool trimZeros) {
  if (cap) out[0] = '\0';
  // NaN fails v == v; +/-Inf exceeds the largest finite float.
  if (!(v == v) || v > 3.4028235e38f || v < -3.4028235e38f) return 0;

  Cursor c = { out, cap, 0, true };
  const bool neg = v < 0.0f;
  const float a = neg ? -v : v;
  int d = decimals > 9 ? 9 : (int)decimals;

  if (a != 0.0f && (a >= 1e9f || a < 1e-8f)) {      // outside the fixed-point range
    if (neg) c.put('-');
    putExponent(c, a);
    return c.finish();
  }

  if (a != 0.0f && a < 0.1f) {
    // keep >= 3 significant digits: count the zeros after the decimal point
    float t = a;
    int z = 0;
    while (t < 0.1f && z < 12) { t *= 10.0f; ++z; }
    const int need = z + 3;
    if (need > d) d = need;
    if (d > 10) {                                    // tiny value: exponent form
      if (neg) c.put('-');
      putExponent(c, a);
      return c.finish();
    }
  } else if (a >= 1.0f) {
    int intDigits = 1;
    while (intDigits < 10 && a >= kPow10f[intDigits]) ++intDigits;
    if (intDigits + d > kMaxSignificant) d = intDigits >= kMaxSignificant ? 0 : kMaxSignificant - intDigits;
  }

  // a < 1e9 and the limits above keep the scaled value < 1e9 (fits uint32).
  // d == 10 only happens for 1e-8 <= a < 1e-7, where the integer part is 0
  // (10^10 itself would not fit a uint32).
  // Round half up WITHOUT "+ 0.5f": above 2^23 that addition is itself
  // rounded (ties-to-even) and can bump the last printed digit.
  const float sc = a * kPow10f[d];
  uint32_t scaled = (uint32_t)sc;
  if (sc - (float)scaled >= 0.5f) ++scaled;          // exact for sc < 2^24
  uint32_t ip = 0, fp = scaled;
  if (d < 10) {
    ip = scaled / kPow10u[d];
    fp = scaled % kPow10u[d];
  }

  if (neg && scaled != 0u) c.put('-');               // never print "-0"
  c.digits(ip, 1);
  if (d > 0) {
    int fd = d;
    if (trimZeros) {
      while (fd > 0 && fp % 10u == 0u) { fp /= 10u; --fd; }
    }
    if (fd > 0) {
      c.put('.');
      c.digits(fp, fd);
    }
  }
  return c.finish();
}

} // namespace fmt

// ============================================================== JsonWriter ===
JsonWriter::JsonWriter(char* buf, size_t cap)
    : buf_(buf), cap_(cap), len_(0), ok_(buf != nullptr && cap > 0),
      depth_(0), needComma_(0), afterKey_(false) {
  if (ok_) buf_[0] = '\0';
}

void JsonWriter::reset() {
  len_ = 0;
  ok_ = (buf_ != nullptr && cap_ > 0);
  depth_ = 0;
  needComma_ = 0;
  afterKey_ = false;
  if (ok_) buf_[0] = '\0';
}

void JsonWriter::put(char c) {
  if (!ok_) return;
  if (len_ + 1 >= cap_) {          // keep room for the terminating NUL
    ok_ = false;
    return;
  }
  buf_[len_++] = c;
  buf_[len_] = '\0';
}

void JsonWriter::puts(const char* s) {
  while (*s && ok_) put(*s++);
}

void JsonWriter::comma() {
  if (afterKey_) {                 // value right after "key": - no separator
    afterKey_ = false;
    return;
  }
  const uint32_t bit = 1u << depth_;
  if (needComma_ & bit) put(',');
  needComma_ |= bit;
}

JsonWriter& JsonWriter::beginObject() {
  comma();
  put('{');
  if (depth_ >= 31) { ok_ = false; return *this; }
  ++depth_;
  needComma_ &= ~(1u << depth_);
  return *this;
}

JsonWriter& JsonWriter::endObject() {
  if (depth_ == 0) { ok_ = false; return *this; }
  needComma_ &= ~(1u << depth_);
  --depth_;
  afterKey_ = false;
  put('}');
  return *this;
}

JsonWriter& JsonWriter::beginArray() {
  comma();
  put('[');
  if (depth_ >= 31) { ok_ = false; return *this; }
  ++depth_;
  needComma_ &= ~(1u << depth_);
  return *this;
}

JsonWriter& JsonWriter::endArray() {
  if (depth_ == 0) { ok_ = false; return *this; }
  needComma_ &= ~(1u << depth_);
  --depth_;
  afterKey_ = false;
  put(']');
  return *this;
}

JsonWriter& JsonWriter::key(const char* k) {
  comma();
  put('"');
  for (const char* p = k ? k : ""; *p && ok_; ++p) {
    const char ch = *p;
    if (ch == '"' || ch == '\\') { put('\\'); put(ch); }
    else if ((unsigned char)ch < 0x20) put('_');     // keys are identifiers; never expected
    else put(ch);
  }
  put('"');
  put(':');
  afterKey_ = true;
  return *this;
}

// Bytes >= 0x80 are passed through unchanged (UTF-8); control characters are
// escaped so the output is always valid JSON.
JsonWriter& JsonWriter::str(const char* s) {
  comma();
  if (!s) { puts("null"); return *this; }
  static const char hex[] = "0123456789abcdef";
  put('"');
  for (const unsigned char* p = (const unsigned char*)s; *p && ok_; ++p) {
    const unsigned char ch = *p;
    switch (ch) {
      case '"':  put('\\'); put('"');  break;
      case '\\': put('\\'); put('\\'); break;
      case '\n': put('\\'); put('n');  break;
      case '\r': put('\\'); put('r');  break;
      case '\t': put('\\'); put('t');  break;
      case '\b': put('\\'); put('b');  break;
      case '\f': put('\\'); put('f');  break;
      default:
        if (ch < 0x20) {
          put('\\'); put('u'); put('0'); put('0');
          put(hex[ch >> 4]); put(hex[ch & 0x0F]);
        } else {
          put((char)ch);
        }
    }
  }
  put('"');
  return *this;
}

JsonWriter& JsonWriter::num(float v, uint8_t decimals) {
  comma();
  char tmp[24];
  if (fmt::fmtFloat(tmp, sizeof tmp, v, decimals, true) == 0) puts("null");   // NaN / Inf
  else puts(tmp);
  return *this;
}

JsonWriter& JsonWriter::num(int32_t v) {
  comma();
  char tmp[12];
  fmt::fmtI32(tmp, sizeof tmp, v);
  puts(tmp);
  return *this;
}

JsonWriter& JsonWriter::num(uint32_t v) {
  comma();
  char tmp[12];
  fmt::fmtU32(tmp, sizeof tmp, v);
  puts(tmp);
  return *this;
}

JsonWriter& JsonWriter::boolean(bool b) {
  comma();
  puts(b ? "true" : "false");
  return *this;
}

JsonWriter& JsonWriter::null() {
  comma();
  puts("null");
  return *this;
}

JsonWriter& JsonWriter::raw(const char* jsonFragment) {
  comma();
  puts(jsonFragment ? jsonFragment : "null");
  return *this;
}

} // namespace mm
