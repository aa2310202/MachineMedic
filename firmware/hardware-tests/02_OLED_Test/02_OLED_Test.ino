// =============================================================================
//  MachineMedic - hardware test 02: 1.3" 128x64 I2C OLED (SH1106 / SSD1306)
//
//  Wiring (wire BY THE LABELS printed on the OLED - the pin order differs
//  between modules: GND-VCC-SCL-SDA or VCC-GND-SCL-SDA):
//    VCC -> 3V3   GND -> GND   SCL -> A5   SDA -> A4
//
//  Cycles through test pages every 2.5 s:
//    1 frame on the outermost pixels + corner marks  (checks the column offset)
//    2 checkerboard                                    (dead pixels, offset)
//    3 the fonts the firmware uses + a big number
//    4 contrast sweep
//    5 inverse video (hardware command)
//  and prints the measured full-frame transfer time (expect ~25-30 ms @ 400 kHz).
//
//  Controller: 1.3" modules almost always use the SH1106 (132-column RAM, so
//  U8g2 applies a 2-column offset). If the frame on page 1 is shifted by 2 px,
//  one edge is missing or the right edge shows a stripe of random pixels, your
//  module has an SSD1306: uncomment USE_SSD1306 below. (In the MachineMedic
//  firmware: Display > Driver, or hold the encoder button while powering on.)
//
//  Board : Arduino Nano 33 BLE Sense Rev1/Rev2   Library: U8g2 (2.36.x)
//  Docs  : docs/bring-up.md (step 4)
// =============================================================================
// SPDX-License-Identifier: MIT

#include <Arduino.h>
#include <Wire.h>
#include <U8g2lib.h>
#include <stdarg.h>

// #define USE_SSD1306

#ifdef USE_SSD1306
U8G2_SSD1306_128X64_NONAME_F_HW_I2C oled(U8G2_R0, U8X8_PIN_NONE);
static const char* const kDriver = "SSD1306";
#else
U8G2_SH1106_128X64_NONAME_F_HW_I2C oled(U8G2_R0, U8X8_PIN_NONE);
static const char* const kDriver = "SH1106";
#endif

static uint8_t g_addr = 0;          // 7-bit address found by the probe
static uint8_t g_page = 0;
static uint32_t g_pageStart = 0;

static void say(const char* fmt, ...) {
  char buf[160];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(buf, sizeof(buf), fmt, ap);
  va_end(ap);
  Serial.print(buf);
}

static bool probe(uint8_t addr) {
  Wire.beginTransmission(addr);
  return Wire.endTransmission() == 0;
}

// Sends the frame buffer and returns the transfer time in microseconds.
static uint32_t timedSend() {
  const uint32_t t0 = micros();
  oled.sendBuffer();
  return micros() - t0;
}

static void pageFrame() {
  oled.clearBuffer();
  oled.drawFrame(0, 0, 128, 64);                  // outermost pixels
  oled.drawBox(0, 0, 6, 6);                       // filled corner marks
  oled.drawBox(122, 0, 6, 6);
  oled.drawBox(0, 58, 6, 6);
  oled.drawBox(122, 58, 6, 6);
  oled.setFont(u8g2_font_7x13B_tr);
  oled.drawStr(16, 18, "MachineMedic");
  oled.setFont(u8g2_font_6x10_tr);
  oled.drawStr(16, 31, "OLED test 1/5");
  char line[24];
  snprintf(line, sizeof(line), "%s @ 0x%02X", kDriver, g_addr);
  oled.drawStr(16, 43, line);
  oled.setFont(u8g2_font_5x7_tr);
  oled.drawStr(10, 55, "4 edges + 4 corners?");
  const uint32_t us = timedSend();
  say("[page 1] Frame on the outermost pixels. All 4 edges and 4 corner squares\n"
      "         must be visible. Full-frame transfer: %lu.%lu ms (expect 25-30 ms)\n",
      (unsigned long)(us / 1000), (unsigned long)((us % 1000) / 100));
  if (us > 60000) {
    say("[WARN]   Transfer is slow: the bus may be running at 100 kHz or the wires\n"
        "         are long; MachineMedic needs 400 kHz on the shared bus.\n");
  }
}

