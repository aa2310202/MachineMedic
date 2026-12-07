// =============================================================================
//  MachineMedic - ui_snapshots/shim/Arduino.h
//  Just enough of the Arduino API to compile the OLED UI (src/ui, the U8g2
//  C++ wrapper and drivers/Display.cpp) on a PC.  Time is simulated: the
//  snapshot program advances it explicitly (hostAdvanceMs).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#ifdef _MSC_VER
#define __attribute__(x)          // GCC attributes (printf format checks) are optional
#endif

typedef uint8_t byte;
typedef bool boolean;
typedef uint32_t PinName;

#define INPUT        0
#define OUTPUT       1
#define INPUT_PULLUP 2
#define LOW          0
#define HIGH         1
#define CHANGE       2
#define FALLING      3
#define RISING       4

#define D0 0
#define D1 1
#define D2 2
#define D3 3
#define D4 4
#define D5 5
#define D6 6
#define D7 7
#define D8 8
#define D9 9
#define D10 10
#define D11 11
#define D12 12
#define D13 13
#define A0 14
#define A1 15
#define A2 16
#define A3 17
#define A4 18
#define A5 19
#define A6 20
#define A7 21

uint32_t millis();
uint32_t micros();
void delay(uint32_t ms);
void delayMicroseconds(uint32_t us);
void hostAdvanceMs(uint32_t ms);       // snapshot program: move simulated time forward

void pinMode(int pin, int mode);       // host_fakes.cpp (the TFT's CS / DC pins are tracked)
inline int digitalRead(int) { return HIGH; }
void digitalWrite(int pin, int level);
void analogWrite(int pin, int value);  // TFT backlight
inline void attachInterrupt(int, void (*)(), int) {}
inline void detachInterrupt(int) {}
inline void noInterrupts() {}
inline void interrupts() {}
#define digitalPinToInterrupt(p) (p)
#define digitalPinToPinName(p) ((PinName)(p))

class Print {
public:
  virtual ~Print() {}
  virtual size_t write(uint8_t c) = 0;
  virtual size_t write(const uint8_t* b, size_t n) {
    size_t k = 0;
    while (n--) k += write(*b++);
    return k;
  }
  size_t print(const char* s) { return write((const uint8_t*)s, strlen(s)); }
};
