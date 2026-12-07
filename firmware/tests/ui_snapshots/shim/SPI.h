// =============================================================================
//  MachineMedic - ui_snapshots/shim/SPI.h
//  Host SPI: every byte goes to the simulated ST7735S in host_fakes.cpp, which
//  decodes CASET / RASET / RAMWR into its 132x162 RAM (TFT snapshots).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include "Arduino.h"

#define MSBFIRST  1
#define SPI_MODE0 0
#define SPI_MODE3 3

class SPISettings {
public:
  SPISettings(uint32_t = 4000000, uint8_t = MSBFIRST, uint8_t = SPI_MODE0) {}
};

void hostSpiByte(uint8_t b);           // host_fakes.cpp

class SPIClass {
public:
  void begin() {}
  void end() {}
  void beginTransaction(SPISettings) {}
  void endTransaction() {}
  uint8_t transfer(uint8_t b) { hostSpiByte(b); return 0; }
  void transfer(void* buf, size_t n) {
    uint8_t* p = (uint8_t*)buf;
    for (size_t i = 0; i < n; ++i) { hostSpiByte(p[i]); p[i] = 0; }
  }
};
extern SPIClass SPI;
