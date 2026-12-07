// =============================================================================
//  MachineMedic - JsonWriter.h
//  Tiny allocation-free JSON builder writing into a caller-provided buffer.
//  Handles commas automatically, escapes strings, prints NAN/INF as null.
//  On overflow it stops writing and ok() returns false (output truncated).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include <stddef.h>

namespace mm {

class JsonWriter {
public:
  JsonWriter(char* buf, size_t cap);
  JsonWriter& beginObject();                 // '{'
  JsonWriter& endObject();                   // '}'
  JsonWriter& beginArray();                  // '['
  JsonWriter& endArray();                    // ']'
  JsonWriter& key(const char* k);            // "k":
  JsonWriter& str(const char* s);            // "escaped"
  JsonWriter& num(float v, uint8_t decimals = 3);  // NAN -> null
  JsonWriter& num(int32_t v);
  JsonWriter& num(uint32_t v);
  JsonWriter& boolean(bool b);
  JsonWriter& null();
  JsonWriter& raw(const char* jsonFragment); // already-valid JSON value
  // convenience key/value
  JsonWriter& kv(const char* k, const char* s) { return key(k).str(s); }
  JsonWriter& kv(const char* k, float v, uint8_t d = 3) { return key(k).num(v, d); }
  JsonWriter& kv(const char* k, int32_t v) { return key(k).num(v); }
  JsonWriter& kv(const char* k, uint32_t v) { return key(k).num(v); }
  JsonWriter& kvb(const char* k, bool b) { return key(k).boolean(b); }
  size_t length() const { return len_; }
  size_t remaining() const { return cap_ > len_ + 1 ? cap_ - len_ - 1 : 0; }
  bool ok() const { return ok_; }
  const char* c_str() const { return buf_; }
  void reset();
private:
  char* buf_;
  size_t cap_, len_;
  bool ok_;
  uint8_t depth_;
  uint32_t needComma_;   // bit per nesting level
  bool afterKey_;
  void put(char c);
  void puts(const char* s);
  void comma();
};

} // namespace mm
