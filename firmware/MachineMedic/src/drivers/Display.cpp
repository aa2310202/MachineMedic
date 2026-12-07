// =============================================================================
//  MachineMedic - Display.cpp
//  1.44" ST7735S colour TFT (SPI) or 1.3" SH1106/SSD1306 OLED (I2C) behind one
//  U8g2 frame buffer (see Display.h).
//
//  The U8g2 object is created with new once at boot - the only UI heap object.
//  For the TFT it is a frame-buffer-only U8g2 (the SH1106 128x64 setup with
//  empty byte/GPIO callbacks), plus ~1.8 KB of heap: the lower panel's 1 KB
//  buffer, one pixel row of RGB565 and the tint list.  The OLED needs none of it.
//
//  If no OLED answers and the TFT is not allowed, the object is still created
//  (the UI keeps drawing into the buffer) but every transfer is skipped: a
//  missing display must never slow the main loop down with NACKed I2C.
//
//  ST7735S notes: 128x128 glass inside a 132x162 controller RAM.  The variants
//  differ in the RAM offset of the glass, the red/blue order and inversion;
//  A is the common "1.44 inch green tab" module (Adafruit INITR_144GREENTAB,
//  rotation 0).  Pixels are RGB565, high byte first.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "Display.h"
#include <Wire.h>
#include <SPI.h>
#include <U8g2lib.h>
#include "../config/BoardConfig.h"

