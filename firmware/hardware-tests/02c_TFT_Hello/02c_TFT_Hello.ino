// =============================================================================
//  MachineMedic - hardware test 02c: "MachineMedic" on the 1.44" TFT
//  The screen on its own: nothing else needs to be wired.  It draws a red
//  cross and the name in large letters, "Machine" in white and "Medic" in
//  red, on a black background.
//
//  Wiring (wire BY THE LABELS printed on the module):
//    VCC -> 3V3    GND -> GND
//    CLK -> D13    DIN -> D11      (hardware SPI)
//    CE  -> D10    DC  -> D9       RST -> D8
//    BL  -> R11 100 Ohm -> A3     (backlight; this sketch drives it fully on)
//  Some modules label the pins CS / A0 (or RS) / SDA / SCK / LED instead:
//    CS = CE, A0 / RS = DC, SDA = DIN, SCK = CLK, LED = BL.
//
//  Variant: set VARIANT below to the one 02b_TFT_Test found (A on most
//  modules).  With the wrong one: "Medic" blue instead of red -> C, a white
//  background -> D, the text shifted with a line of noise at one edge -> B.
//
//  Screen lit but WHITE (nothing drawn)?  The controller gets no commands.
//  At every start the Serial Monitor (115200 baud) shows a pin self-test: the
//  Nano reads its own five data pins back (with its pull-up, pull-down, and
//  driving HIGH / LOW) and says per pin whether it is fine, damaged, or held
//  by something outside.  Then type a letter and press Enter:
//    p  run the pin self-test again
//    w  wire check: the data pins switch between 0 V and 3.3 V one at a time,
//       once a second; measure each at the SCREEN's pin (meter to its GND)
//    s  next bus: hardware SPI 8 MHz -> 1 MHz -> software SPI (slow, no SPI
//       hardware involved) -> 8 MHz
//    m  minimal start-up on/off: only reset, wake up, 16-bit colour, display
//       on; for modules whose controller is not an ST7735S (e.g. ILI9163C)
//    v  next variant (A-D)        r  draw again
//
//  Board : Arduino Nano 33 BLE Sense Rev1/Rev2   Libraries: none (SPI only)
//  Docs  : docs/bring-up.md (step 4)
// =============================================================================
// SPDX-License-Identifier: MIT

#include <Arduino.h>
#include <SPI.h>
#include <stdarg.h>
#include "nrf.h"
#include "nrf_gpio.h"

#define VARIANT 0                         // 0 = A, 1 = B, 2 = C, 3 = D (see 02b_TFT_Test)

static const int PIN_CLK = D13, PIN_DIN = D11;
static const int PIN_CS = D10, PIN_DC = D9, PIN_RST = D8, PIN_BL = A3;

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
// Minimal start-up: commands every MIPI-DCS controller understands; the power
// and gamma registers stay at the controller's own defaults.
static const uint8_t kInitMinimal[] = {
  0x01, 0x80, 150,                        // software reset
  0x11, 0x80, 150,                        // sleep out
  0x3A, 0x81, 0x05, 10,                   // 16-bit colour
  0x13, 0x80, 10,                         // normal display mode
};

// RGB565 colours
static const uint16_t BLACK = 0x0000, WHITE = 0xFFFF, RED = 0xF800;

// 5 x 7 glyphs, one byte per row (top first), bit 4 = left column.  Only the
// letters of "MachineMedic".
struct Glyph { char ch; uint8_t rows[7]; };
static const Glyph kFont[] = {
  { 'M', { 0x11, 0x1B, 0x15, 0x15, 0x11, 0x11, 0x11 } },
  { 'a', { 0x00, 0x00, 0x0E, 0x01, 0x0F, 0x11, 0x0F } },
  { 'c', { 0x00, 0x00, 0x0E, 0x10, 0x10, 0x11, 0x0E } },
  { 'h', { 0x10, 0x10, 0x16, 0x19, 0x11, 0x11, 0x11 } },
  { 'i', { 0x04, 0x00, 0x0C, 0x04, 0x04, 0x04, 0x0E } },
  { 'n', { 0x00, 0x00, 0x16, 0x19, 0x11, 0x11, 0x11 } },
  { 'e', { 0x00, 0x00, 0x0E, 0x11, 0x1F, 0x10, 0x0E } },
  { 'd', { 0x01, 0x01, 0x0D, 0x13, 0x11, 0x11, 0x0F } },
};

