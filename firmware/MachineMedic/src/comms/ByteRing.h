// =============================================================================
//  MachineMedic - ByteRing.h  (private to src/comms)
//  Fixed-capacity byte FIFO over caller-provided static storage.  Used for the
//  per-link TX queues and the BLE RX queue.  Single-threaded: every user runs
//  in the Arduino loop() thread (ArduinoBLE event handlers included - they are
//  dispatched from BLE.poll()), so no locking is needed.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <string.h>

namespace mm {

class ByteRing {
public:
  ByteRing(uint8_t* storage, size_t capacity) : buf_(storage), cap_(capacity) {}

  size_t capacity() const { return cap_; }
  size_t count() const { return count_; }
  size_t space() const { return cap_ - count_; }
  bool empty() const { return count_ == 0; }
  void clear() { head_ = tail_ = count_ = 0; }

  // Appends up to n bytes; returns the number stored.
  size_t write(const uint8_t* d, size_t n) {
    if (n > space()) n = space();
    size_t first = cap_ - head_;
    if (first > n) first = n;
    memcpy(buf_ + head_, d, first);
    if (n > first) memcpy(buf_, d + first, n - first);
    head_ = (head_ + n) % cap_;
    count_ += n;
    return n;
  }

  // Contiguous readable block at the tail (may be shorter than count()).
  size_t peek(const uint8_t** p) const {
    *p = buf_ + tail_;
    size_t n = cap_ - tail_;
    return n < count_ ? n : count_;
  }

  // Copies up to n bytes from the tail without consuming them (handles wrap).
  size_t copyOut(uint8_t* dst, size_t n) const {
    if (n > count_) n = count_;
    size_t first = cap_ - tail_;
    if (first > n) first = n;
    memcpy(dst, buf_ + tail_, first);
    if (n > first) memcpy(dst + first, buf_, n - first);
    return n;
  }

  void consume(size_t n) {
    if (n > count_) n = count_;
    tail_ = (tail_ + n) % cap_;
    count_ -= n;
  }

  int pop() {                      // -1 if empty
    if (!count_) return -1;
    uint8_t c = buf_[tail_];
    consume(1);
    return c;
  }

private:
  uint8_t* buf_;
  size_t cap_;
  size_t head_ = 0, tail_ = 0, count_ = 0;
};

} // namespace mm
