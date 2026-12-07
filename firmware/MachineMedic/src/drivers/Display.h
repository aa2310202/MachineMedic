// =============================================================================
//  MachineMedic - Display.h
//  The screen, through U8g2's 128x64 monochrome frame buffer.  Two panel types:
//
//  * 1.44" 128x128 colour TFT (ST7735S, SPI).  The UI draws two 128x64 panels
//    with the same U8g2 code: the main UI (panel 0) and a lower panel (panel 1,
//    a second 1 KB buffer swapped in with selectPanel()).  When the frame is
//    sent, lit pixels get a colour (white, or the colour of a tint() rectangle
//    drawn over them) and dark pixels the background.  The TFT is write-only,
//    so it cannot be detected: it is used when disp.driver selects one of its
//    variants, or when no OLED answers on I2C (begin(..., allowTft)).
//  * 1.3" 128x64 I2C OLED (SH1106 default, SSD1306).  One panel, no colour.
//
//  Boot rescue: holding the encoder button while powering on picks the next
//  driver (handled by App) in case the screen shows garbage.
//
//  Timing: the UI sends the frame in tile rows of 8 pixel rows.  On the OLED a
//  row is 128 bytes of I2C (~3.3 ms, the bus the ADXL345 shares); on the TFT
//  it is 2 KB of SPI at 8 MHz (~2.3 ms, its own bus).  While an acquisition
//  FIFO fills, the UI sends one row per loop (docs/architecture.md).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <Arduino.h>

class U8G2;

namespace mm {

// Settings "disp.driver" options, in this order (core/Settings.cpp kOptDriver).
enum DisplayDriver : uint8_t {
  DRV_SH1106 = 0, DRV_SSD1306,
  DRV_TFT_A, DRV_TFT_B, DRV_TFT_C, DRV_TFT_D,     // ST7735S panel variants
  DRV_COUNT
};
inline bool driverIsTft(uint8_t d) { return d >= DRV_TFT_A && d < DRV_COUNT; }

// RGB565 colours for tint() (TFT; ignored by the OLED)
enum : uint16_t {
  RGB_WHITE  = 0xFFFF, RGB_BLACK = 0x0000, RGB_GREY = 0x8410, RGB_DARKGREY = 0x4208,
  RGB_RED    = 0xF8A2, RGB_ORANGE = 0xFC40, RGB_YELLOW = 0xFF00, RGB_GREEN = 0x3FE7,
  RGB_LIME   = 0xAFE5, RGB_CYAN = 0x2F7F, RGB_BLUE = 0x4D7F, RGB_AMBER = 0xFE20,
  RGB_SKY    = 0x7E7F, RGB_LIGHTGREY = 0xBDF7
};

class Display {
public:
  // driver: DisplayDriver.  OLED drivers probe I2C (Wire must be begun); when
  // no OLED answers and allowTft is true, TFT variant A is used instead.
  bool begin(uint8_t driver, bool flip, uint8_t contrast, bool allowTft = true);
  static bool oledAnswers();         // an OLED acknowledges at 0x3C or 0x3D
  static const char* driverName(uint8_t driver);   // "SH1106", "TFT 1.44 A", ...
  bool present() const { return present_; }   // OLED found, or TFT in use
  bool isTft() const { return tft_; }
  uint8_t driver() const { return driver_; }   // effective driver (after the fallback)
  U8G2& g();                        // U8g2 drawing API, drawing into the selected panel
  void clear();                     // clearBuffer() of the selected panel
  void send();                      // every tile row
  void sendRows(uint8_t firstTileRow, uint8_t tileRows);   // physical rows of 8 px
  uint8_t tileRows() const { return tft_ ? 16 : 8; }

  // ---- panels (TFT): 0 = main UI, 1 = lower panel; the OLED has panel 0 only
  void selectPanel(uint8_t panel);
  uint8_t panel() const { return panel_; }
  const uint8_t* tileRowPtr(uint8_t physRow);  // the 128 buffer bytes shown on that row
  uint32_t rowSalt(uint8_t physRow) const;     // colours of that row (frame diffing)

  // ---- colour (TFT): lit pixels inside the rectangle (drawing coordinates of
  // the selected panel) take this colour; later rectangles win.  Cleared at
  // the start of every frame.
  void clearTints();
  void tint(int16_t x, int16_t y, int16_t w, int16_t h, uint16_t rgb565);

  void setContrast(uint8_t c);      // OLED contrast / TFT backlight (PWM)
  void setFlip(bool flip);          // 180 deg rotation (software)
  void setInvert(bool inv);         // dark on bright
  void setPower(bool on);           // panel off + backlight off / back on
  void shutdown();                  // before System OFF: panel asleep, backlight pin low
  bool isOn() const { return on_; }

private:
  struct Tint { uint8_t panel, x0, y0, x1, y1; uint16_t rgb; };
  static const uint8_t MAX_TINTS = 32;

  U8G2* u8g2_ = nullptr;
  bool present_ = false, on_ = true, tft_ = false, flip_ = false, invert_ = false;
  uint8_t driver_ = 0, panel_ = 0, contrast_ = 200, nTints_ = 0;
  uint8_t* mainBuf_ = nullptr;      // U8g2's own buffer (panel 0)
  uint8_t* lowerBuf_ = nullptr;     // TFT panel 1 (heap, TFT only)
  uint16_t* fgRow_ = nullptr;       // TFT: colour of each column for the pixel row being sent
  uint8_t* line_ = nullptr;         // TFT: one pixel row of RGB565 (256 bytes)
  Tint* tints_ = nullptr;

  bool beginTft(uint8_t variant);
  void tftCommand(uint8_t cmd, const uint8_t* data, uint8_t n);
  void tftWindow(uint16_t x0, uint16_t y0, uint16_t x1, uint16_t y1);   // CS must be low
  void tftSendRow(uint8_t physRow);
  void tftFill(uint16_t rgb);       // the whole controller RAM (132 x 162)
  void mapRow(uint8_t physRow, uint8_t& panel, uint8_t& page) const;
  void backlight(uint8_t level);
};

} // namespace mm