enum Bus : uint8_t { BUS_SPI_8MHZ = 0, BUS_SPI_1MHZ, BUS_SOFT, BUS_COUNT };
static const char* const kBusName[BUS_COUNT] = { "hardware SPI 8 MHz", "hardware SPI 1 MHz",
                                                 "software SPI (~0.2 MHz)" };
static uint8_t g_bus = BUS_SPI_8MHZ;
static bool g_spiOn = false;
static bool g_minimal = false;
static uint8_t g_variant = VARIANT & 3;
static uint8_t g_line[2 * 132];

static void say(const char* fmt, ...) {
  char buf[220];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(buf, sizeof(buf), fmt, ap);
  va_end(ap);
  Serial.print(buf);
}

// ---- SPI peripheral on / off D13 + D11 ---------------------------------------
// While an SPI peripheral has a pin in its PSEL registers it owns that pin and
// GPIO writes do nothing.  SPI.end() is not guaranteed to release them in this
// core, so the peripheral that holds D13 / D11 is switched off and detached
// here (and re-attached exactly as it was afterwards).
struct SpiPark { NRF_SPIM_Type* p; uint32_t en, sck, mosi, miso; };
static SpiPark g_park = { nullptr, 0, 0, 0, 0 };

static uint32_t nrfPin(int arduinoPin) { return (uint32_t)digitalPinToPinName(arduinoPin); }

static bool pselIs(uint32_t psel, int arduinoPin) {
  return (psel & 0x80000000UL) == 0 && (psel & 0x3FUL) == nrfPin(arduinoPin);
}

static void spiPark() {
  if (g_park.p != nullptr) return;
  NRF_SPIM_Type* const all[] = { NRF_SPIM0, NRF_SPIM1, NRF_SPIM2, NRF_SPIM3 };
  for (NRF_SPIM_Type* p : all) {
    if (pselIs(p->PSEL.SCK, PIN_CLK) || pselIs(p->PSEL.MOSI, PIN_DIN)) {
      g_park = { p, p->ENABLE, p->PSEL.SCK, p->PSEL.MOSI, p->PSEL.MISO };
      p->ENABLE = 0;
      p->PSEL.SCK = 0xFFFFFFFFUL;
      p->PSEL.MOSI = 0xFFFFFFFFUL;
      p->PSEL.MISO = 0xFFFFFFFFUL;
      return;
    }
  }
}

static void spiUnpark() {
  if (g_park.p == nullptr) return;
  g_park.p->PSEL.SCK = g_park.sck;
  g_park.p->PSEL.MOSI = g_park.mosi;
  g_park.p->PSEL.MISO = g_park.miso;
  g_park.p->ENABLE = g_park.en;
  g_park.p = nullptr;
}

// ---- bus: hardware SPI (SPIM) or bit-banged on the same two pins ------------
static void busSetup() {
  if (g_bus == BUS_SOFT) {
    spiPark();                                     // D13 / D11 back to the GPIO
    pinMode(PIN_CLK, OUTPUT);
    pinMode(PIN_DIN, OUTPUT);
    digitalWrite(PIN_CLK, LOW);                    // SPI mode 0: clock idles low
    return;
  }
  pinMode(PIN_CLK, OUTPUT);                        // the SPI driver expects outputs
  pinMode(PIN_DIN, OUTPUT);
  spiUnpark();
  if (!g_spiOn) {
    SPI.begin();
    g_spiOn = true;
    // SPI.beginTransaction() only re-programs the clock when the settings
    // change; a fresh SPI object starts at 1 MHz, so force one change.
    SPI.beginTransaction(SPISettings(4000000, MSBFIRST, SPI_MODE0));
    SPI.endTransaction();
  }
}

static void busBegin() {
  if (g_bus != BUS_SOFT)
    SPI.beginTransaction(SPISettings(g_bus == BUS_SPI_8MHZ ? 8000000 : 1000000, MSBFIRST, SPI_MODE0));
  digitalWrite(PIN_CS, LOW);
}

