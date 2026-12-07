// =============================================================================
//  MachineMedic - hardware test 02b: 1.44" 128x128 colour TFT (ST7735S, SPI)
//  The "Nokia 5110" footprint module with the pins RST CE DC DIN CLK VCC BL GND.
//
//  Wiring (wire BY THE LABELS printed on the module):
//    VCC -> 3V3    GND -> GND
//    CLK -> D13    DIN -> D11      (hardware SPI; D12 stays free)
//    CE  -> D10    DC  -> D9       RST -> D8
//    BL  -> A3     (backlight; this sketch drives it fully on)
//  Some modules label the pins CS / A0 (or RS) / SDA / SCK / LED instead:
//    CS = CE, A0 / RS = DC, SDA = DIN, SCK = CLK, LED = BL.
//
//  The display is write-only, so the picture is the test.  It shows
//    * a 1-pixel WHITE FRAME on the outermost pixels of the glass,
//    * three colour bars, top to bottom RED, GREEN, BLUE,
//    * a white square in the top-left corner,
//    * 1 to 4 small squares in the top-right corner: the variant (A to D).
//  Press the encoder knob (D4) to try the next variant.  The right one has the
//  frame touching all four edges (no line of noise, nothing cut off), red at
//  the top, and a black background.  Set it in the firmware: Display >
//  Driver > "TFT 1.44 A/B/C/D" (A is used by itself when no OLED is wired),
//  or hold the knob while switching on to step through the variants.
//    A  most modules
//    B  a line of noise at the top or bottom with A
//    C  red and blue swapped with A
//    D  a negative picture (white background) with A
//
//  Board : Arduino Nano 33 BLE Sense Rev1/Rev2   Libraries: none (SPI only)
//  Docs  : docs/bring-up.md (step 4)
// =============================================================================
// SPDX-License-Identifier: MIT

#include <Arduino.h>
#include <SPI.h>
#include <stdarg.h>

static const int PIN_CS = D10, PIN_DC = D9, PIN_RST = D8, PIN_BL = A3, PIN_KNOB = D4;
static const uint32_t SPI_HZ = 8000000;

struct Variant { const char* name; uint8_t madctl, colOff, rowOff; bool invert; };
static const Variant kVariants[4] = {     // the same table as the firmware (drivers/Display.cpp)
  { "A", 0xC8, 2, 3, false },
  { "B", 0xC8, 2, 1, false },
  { "C", 0xC0, 2, 3, false },
  { "D", 0xC8, 2, 3, true  },
};

static const uint8_t kInit[] = {          // ST7735S power-up (Adafruit Rcmd1 + Rcmd3)
  0x01, 0x80, 150,  0x11, 0x80, 150,
  0xB1, 3, 0x01, 0x2C, 0x2D,  0xB2, 3, 0x01, 0x2C, 0x2D,  0xB3, 6, 0x01, 0x2C, 0x2D, 0x01, 0x2C, 0x2D,
  0xB4, 1, 0x07,  0xC0, 3, 0xA2, 0x02, 0x84,  0xC1, 1, 0xC5,  0xC2, 2, 0x0A, 0x00,
  0xC3, 2, 0x8A, 0x2A,  0xC4, 2, 0x8A, 0xEE,  0xC5, 1, 0x0E,  0x3A, 1, 0x05,
  0xE0, 16, 0x02, 0x1C, 0x07, 0x12, 0x37, 0x32, 0x29, 0x2D, 0x29, 0x25, 0x2B, 0x39, 0x00, 0x01, 0x03, 0x10,
  0xE1, 16, 0x03, 0x1D, 0x07, 0x06, 0x2E, 0x2C, 0x29, 0x2D, 0x2E, 0x2E, 0x37, 0x3F, 0x00, 0x00, 0x02, 0x10,
  0x13, 0x80, 10,
};

static uint8_t g_variant = 0;
static uint8_t g_line[2 * 132];

static void say(const char* fmt, ...) {
  char buf[200];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(buf, sizeof(buf), fmt, ap);
  va_end(ap);
  Serial.print(buf);
}

static void command(uint8_t cmd, const uint8_t* data, uint8_t n) {
  SPI.beginTransaction(SPISettings(SPI_HZ, MSBFIRST, SPI_MODE0));
  digitalWrite(PIN_CS, LOW);
  digitalWrite(PIN_DC, LOW);
  SPI.transfer(cmd);
  digitalWrite(PIN_DC, HIGH);
  for (uint8_t i = 0; i < n; ++i) SPI.transfer(data[i]);
  digitalWrite(PIN_CS, HIGH);
  SPI.endTransaction();
}

static void window(uint16_t x0, uint16_t y0, uint16_t x1, uint16_t y1) {
  const uint8_t ca[4] = { (uint8_t)(x0 >> 8), (uint8_t)x0, (uint8_t)(x1 >> 8), (uint8_t)x1 };
  const uint8_t ra[4] = { (uint8_t)(y0 >> 8), (uint8_t)y0, (uint8_t)(y1 >> 8), (uint8_t)y1 };
  command(0x2A, ca, 4);
  command(0x2B, ra, 4);
}