namespace mm {

namespace {
const uint8_t OLED_ADDR_ALT = 0x3D;    // SA0 strapped high (resistor moved to "0x7A")
const uint16_t TFT_RAM_W = 132, TFT_RAM_H = 162;

struct TftVariant { uint8_t madctl, colOff, rowOff; bool invert; };
const TftVariant kTft[4] = {
  { 0xC8, 2, 3, false },   // A: MX|MY|BGR, glass at RAM (2,3) - most 1.44" modules
  { 0xC8, 2, 1, false },   // B: glass at RAM (2,1) - a noise line at the top or bottom with A
  { 0xC0, 2, 3, false },   // C: RGB order - red and blue swapped with A
  { 0xC8, 2, 3, true  },   // D: inverted panel - a negative picture with A
};
const char* const kDriverNames[DRV_COUNT] = {
  "SH1106", "SSD1306", "TFT 1.44 A", "TFT 1.44 B", "TFT 1.44 C", "TFT 1.44 D"
};

// ST7735S power-up sequence (Adafruit Rcmd1 + Rcmd3): command, argument count
// (bit 7 = a delay byte in ms follows the arguments), arguments.
const uint8_t kInit[] = {
  0x01, 0x80, 150,                                   // SWRESET
  0x11, 0x80, 150,                                   // SLPOUT
  0xB1, 3, 0x01, 0x2C, 0x2D,                         // FRMCTR1  frame rate, normal mode
  0xB2, 3, 0x01, 0x2C, 0x2D,                         // FRMCTR2  idle mode
  0xB3, 6, 0x01, 0x2C, 0x2D, 0x01, 0x2C, 0x2D,       // FRMCTR3  partial mode
  0xB4, 1, 0x07,                                     // INVCTR   no line inversion
  0xC0, 3, 0xA2, 0x02, 0x84,                         // PWCTR1
  0xC1, 1, 0xC5,                                     // PWCTR2
  0xC2, 2, 0x0A, 0x00,                               // PWCTR3
  0xC3, 2, 0x8A, 0x2A,                               // PWCTR4
  0xC4, 2, 0x8A, 0xEE,                               // PWCTR5
  0xC5, 1, 0x0E,                                     // VMCTR1
  0x3A, 1, 0x05,                                     // COLMOD   16 bit RGB565
  0xE0, 16, 0x02, 0x1C, 0x07, 0x12, 0x37, 0x32, 0x29, 0x2D,
            0x29, 0x25, 0x2B, 0x39, 0x00, 0x01, 0x03, 0x10,   // GMCTRP1
  0xE1, 16, 0x03, 0x1D, 0x07, 0x06, 0x2E, 0x2C, 0x29, 0x2D,
            0x2E, 0x2E, 0x37, 0x3F, 0x00, 0x00, 0x02, 0x10,   // GMCTRN1
  0x13, 0x80, 10,                                    // NORON
};

// U8g2 as a plain 128x64 frame buffer with fonts: no bus, no GPIO.
class U8G2_FrameOnly : public U8G2 {
public:
  explicit U8G2_FrameOnly(const u8g2_cb_t* rotation) : U8G2() {
    u8g2_Setup_sh1106_128x64_noname_f(&u8g2, rotation, u8x8_byte_empty, u8x8_dummy_cb);
  }
};

bool probe(uint8_t addr7) {
  Wire.beginTransmission(addr7);
  return Wire.endTransmission() == 0;
}

U8G2* createOled(uint8_t driver) {
  // Rotation is applied in software (setFlip) so both controllers behave alike.
  if (driver == DRV_SSD1306) return new U8G2_SSD1306_128X64_NONAME_F_HW_I2C(U8G2_R0);
  return new U8G2_SH1106_128X64_NONAME_F_HW_I2C(U8G2_R0);
}

inline uint32_t mix(uint32_t h, uint32_t v) { return (h ^ v) * 16777619u; }
} // namespace

bool Display::oledAnswers() { return probe(MM_OLED_I2C_ADDR) || probe(OLED_ADDR_ALT); }

const char* Display::driverName(uint8_t d) { return d < DRV_COUNT ? kDriverNames[d] : "?"; }

bool Display::begin(uint8_t driver, bool flip, uint8_t contrast, bool allowTft) {
  // Created once: disp.driver only takes effect after a reboot, so a second
  // begin() keeps the panel type it already has (U8G2 has no virtual
  // destructor, and no heap is used after boot anyway).
  contrast_ = contrast;
  if (!u8g2_) {
    if (driver >= DRV_COUNT) driver = DRV_SH1106;
    uint8_t oledAddr = 0;
    if (!driverIsTft(driver)) {
      // Probe both addresses the SH1106/SSD1306 can be strapped to (0x78 /
      // 0x7A in the 8-bit notation printed on most modules).
      if (probe(MM_OLED_I2C_ADDR)) oledAddr = MM_OLED_I2C_ADDR;
      else if (probe(OLED_ADDR_ALT)) oledAddr = OLED_ADDR_ALT;
      if (!oledAddr && allowTft) driver = DRV_TFT_A;   // no OLED: the (undetectable) TFT
    }
    driver_ = driver;
    tft_ = driverIsTft(driver);
    if (tft_) {
      u8g2_ = new U8G2_FrameOnly(U8G2_R0);
      lowerBuf_ = new uint8_t[1024];
      fgRow_ = new uint16_t[128];
      line_ = new uint8_t[256];
      tints_ = new Tint[MAX_TINTS];
      memset(lowerBuf_, 0, 1024);
    } else {
      u8g2_ = createOled(driver);
      u8g2_->setI2CAddress((uint8_t)((oledAddr ? oledAddr : MM_OLED_I2C_ADDR) * 2));
      // U8g2 calls Wire.setClock() before every transfer; keep it at the clock
      // the ADXL345 (same bus) uses so the two devices never fight over it.
      u8g2_->setBusClock(MM_I2C_CLOCK_HZ);
    }
    mainBuf_ = u8g2_->getBufferPtr();
    present_ = tft_ || oledAddr != 0;
  }
  setFlip(flip);
  if (!present_) {
    on_ = false;
    u8g2_->clearBuffer();
    return false;
  }
  if (tft_) {
    u8g2_->begin();                     // buffer only: the callbacks do nothing
    beginTft((uint8_t)(driver_ - DRV_TFT_A));
  } else {
    u8g2_->begin();                     // init sequence, clear, display on (~300 ms)
    // begin() re-created the mbed I2C object (100 kHz default); U8g2 restores
    // the bus clock per transfer, other Wire users must set theirs too.
    u8g2_->setContrast(contrast);
  }
  on_ = true;
  u8g2_->clearBuffer();
  return true;
}

U8G2& Display::g() {
  if (!u8g2_) { u8g2_ = createOled(driver_); mainBuf_ = u8g2_->getBufferPtr(); }   // drawing before begin()
  return *u8g2_;
}

void Display::clear() { g().clearBuffer(); }

void Display::send() {
  if (!present_ || !on_) return;
  if (tft_) { for (uint8_t r = 0; r < 16; ++r) tftSendRow(r); return; }
  u8g2_->sendBuffer();
}

void Display::sendRows(uint8_t firstTileRow, uint8_t tileRows) {
  const uint8_t n = this->tileRows();
  if (!present_ || !on_ || firstTileRow >= n || tileRows == 0) return;
  if (firstTileRow + tileRows > n) tileRows = (uint8_t)(n - firstTileRow);
  if (tft_) {
    for (uint8_t r = 0; r < tileRows; ++r) tftSendRow((uint8_t)(firstTileRow + r));
    return;
  }
  // Tile units (8x8 px); the frame buffer is in panel orientation, so this
  // works unchanged with the software 180-degree rotation.
  u8g2_->updateDisplayArea(0, firstTileRow, 16, tileRows);
}

// ------------------------------------------------------------------ panels --
void Display::selectPanel(uint8_t panel) {
  if (!tft_ || !u8g2_) return;
  panel_ = panel ? 1 : 0;
  u8g2_->getU8g2()->tile_buf_ptr = panel_ ? lowerBuf_ : mainBuf_;
}

// The main UI is the top half; turned 180 degrees it becomes the bottom half
// (each panel's buffer is already drawn rotated).
void Display::mapRow(uint8_t physRow, uint8_t& panel, uint8_t& page) const {
  if (!tft_) { panel = 0; page = (uint8_t)(physRow & 7); return; }
  const bool upper = physRow < 8;
  panel = (upper != flip_) ? 0 : 1;
  page = (uint8_t)(physRow & 7);
}

const uint8_t* Display::tileRowPtr(uint8_t physRow) {
  g();
  uint8_t panel, page;
  mapRow(physRow, panel, page);
  return (panel ? lowerBuf_ : mainBuf_) + page * 128;
}

uint32_t Display::rowSalt(uint8_t physRow) const {
  if (!tft_) return 0;
  uint8_t panel, page;
  mapRow(physRow, panel, page);
  uint32_t h = mix(2166136261u, invert_ ? 1u : 0u);
  const uint8_t y0 = (uint8_t)(page * 8), y1 = (uint8_t)(y0 + 7);
  for (uint8_t i = 0; i < nTints_; ++i) {
    const Tint& t = tints_[i];
    if (t.panel != panel || t.y1 < y0 || t.y0 > y1) continue;
    h = mix(h, (uint32_t)t.x0 | ((uint32_t)t.x1 << 8) | ((uint32_t)t.y0 << 16) | ((uint32_t)t.y1 << 24));
    h = mix(h, t.rgb);
  }
  return h;
}

// ------------------------------------------------------------------ colour --
void Display::clearTints() { nTints_ = 0; }

void Display::tint(int16_t x, int16_t y, int16_t w, int16_t h, uint16_t rgb565) {
  if (!tft_ || w <= 0 || h <= 0 || nTints_ >= MAX_TINTS) return;
  int16_t x0 = x, y0 = y, x1 = (int16_t)(x + w - 1), y1 = (int16_t)(y + h - 1);
  if (flip_) {                          // drawing coordinates -> buffer coordinates (U8G2_R2)
    const int16_t ax = (int16_t)(127 - x1), bx = (int16_t)(127 - x0);
    const int16_t ay = (int16_t)(63 - y1), by = (int16_t)(63 - y0);
    x0 = ax; x1 = bx; y0 = ay; y1 = by;
  }
  if (x0 < 0) x0 = 0;
  if (y0 < 0) y0 = 0;
  if (x1 > 127) x1 = 127;
  if (y1 > 63) y1 = 63;
  if (x0 > x1 || y0 > y1) return;
  Tint& t = tints_[nTints_++];
  t.panel = panel_;
  t.x0 = (uint8_t)x0; t.y0 = (uint8_t)y0; t.x1 = (uint8_t)x1; t.y1 = (uint8_t)y1;
  t.rgb = rgb565;
}

// ---------------------------------------------------------------- settings --
void Display::setContrast(uint8_t c) {
  contrast_ = c;
  if (!present_) return;
  if (tft_) { if (on_) backlight(c); return; }
  u8g2_->setContrast(c);
}

void Display::setFlip(bool flip) {
  // Software rotation: no bus traffic, the caller redraws the whole frame.
  flip_ = flip;
  g().setDisplayRotation(flip ? U8G2_R2 : U8G2_R0);
}

void Display::setInvert(bool inv) {
  invert_ = inv;                        // TFT: swapped palette (rowSalt() changes -> full redraw)
  if (present_ && !tft_) u8g2_->sendF("c", inv ? 0xA7 : 0xA6);   // SH1106/SSD1306: inverse / normal
}

void Display::setPower(bool on) {
  if (present_ && on != on_) {
    if (tft_) {
      if (on) { tftCommand(0x29, nullptr, 0); backlight(contrast_); }   // DISPON
      else { backlight(0); tftCommand(0x28, nullptr, 0); }               // DISPOFF
    } else {
      u8g2_->setPowerSave(on ? 0 : 1);
    }
  }
  on_ = present_ ? on : false;
}

void Display::shutdown() {
  setPower(false);
  if (!tft_ || !present_) return;
  tftCommand(0x10, nullptr, 0);         // SLPIN: a few uA
  analogWrite(MM_PIN_TFT_BL, -1);       // release the PWM, then hold the pin low:
  pinMode(MM_PIN_TFT_BL, OUTPUT);       // outputs keep their level in System OFF
  digitalWrite(MM_PIN_TFT_BL, LOW);
}

// --------------------------------------------------------------------- TFT --
void Display::backlight(uint8_t level) { analogWrite(MM_PIN_TFT_BL, level); }

bool Display::beginTft(uint8_t variant) {
  const TftVariant& v = kTft[variant & 3];
  pinMode(MM_PIN_TFT_CS, OUTPUT);
  digitalWrite(MM_PIN_TFT_CS, HIGH);
  pinMode(MM_PIN_TFT_DC, OUTPUT);
  digitalWrite(MM_PIN_TFT_DC, HIGH);
  pinMode(MM_PIN_TFT_RST, OUTPUT);
  backlight(0);                         // dark until the RAM is cleared
  SPI.begin();
  digitalWrite(MM_PIN_TFT_RST, HIGH);
  delay(5);
  digitalWrite(MM_PIN_TFT_RST, LOW);    // hardware reset (>= 10 us)
  delay(20);
  digitalWrite(MM_PIN_TFT_RST, HIGH);
  delay(150);
  for (size_t i = 0; i < sizeof kInit;) {
    const uint8_t cmd = kInit[i++];
    const uint8_t n = kInit[i++];
    const uint8_t args = (uint8_t)(n & 0x7F);
    tftCommand(cmd, &kInit[i], args);
    i += args;
    if (n & 0x80) delay(kInit[i++]);
  }
  tftCommand(0x36, &v.madctl, 1);       // MADCTL: scan direction, colour order
  tftCommand(v.invert ? 0x21 : 0x20, nullptr, 0);   // INVON / INVOFF
  tftFill(RGB_BLACK);                   // the offset rows outside the glass too
  tftCommand(0x29, nullptr, 0);         // DISPON
  delay(20);
  backlight(contrast_);
  return true;
}

void Display::tftCommand(uint8_t cmd, const uint8_t* data, uint8_t n) {
  SPI.beginTransaction(SPISettings(MM_TFT_SPI_HZ, MSBFIRST, SPI_MODE0));
  digitalWrite(MM_PIN_TFT_CS, LOW);
  digitalWrite(MM_PIN_TFT_DC, LOW);
  SPI.transfer(cmd);
  if (n) {
    digitalWrite(MM_PIN_TFT_DC, HIGH);
    for (uint8_t i = 0; i < n; ++i) SPI.transfer(data[i]);
  }
  digitalWrite(MM_PIN_TFT_CS, HIGH);
  SPI.endTransaction();
}

void Display::tftWindow(uint16_t x0, uint16_t y0, uint16_t x1, uint16_t y1) {
  const uint8_t ca[4] = { (uint8_t)(x0 >> 8), (uint8_t)x0, (uint8_t)(x1 >> 8), (uint8_t)x1 };
  const uint8_t ra[4] = { (uint8_t)(y0 >> 8), (uint8_t)y0, (uint8_t)(y1 >> 8), (uint8_t)y1 };
  digitalWrite(MM_PIN_TFT_DC, LOW);
  SPI.transfer(0x2A);                   // CASET
  digitalWrite(MM_PIN_TFT_DC, HIGH);
  for (uint8_t i = 0; i < 4; ++i) SPI.transfer(ca[i]);
  digitalWrite(MM_PIN_TFT_DC, LOW);
  SPI.transfer(0x2B);                   // RASET
  digitalWrite(MM_PIN_TFT_DC, HIGH);
  for (uint8_t i = 0; i < 4; ++i) SPI.transfer(ra[i]);
  digitalWrite(MM_PIN_TFT_DC, LOW);
  SPI.transfer(0x2C);                   // RAMWR
  digitalWrite(MM_PIN_TFT_DC, HIGH);
}

void Display::tftFill(uint16_t rgb) {
  SPI.beginTransaction(SPISettings(MM_TFT_SPI_HZ, MSBFIRST, SPI_MODE0));
  digitalWrite(MM_PIN_TFT_CS, LOW);
  tftWindow(0, 0, TFT_RAM_W - 1, TFT_RAM_H - 1);
  uint32_t left = (uint32_t)TFT_RAM_W * TFT_RAM_H;
  while (left) {
    const uint32_t n = left > 128 ? 128 : left;
    for (uint32_t i = 0; i < n; ++i) { line_[2 * i] = (uint8_t)(rgb >> 8); line_[2 * i + 1] = (uint8_t)rgb; }
    SPI.transfer(line_, (size_t)(2 * n));
    left -= n;
  }
  digitalWrite(MM_PIN_TFT_CS, HIGH);
  SPI.endTransaction();
}

// One tile row = 8 pixel rows x 128 columns = 2 KB of RGB565.
void Display::tftSendRow(uint8_t physRow) {
  uint8_t panel, page;
  mapRow(physRow, panel, page);
  const uint8_t* src = (panel ? lowerBuf_ : mainBuf_) + page * 128;
  const TftVariant& v = kTft[(driver_ - DRV_TFT_A) & 3];
  const uint16_t fg = invert_ ? RGB_BLACK : RGB_WHITE;
  const uint16_t bg = invert_ ? RGB_WHITE : RGB_BLACK;
  const uint16_t y = (uint16_t)(physRow * 8 + v.rowOff);
  SPI.beginTransaction(SPISettings(MM_TFT_SPI_HZ, MSBFIRST, SPI_MODE0));
  digitalWrite(MM_PIN_TFT_CS, LOW);
  tftWindow(v.colOff, y, (uint16_t)(v.colOff + 127), (uint16_t)(y + 7));
  for (uint8_t r = 0; r < 8; ++r) {
    const uint8_t by = (uint8_t)(page * 8 + r);           // buffer row inside the panel
    for (uint8_t x = 0; x < 128; ++x) fgRow_[x] = fg;
    for (uint8_t i = 0; i < nTints_; ++i) {
      const Tint& t = tints_[i];
      if (t.panel != panel || by < t.y0 || by > t.y1) continue;
      for (uint8_t x = t.x0; x <= t.x1; ++x) fgRow_[x] = t.rgb;
    }
    const uint8_t mask = (uint8_t)(1u << r);
    for (uint8_t x = 0; x < 128; ++x) {
      const uint16_t c = (src[x] & mask) ? fgRow_[x] : bg;
      line_[2 * x] = (uint8_t)(c >> 8);
      line_[2 * x + 1] = (uint8_t)c;
    }
    SPI.transfer(line_, 256);
  }
  digitalWrite(MM_PIN_TFT_CS, HIGH);
  SPI.endTransaction();
}

} // namespace mm