static void busEnd() {
  digitalWrite(PIN_CS, HIGH);
  if (g_bus != BUS_SOFT) SPI.endTransaction();
}

static void busByte(uint8_t b) {
  if (g_bus != BUS_SOFT) { SPI.transfer(b); return; }
  for (int i = 7; i >= 0; --i) {                   // MSB first, sampled on the rising edge
    digitalWrite(PIN_DIN, (b >> i) & 1 ? HIGH : LOW);
    digitalWrite(PIN_CLK, HIGH);
    digitalWrite(PIN_CLK, LOW);
  }
}

static void busBuf(uint8_t* buf, size_t n) {
  if (g_bus != BUS_SOFT) { SPI.transfer(buf, n); return; }   // overwrites buf
  for (size_t i = 0; i < n; ++i) busByte(buf[i]);
}

// ---- ST7735S ----------------------------------------------------------------
static void command(uint8_t cmd, const uint8_t* data, uint8_t n) {
  busBegin();
  digitalWrite(PIN_DC, LOW);
  busByte(cmd);
  digitalWrite(PIN_DC, HIGH);
  for (uint8_t i = 0; i < n; ++i) busByte(data[i]);
  busEnd();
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
  busBegin();
  digitalWrite(PIN_DC, LOW);
  busByte(0x2C);                           // RAMWR
  digitalWrite(PIN_DC, HIGH);
  for (uint16_t r = 0; r < h; ++r) {       // refilled every row: SPI.transfer() overwrites it
    for (uint16_t i = 0; i < w; ++i) { g_line[2 * i] = (uint8_t)(rgb >> 8); g_line[2 * i + 1] = (uint8_t)rgb; }
    busBuf(g_line, 2u * w);
  }
  busEnd();
}

// Rectangle on the 128 x 128 glass.
static void fill(int x, int y, int w, int h, uint16_t rgb) {
  const Variant& v = kVariants[g_variant];
  fillRam((uint16_t)(x + v.colOff), (uint16_t)(y + v.rowOff), (uint16_t)w, (uint16_t)h, rgb);
}

static const Glyph* glyph(char c) {
  for (const Glyph& g : kFont)
    if (g.ch == c) return &g;
  return nullptr;
}

// Width in pixels of s at the given scale (5 columns + 1 gap per letter).
static int textWidth(const char* s, int scale) { return ((int)strlen(s) * 6 - 1) * scale; }

// Draws s with its top-left corner at (x, y); every run of lit pixels in a
// glyph row is one rectangle.
static void drawText(int x, int y, const char* s, int scale, uint16_t rgb) {
  for (; *s; ++s, x += 6 * scale) {
    const Glyph* g = glyph(*s);
    if (g == nullptr) continue;
    for (int r = 0; r < 7; ++r) {
      int c = 0;
      while (c < 5) {
        if (!(g->rows[r] & (0x10 >> c))) { ++c; continue; }
        const int c0 = c;
        while (c < 5 && (g->rows[r] & (0x10 >> c))) ++c;
        fill(x + c0 * scale, y + r * scale, (c - c0) * scale, scale, rgb);
      }
    }
  }
}

static void drawCentered(int y, const char* s, int scale, uint16_t rgb) {
  drawText((128 - textWidth(s, scale)) / 2, y, s, scale, rgb);
}

static void runInit(const uint8_t* t, size_t len) {
  for (size_t i = 0; i < len;) {
    const uint8_t cmd = t[i++];
    const uint8_t n = t[i++];
    command(cmd, &t[i], (uint8_t)(n & 0x7F));
    i += n & 0x7F;
    if (n & 0x80) delay(t[i++]);
  }
}