// Fills a rectangle of the controller RAM with one RGB565 colour.
static void fillRam(uint16_t x, uint16_t y, uint16_t w, uint16_t h, uint16_t rgb) {
  window(x, y, (uint16_t)(x + w - 1), (uint16_t)(y + h - 1));
  for (uint16_t i = 0; i < w; ++i) { g_line[2 * i] = (uint8_t)(rgb >> 8); g_line[2 * i + 1] = (uint8_t)rgb; }
  SPI.beginTransaction(SPISettings(SPI_HZ, MSBFIRST, SPI_MODE0));
  digitalWrite(PIN_CS, LOW);
  digitalWrite(PIN_DC, LOW);
  SPI.transfer(0x2C);                      // RAMWR
  digitalWrite(PIN_DC, HIGH);
  for (uint16_t r = 0; r < h; ++r) {
    for (uint16_t i = 0; i < w; ++i) { g_line[2 * i] = (uint8_t)(rgb >> 8); g_line[2 * i + 1] = (uint8_t)rgb; }
    SPI.transfer(g_line, 2u * w);
  }
  digitalWrite(PIN_CS, HIGH);
  SPI.endTransaction();
}

// Rectangle on the 128x128 glass of the current variant.
static void fill(int x, int y, int w, int h, uint16_t rgb) {
  const Variant& v = kVariants[g_variant];
  fillRam((uint16_t)(x + v.colOff), (uint16_t)(y + v.rowOff), (uint16_t)w, (uint16_t)h, rgb);
}

static void drawPattern() {
  const Variant& v = kVariants[g_variant];
  command(0x36, &v.madctl, 1);             // MADCTL: scan direction, colour order
  command(v.invert ? 0x21 : 0x20, nullptr, 0);
  fillRam(0, 0, 132, 162, 0x0000);         // the whole RAM, rows outside the glass too
  fill(0, 0, 128, 1, 0xFFFF);              // frame on the outermost pixels
  fill(0, 127, 128, 1, 0xFFFF);
  fill(0, 0, 1, 128, 0xFFFF);
  fill(127, 0, 1, 128, 0xFFFF);
  fill(4, 4, 12, 12, 0xFFFF);              // top-left marker
  for (uint8_t i = 0; i <= g_variant; ++i) fill(120 - 8 * i, 4, 5, 5, 0xFFFF);   // variant: 1..4 squares
  fill(16, 34, 96, 18, 0xF800);            // RED
  fill(16, 56, 96, 18, 0x07E0);            // GREEN
  fill(16, 78, 96, 18, 0x001F);            // BLUE
  say("Variant %s (MADCTL 0x%02X, glass at RAM %u,%u%s).\n", v.name, v.madctl, v.colOff, v.rowOff,
      v.invert ? ", inverted" : "");
  say("  Check: white frame on all four edges, bars RED / GREEN / BLUE from the top, black background.\n");
  say("  Press the knob for the next variant.\n");
}

void setup() {
  Serial.begin(115200);
  const uint32_t t0 = millis();
  while (!Serial && millis() - t0 < 4000) {}
  say("\nMachineMedic hardware test 02b - 1.44\" ST7735S TFT\n");
  pinMode(PIN_CS, OUTPUT);
  digitalWrite(PIN_CS, HIGH);
  pinMode(PIN_DC, OUTPUT);
  pinMode(PIN_RST, OUTPUT);
  pinMode(PIN_BL, OUTPUT);
  pinMode(PIN_KNOB, INPUT_PULLUP);
  digitalWrite(PIN_BL, HIGH);              // backlight on: if the screen stays dark, check BL and VCC
  SPI.begin();
  digitalWrite(PIN_RST, HIGH);
  delay(5);
  digitalWrite(PIN_RST, LOW);
  delay(20);
  digitalWrite(PIN_RST, HIGH);
  delay(150);
  for (size_t i = 0; i < sizeof kInit;) {
    const uint8_t cmd = kInit[i++];
    const uint8_t n = kInit[i++];
    command(cmd, &kInit[i], (uint8_t)(n & 0x7F));
    i += n & 0x7F;
    if (n & 0x80) delay(kInit[i++]);
  }
  command(0x29, nullptr, 0);               // DISPON
  say("Backlight on (BL = A3 HIGH). A lit but empty screen means the data lines\n"
      "(CLK, DIN, CE, DC, RST) are wrong; a dark screen means VCC, GND or BL.\n\n");
  drawPattern();
}

void loop() {
  static bool was = false;
  const bool pressed = digitalRead(PIN_KNOB) == LOW;
  if (pressed && !was) {
    delay(30);                             // debounce
    g_variant = (uint8_t)((g_variant + 1) % 4);
    drawPattern();
  }
  was = pressed;
  delay(10);
}