static void pageChecker() {
  oled.clearBuffer();
  for (uint8_t y = 0; y < 64; y += 2) {
    for (uint8_t x = (y & 2) ? 2 : 0; x < 128; x += 4) {
      oled.drawBox(x, y, 2, 2);
    }
  }
  oled.sendBuffer();
  say("[page 2] 2x2 checkerboard: should look uniform grey, no dead lines,\n"
      "         no stripe of random pixels at the left or right edge.\n");
}

static void pageFonts() {
  oled.clearBuffer();
  oled.setFont(u8g2_font_5x7_tr);
  oled.drawStr(0, 7, "5x7: ISO B  RPM 1478  BLE");
  oled.setFont(u8g2_font_6x10_tr);
  oled.drawStr(0, 18, "6x10: Main menu >");
  oled.setFont(u8g2_font_7x13B_tr);
  oled.drawStr(0, 32, "7x13B: Unbalance");
  oled.setFont(u8g2_font_logisoso22_tn);
  oled.drawStr(0, 62, "2.31");
  oled.setFont(u8g2_font_6x10_tr);
  oled.drawStr(62, 62, "mm/s RMS");
  oled.sendBuffer();
  say("[page 3] Fonts used by the firmware (5x7, 6x10, 7x13B, big numbers).\n");
}

static void pageContrast() {
  say("[page 4] Contrast sweep 0 -> 255 (brightness should change smoothly).\n");
  for (int c = 0; c <= 255; c += 15) {
    oled.clearBuffer();
    oled.setFont(u8g2_font_6x10_tr);
    char line[24];
    snprintf(line, sizeof(line), "Contrast %3d", c);
    oled.drawStr(20, 14, line);
    oled.drawFrame(4, 24, 120, 14);
    oled.drawBox(6, 26, (uint8_t)(116 * c / 255), 10);
    oled.drawBox(0, 46, 128, 18);
    oled.setContrast((uint8_t)c);
    oled.sendBuffer();
    delay(120);
  }
  oled.setContrast(160);
}

static void pageInverse() {
  oled.clearBuffer();
  oled.setFont(u8g2_font_7x13B_tr);
  oled.drawStr(14, 28, "Inverse video");
  oled.setFont(u8g2_font_6x10_tr);
  oled.drawStr(20, 46, "(command 0xA7)");
  oled.sendBuffer();
  oled.sendF("c", 0xA7);                           // hardware invert
  say("[page 5] Inverse video: white background, dark text.\n");
}

static void showPage(uint8_t p) {
  oled.sendF("c", 0xA6);                           // back to normal video
  switch (p) {
    case 0: pageFrame(); break;
    case 1: pageChecker(); break;
    case 2: pageFonts(); break;
    case 3: pageContrast(); break;
    default: pageInverse(); break;
  }
}

void setup() {
  Serial.begin(115200);
  const uint32_t t0 = millis();
  while (!Serial && millis() - t0 < 4000) {}

  say("\n==================== MachineMedic OLED test ====================\n");
  say("Driver compiled in: %s (edit USE_SSD1306 to change)\n", kDriver);

  Wire.begin();
  Wire.setClock(400000);
  if (probe(0x3C)) {
    g_addr = 0x3C;
  } else if (probe(0x3D)) {
    g_addr = 0x3D;
  }
  if (g_addr == 0) {
    say("[FAIL] No OLED answers at 0x3C or 0x3D.\n"
        "       * Wire by the LABELS: VCC -> 3V3, GND -> GND (check the order on\n"
        "         YOUR module - GND/VCC are swapped on some boards), SCL -> A5,\n"
        "         SDA -> A4.\n"
        "       * Run 01_I2C_Scanner for a line/pull-up diagnosis.\n"
        "       Continuing anyway at 0x3C so you can watch for signs of life.\n");
    g_addr = 0x3C;
  } else {
    say("[PASS] OLED answers at 0x%02X.\n", g_addr);
  }

  oled.setI2CAddress(g_addr << 1);                 // U8g2 wants the 8-bit form
  oled.setBusClock(400000);
  oled.begin();                                    // re-begins Wire internally
  oled.setContrast(160);
  say("If the screen stays dark: check VCC/GND, then try the other controller.\n");
  g_pageStart = millis();
  showPage(g_page);
}

void loop() {
  if (millis() - g_pageStart >= 2500) {
    g_page = (uint8_t)((g_page + 1) % 5);
    showPage(g_page);
    g_pageStart = millis();
  }
}