// Hardware reset, start-up sequence, then the picture.
static void drawAll() {
  const Variant& v = kVariants[g_variant];
  say("\nDrawing: %s, %s start-up, variant %s ...\n", kBusName[g_bus],
      g_minimal ? "minimal" : "ST7735S", v.name);
  const uint32_t t0 = millis();
  busSetup();
  digitalWrite(PIN_CS, HIGH);
  digitalWrite(PIN_RST, HIGH);
  delay(5);
  digitalWrite(PIN_RST, LOW);              // hardware reset pulse
  delay(20);
  digitalWrite(PIN_RST, HIGH);
  delay(150);
  if (g_minimal) runInit(kInitMinimal, sizeof kInitMinimal);
  else runInit(kInit, sizeof kInit);
  command(0x36, &v.madctl, 1);             // MADCTL: scan direction, colour order
  command(v.invert ? 0x21 : 0x20, nullptr, 0);
  fillRam(0, 0, 132, 162, BLACK);          // the whole RAM, rows outside the glass too
  command(0x29, nullptr, 0);               // DISPON
  fill(60, 22, 8, 22, RED);                // the cross: 8 x 22 upright ...
  fill(53, 29, 22, 8, RED);                // ... and 22 x 8 crossbar, centred on x = 64
  drawCentered(54, "Machine", 3, WHITE);
  drawCentered(84, "Medic", 3, RED);
  say("Done in %lu ms.  Expect: a red cross, \"Machine\" in white, \"Medic\" in red, black background.\n",
      (unsigned long)(millis() - t0));
  say("Still white?  w = wire check, s = slower / software SPI, m = minimal start-up, v = variant, r = again\n");
}

// ---- wire check ---------------------------------------------------------------
static int readKey() {                     // a letter, or -1; swallows line endings
  int key = -1;
  while (Serial.available() > 0) {
    const int c = Serial.read();
    if (key < 0 && c != '\r' && c != '\n' && c != ' ') key = c;
  }
  return key;
}

struct Wire_ { int pin; const char* nano; const char* screen; };
static const Wire_ kWires[] = {
  { PIN_CLK, "D13", "CLK (or SCK)" },     { PIN_DIN, "D11", "DIN (or SDA)" },
  { PIN_CS,  "D10", "CE (or CS)" },       { PIN_DC,  "D9",  "DC (or A0 / RS)" },
  { PIN_RST, "D8",  "RST" },              { PIN_BL,  "A3",  "BL (or LED), behind R11" },
};

// ---- pin self-test: the Nano reads its own pins back (no meter needed) -------
static void cfgIn(uint32_t pn, nrf_gpio_pin_pull_t pull) {
  nrf_gpio_cfg(pn, NRF_GPIO_PIN_DIR_INPUT, NRF_GPIO_PIN_INPUT_CONNECT, pull,
               NRF_GPIO_PIN_S0S1, NRF_GPIO_PIN_NOSENSE);
}

static void cfgOut(uint32_t pn, bool high) {
  if (high) nrf_gpio_pin_set(pn); else nrf_gpio_pin_clear(pn);
  nrf_gpio_cfg(pn, NRF_GPIO_PIN_DIR_OUTPUT, NRF_GPIO_PIN_INPUT_CONNECT, NRF_GPIO_PIN_NOPULL,
               NRF_GPIO_PIN_S0S1, NRF_GPIO_PIN_NOSENSE);
}

static int settleRead(uint32_t pn) {
  delayMicroseconds(300);
  return (int)nrf_gpio_pin_read(pn);
}

// For every screen data pin (not BL): the level with the Nano's ~13 kOhm pull-up, with its
// pull-down, and while the Nano drives it HIGH and LOW (input buffer on, so it
// reads what is really on the pin: above 0.7 x 3.3 V = 1, below 0.3 x = 0).
static void pinTest() {
  spiPark();
  say("\n=== Pin self-test at the Nano (no meter needed) ===\n"
      "  pin  screen                    pull-up pull-dn drive-H drive-L  verdict\n");
  int bad = 0;
  for (const Wire_& w : kWires) {
    if (w.pin == PIN_BL) continue;         // loaded by the backlight LED: the meter check covers it
    const uint32_t pn = nrfPin(w.pin);
    cfgIn(pn, NRF_GPIO_PIN_PULLUP);   const int pu = settleRead(pn);
    cfgIn(pn, NRF_GPIO_PIN_PULLDOWN); const int pd = settleRead(pn);
    cfgOut(pn, true);                 const int dh = settleRead(pn);
    cfgOut(pn, false);                const int dl = settleRead(pn);
    const char* v;
    if (!dh && !pu)      { v = "HELD LOW from outside: a short or a damaged input on that line"; ++bad; }
    else if (!dh)        { v = "Nano cannot drive it HIGH: this Nano pin is damaged"; ++bad; }
    else if (dl && pd)   { v = "HELD HIGH from outside: a short to 3V3 on that line"; ++bad; }
    else if (dl)         { v = "Nano cannot drive it LOW: this Nano pin is damaged"; ++bad; }
    else if (!pu && w.pin != PIN_CLK)
                         { v = "a load to GND (~0.3-5 kOhm): damaged screen input or a leak"; ++bad; }
    else if (pd)         v = "OK (pulled up by the module: normal for RST and CE)";
    else                 v = "OK at the Nano";
    say("  %-4s %-25s %4d %7d %7d %7d     %s\n", w.nano, w.screen, pu, pd, dh, dl, v);
  }
  // back to plain outputs, idle levels
  for (const Wire_& w : kWires) pinMode(w.pin, OUTPUT);
  digitalWrite(PIN_CS, HIGH);
  digitalWrite(PIN_RST, HIGH);
  digitalWrite(PIN_DC, HIGH);
  digitalWrite(PIN_CLK, LOW);
  digitalWrite(PIN_BL, HIGH);
  if (bad == 0)
    say("All pins OK at the Nano.  If one still reads 0 V at the SCREEN while it switches (key w),\n"
        "the connection between the Nano and the screen is broken on that line.\n");
  else
    say("%d pin(s) with a problem, see above.  (D13 drives the yellow LED, so its pull-up reads 0: normal.)\n",
        bad);
}

static void wireCheck() {
  spiPark();                               // D13 / D11 as plain GPIO
  for (const Wire_& w : kWires) { pinMode(w.pin, OUTPUT); digitalWrite(w.pin, LOW); }
  say("\n=== Wire check ===\n"
      "Meter on DC volts: black probe on the screen's GND pin, red probe on the pin named below, AT THE\n"
      "SCREEN (on its solder joint, not on the Nano).  The named pin must switch between 0 V and 3.3 V\n"
      "once a second; every other pin stays at 0 V.  Type any letter + Enter for the next pin.\n");
  for (const Wire_& w : kWires) {
    say("\n  Nano %-4s -> screen %-24s switching now ...", w.nano, w.screen);
    if (w.pin == PIN_CLK) say(" (the Nano's yellow LED blinks with it)");
    say("\n");
    readKey();                             // drop anything typed earlier
    bool level = false;
    uint32_t last = 0;
    for (;;) {
      if (millis() - last >= 1000) {
        last = millis();
        level = !level;
        digitalWrite(w.pin, level ? HIGH : LOW);
      }
      if (readKey() >= 0) break;
    }
    digitalWrite(w.pin, LOW);
  }
  say("\nNot switching at the screen: that wire goes elsewhere, the jumper is broken, or the screen's\n"
      "header is not soldered.  All six switch and the screen stays white: try 's' and 'm'.\n");
  digitalWrite(PIN_CS, HIGH);
  digitalWrite(PIN_RST, HIGH);
  digitalWrite(PIN_BL, HIGH);              // backlight back on
  drawAll();
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_CS, OUTPUT);
  digitalWrite(PIN_CS, HIGH);
  pinMode(PIN_DC, OUTPUT);
  pinMode(PIN_RST, OUTPUT);
  pinMode(PIN_BL, OUTPUT);
  digitalWrite(PIN_BL, HIGH);              // backlight on
  const uint32_t t0 = millis();
  while (!Serial && millis() - t0 < 3000) {}
  say("\nMachineMedic test 02c: \"MachineMedic\" on the 1.44\" TFT\n");
  say("A screen that stays dark: VCC, GND or BL.  Lit but white: the controller gets no commands.\n");
  pinTest();
  drawAll();
}

void loop() {
  switch (readKey()) {
    case 'w': case 'W': wireCheck(); break;
    case 'p': case 'P': pinTest(); break;
    case 's': case 'S': g_bus = (uint8_t)((g_bus + 1) % BUS_COUNT); drawAll(); break;
    case 'm': case 'M': g_minimal = !g_minimal; drawAll(); break;
    case 'v': case 'V': g_variant = (uint8_t)((g_variant + 1) % 4); drawAll(); break;
    case 'r': case 'R': drawAll(); break;
    default: break;
  }
}
