// =============================================================================
//  MachineMedic - Commands.cpp
//  Command processor (docs/protocol.md section 6).  One line in, one reply
//  out: a JSON object {"re":<cmd>,"ok":...} on binary links, a short human
//  line on text links (Serial Monitor, BLE terminal apps).  Commands that
//  answer with data frames (info -> HELLO, status -> LIVE, spec/wave/log get
//  -> SPECTRUM/WAVEFORM/TREND) queue those frames as deferred jobs.
//
//  The processor never drives hardware itself: it calls App actions, the
//  settings registry, storage (trend log) and reads g_state / g_spectra.
//  Flash writes and settings side effects are deferred while a capture runs
//  (see runOrDeferSave / requestApplySettings in Comms.cpp).
//
//  Paginated replies (schema, get all) stop adding entries at kPageLimit so
//  every frame stays below 4 KB; "next" tells the host where to continue.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "CommsInternal.h"
#include "Links.h"
#include "Protocol.h"
#include "../config/Version.h"
#include "../core/Settings.h"
#include "../core/Storage.h"
#include "../app/App.h"
#include "../app/Acquisition.h"
#include "../analysis/SpectrumStore.h"
#include "../analysis/Diagnosis.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

namespace mm {

namespace {

const size_t kPageLimit = 3900;          // JSON payload budget of one paginated reply
const uint8_t kMaxArgs = 12;
const uint16_t kApplyAll = SF_APPLY_DISPLAY | SF_APPLY_ENCODER | SF_APPLY_LEDPOWER | SF_APPLY_PROFILE |
                           SF_APPLY_ANALYSIS | SF_APPLY_SENSORS | SF_APPLY_BLE;


struct Cmd {
  Link& l;
  const char* verb;                      // canonical command word (lower case; "word" is an Arduino macro)
  uint8_t argc;
  char* argv[kMaxArgs];
  const char* orig;                      // untouched copy of the line (for restOf)
  uint8_t off[kMaxArgs];                 // offset of argv[i] in orig
  bool bin;
  Cmd(Link& link) : l(link), verb(""), argc(0), argv(), orig(""), off(), bin(link.binary) {}
  const char* arg(uint8_t i) const { return i < argc ? argv[i] : ""; }
  // rest of the original line from argument i (values with spaces, e.g. names)
  const char* restOf(uint8_t i) const { return i < argc ? orig + off[i] : ""; }
};

typedef void (*Handler)(Cmd& c);
struct CommandDef {
  const char* name;
  Handler fn;
  const char* usage;
};

// ------------------------------------------------------------- helpers ---
void lowerInPlace(char* s) {
  for (; s && *s; ++s) if (*s >= 'A' && *s <= 'Z') *s = (char)(*s - 'A' + 'a');
}

bool parseU32(const char* s, uint32_t& out) {
  if (!s || !*s) return false;
  uint32_t v = 0;
  for (; *s; ++s) {
    if (*s < '0' || *s > '9') return false;
    const uint32_t d = (uint32_t)(*s - '0');
    if (v > (0xFFFFFFFFu - d) / 10u) return false;
    v = v * 10u + d;
  }
  out = v;
  return true;
}

bool parseFloatArg(const char* s, float& out) {
  if (!s || !*s) return false;
  char* end = nullptr;
  const float v = strtof(s, &end);
  if (end == s || (end && *end)) return false;
  out = v;
  return true;
}

// on/off/1/0/true/false/yes/no; -1 if none of them
int parseOnOff(const char* s) {
  if (sameWord(s, "on") || sameWord(s, "1") || sameWord(s, "true") || sameWord(s, "yes")) return 1;
  if (sameWord(s, "off") || sameWord(s, "0") || sameWord(s, "false") || sameWord(s, "no")) return 0;
  return -1;
}

JsonWriter& okJson(Cmd& c) {
  JsonWriter& w = scratchJson();
  w.beginObject().kv("re", c.verb).kvb("ok", true);
  if (c.l.requestId >= 0) w.kv("id", (int32_t)c.l.requestId);
  return w;
}

void sendJson(Cmd& c, JsonWriter& w) {
  w.endObject();
  sendJsonFrame(c.l, proto::F_JSON, w);
}

void fail(Cmd& c, const char* err) {
  if (!err || !*err) err = "failed";
  if (c.bin) {
    JsonWriter& w = scratchJson();
    w.beginObject().kv("re", c.verb).kvb("ok", false);
    if (c.l.requestId >= 0) w.kv("id", (int32_t)c.l.requestId);
    w.kv("err", err).endObject();
    sendJsonFrame(c.l, proto::F_JSON, w);
  } else {
    TextLine t;
    t.s("ERR ").s(err).nl();
    printLine(c.l, t.str());
  }
}

void failApp(Cmd& c, const char* fallback) {
  fail(c, g_state.lastError[0] ? g_state.lastError : fallback);
}

// Plain success: JSON {"re":..,"ok":true} or the given text line.
void ok(Cmd& c, const char* text) {
  if (c.bin) {
    JsonWriter& w = okJson(c);
    sendJson(c, w);
  } else if (text) {
    TextLine t;
    t.s(text).nl();
    printLine(c.l, t.str());
  }
}

const char* typeName(uint8_t t) {
  static const char* const k[] = { "bool", "u8", "u16", "float", "enum", "enum16", "string" };
  return t < 7 ? k[t] : "?";
}

void writeSchemaItem(JsonWriter& w, const SettingDef& d, bool compact) {
  w.beginObject();
  w.kv("id", (uint32_t)d.id).kv("key", d.key).kv("label", d.label ? d.label : d.key);
  w.kv("group", d.group ? d.group : "").kv("type", typeName(d.type));
  if (d.type == ST_STRING) {
    w.kv("min", (int32_t)0).kv("max", (int32_t)(d.size ? d.size - 1 : 0)).kv("step", (int32_t)1);
    w.kv("def", d.defS ? d.defS : "");
  } else {
    w.kv("min", d.minV, 6).kv("max", d.maxV, 6).kv("step", d.step, 6).kv("def", d.defV, 6);
  }
  w.kv("dec", (int32_t)d.decimals).kv("unit", d.unit ? d.unit : "");
  if ((d.type == ST_ENUM || d.type == ST_ENUM16) && d.options && d.optionCount) {
    w.key("options").beginArray();
    for (uint8_t k = 0; k < d.optionCount; ++k) w.str(d.options[k] ? d.options[k] : "");
    w.endArray();
    if (d.type == ST_ENUM16 && d.values) {
      w.key("values").beginArray();
      for (uint8_t k = 0; k < d.optionCount; ++k) w.num((uint32_t)d.values[k]);
      w.endArray();
    }
  }
  w.key("flags").beginArray();
  if (d.flags & SF_PROFILE) w.str("profile");
  if (d.flags & SF_REBOOT) w.str("reboot");
  if (d.flags & SF_ADVANCED) w.str("advanced");
  if (d.flags & SF_READONLY) w.str("readonly");
  if (d.flags & SF_CAL) w.str("cal");
  w.endArray();
  if (!compact && d.help) w.kv("help", d.help);
  w.endObject();
}

void writeSubs(JsonWriter& w, const Link& l) {
  static const struct { uint32_t bit; const char* name; } kSubs[] = {
    { SUB_LIVE, "live" }, { SUB_DIAG, "diag" }, { SUB_FEATURES, "features" },
    { SUB_EVENTS, "events" }, { SUB_TEXTLOG, "log" },
  };
  w.key("subs").beginArray();
  for (const auto& s : kSubs) if (l.subs & s.bit) w.str(s.name);
  char b[24];
  for (uint8_t s = 0; s < SLOT_COUNT; ++s) {
    if (!(l.specSubs & (1u << s))) continue;
    snprintf(b, sizeof b, "spec:%s", slotKey(s));
    w.str(b);
  }
  for (uint8_t ch = 0; ch < WAVE_CHANNELS; ++ch) {
    if (!(l.waveSubs & (1u << ch))) continue;
    uint8_t src, axis;
    waveChannelInfo(ch, src, axis);
    if (axis < 3) snprintf(b, sizeof b, "wave:%s:%s", sensorKey(src), axisKey(axis));
    else snprintf(b, sizeof b, "wave:%s", sensorKey(src));
    w.str(b);
  }
  w.endArray();
}

void printSubsText(Link& l) {
  // Same names as the JSON list, built with a JsonWriter over a stack buffer
  // and printed without the JSON punctuation.
  char buf[600];
  JsonWriter w(buf, sizeof buf);
  w.beginObject();
  writeSubs(w, l);
  w.endObject();
  TextLine t;
  t.s("subs:");
  if (w.ok()) {
    const char* p = strchr(buf, '[');
    bool first = true;
    for (; p && *p; ++p) {
      if (*p == '"') {
        const char* e = strchr(p + 1, '"');
        if (!e) break;
        t.c(first ? ' ' : ' ');
        for (const char* q = p + 1; q < e; ++q) t.c(*q);
        first = false;
        p = e;
      }
    }
    if (first) t.s(" none");
  }
  t.nl();
  printLine(l, t.str());
}

// =========================================================== handlers =====
void cmdHelp(Cmd& c);

void cmdInfo(Cmd& c) {
  if (c.bin) trySendHello(c.l);
  else printInfoText(c.l);
}

void cmdVersion(Cmd& c) {
  if (c.bin) {
    JsonWriter& w = okJson(c);
    w.kv("fw", MM_FW_VERSION).kv("proto", (int32_t)MM_PROTOCOL_VERSION).kv("build", MM_BUILD_DATE);
    sendJson(c, w);
  } else {
    printLine(c.l, MM_PRODUCT_NAME " " MM_FW_VERSION " (protocol 1, built " MM_BUILD_DATE ")\n");
  }
}

void cmdStatus(Cmd& c) { g_comms.sendLive(c.l); }

void cmdSchema(Cmd& c) {
  uint32_t from = 0;
  if (c.argc && !parseU32(c.arg(0), from)) { fail(c, "usage: schema [from]"); return; }
  const uint16_t count = settingsCount();
  JsonWriter& w = okJson(c);
  w.kv("count", (uint32_t)count).kv("from", from);
  w.key("settings").beginArray();
  char itemBuf[2048];                              // one entry (loop() stack), appended with raw()
  uint32_t i = from;
  for (; i < count; ++i) {
    JsonWriter item(itemBuf, sizeof itemBuf);
    writeSchemaItem(item, settingDef((uint16_t)i), false);
    if (!item.ok()) {                              // huge option list: drop the help text
      item.reset();
      writeSchemaItem(item, settingDef((uint16_t)i), true);
      if (!item.ok()) continue;                    // cannot be described in 2 KB: skip it
    }
    if (w.length() + item.length() + 32u > kPageLimit) break;
    w.raw(item.c_str());
  }
  w.endArray();
  if (i < count) w.kv("next", i);
  else w.key("next").null();
  sendJson(c, w);
}

void cmdGetAll(Cmd& c) {
  uint32_t from = 0;
  if (c.argc > 1 && !parseU32(c.arg(1), from)) { fail(c, "usage: get all [from]"); return; }
  const uint16_t count = settingsCount();
  char raw[48];
  if (c.bin) {
    JsonWriter& w = okJson(c);
    w.kv("count", (uint32_t)count).kv("from", from);
    w.key("values").beginObject();
    uint32_t i = from;
    for (; i < count; ++i) {
      const SettingDef& d = settingDef((uint16_t)i);
      if (!settingGetRaw((uint16_t)i, raw, sizeof raw)) raw[0] = '\0';
      const size_t need = strlen(d.key) + 2u * strlen(raw) + 8u;   // worst case: every char escaped
      if (w.length() + need + 32u > kPageLimit) break;
      w.kv(d.key, raw);
    }
    w.endObject();
    if (i < count) w.kv("next", i);
    else w.key("next").null();
    sendJson(c, w);
    return;
  }
  // text: "key = value" lines while the link has room
  char txt[48];
  uint32_t i = from;
  for (; i < count; ++i) {
    if (c.l.txFree() < 256u) break;
    const SettingDef& d = settingDef((uint16_t)i);
    if (!settingGetText((uint16_t)i, txt, sizeof txt)) txt[0] = '\0';
    TextLine t;
    t.s(d.key).pad(14).s(" = ").s(txt).nl();
    printLine(c.l, t.str());
  }
  if (i < count) {
    TextLine t;
    t.s("... more: get all ").u(i).nl();
    printLine(c.l, t.str());
  }
}

const SettingDef* findKey(Cmd& c, uint8_t argi) {
  char* k = c.argv[argi];
  lowerInPlace(k);
  const SettingDef* d = settingFind(k);
  if (!d) {
    TextLine t;
    t.s("unknown key '").s(k).s("'");
    fail(c, t.str());
  }
  return d;
}

void cmdGet(Cmd& c) {
  if (!c.argc) { fail(c, "usage: get <key> | get all [from]"); return; }
  if (sameWord(c.arg(0), "all")) { cmdGetAll(c); return; }
  const SettingDef* d = findKey(c, 0);
  if (!d) return;
  char raw[48], txt[48];
  if (!settingGetRaw(d->id, raw, sizeof raw)) raw[0] = '\0';
  if (!settingGetText(d->id, txt, sizeof txt)) txt[0] = '\0';
  if (c.bin) {
    JsonWriter& w = okJson(c);
    w.kv("key", d->key).kv("value", raw).kv("text", txt);
    sendJson(c, w);
  } else {
    TextLine t;
    t.s(d->key).s(" = ").s(txt).nl();
    printLine(c.l, t.str());
  }
}

void replySetting(Cmd& c, const SettingDef& d) {
  char raw[48], txt[48];
  if (!settingGetRaw(d.id, raw, sizeof raw)) raw[0] = '\0';
  if (!settingGetText(d.id, txt, sizeof txt)) txt[0] = '\0';
  const bool reboot = (d.flags & SF_REBOOT) != 0;
  if (c.bin) {
    JsonWriter& w = okJson(c);
    w.kv("key", d.key).kv("value", raw).kv("text", txt).kvb("reboot", reboot);
    sendJson(c, w);
  } else {
    TextLine t;
    t.s("OK ").s(d.key).s(" = ").s(txt);
    if (reboot) t.s("  (takes effect after reboot)");
    t.nl();
    printLine(c.l, t.str());
  }
}

void cmdSet(Cmd& c) {
  if (c.argc < 2) { fail(c, "usage: set <key> <value>"); return; }
  const SettingDef* d = findKey(c, 0);
  if (!d) return;
  if (d->id == SID_PROFILE) {                      // switching profiles reloads baseline/bump data
    uint32_t n = 0;
    if (!parseU32(c.arg(1), n) || n < 1 || n > MM_MAX_PROFILES) { fail(c, "out of range (1..4)"); return; }
    if (!g_app.selectProfile((uint8_t)(n - 1))) { failApp(c, "profile change failed"); return; }
    replySetting(c, *d);
    return;
  }
  char err[48];
  err[0] = '\0';
  if (!settingSetText(d->id, c.restOf(1), err, sizeof err)) { fail(c, err[0] ? err : "invalid value"); return; }
  requestApplySettings();
  replySetting(c, *d);
  emitSettingsEvent(d->key, &c.l);
}

void cmdSave(Cmd& c) {
  bool deferred = false;
  if (!runOrDeferSave(deferred)) { fail(c, storage::available() ? "flash write failed" : "storage not available"); return; }
  if (c.bin) {
    JsonWriter& w = okJson(c);
    w.kvb("deferred", deferred);
    sendJson(c, w);
  } else {
    ok(c, deferred ? "OK settings will be saved after the current capture" : "OK settings saved");
  }
}

void cmdDefaults(Cmd& c) {
  const bool keepCal = c.argc && sameWord(c.arg(0), "keepcal");
  if (c.argc && !keepCal) { fail(c, "usage: defaults [keepcal]"); return; }
  settingsLoadDefaults(keepCal);
  requestApplySettings(kApplyAll);
  bool deferred = false;
  runOrDeferSave(deferred);
  if (c.bin) {
    JsonWriter& w = okJson(c);
    w.kvb("keepcal", keepCal);
    sendJson(c, w);
  } else {
    ok(c, keepCal ? "OK defaults restored (calibration kept)" : "OK defaults restored");
  }
  emitSettingsEvent("*", &c.l);
}

void cmdProfile(Cmd& c) {
  if (c.argc) {
    uint32_t n = 0;
    if (!parseU32(c.arg(0), n) || n < 1 || n > MM_MAX_PROFILES) { fail(c, "profile must be 1..4"); return; }
    if (!g_app.selectProfile((uint8_t)(n - 1))) { failApp(c, "profile change failed"); return; }
  }
  char name[MM_NAME_LEN + 1];
  strncpy(name, activeProfile().name, MM_NAME_LEN);
  name[MM_NAME_LEN] = '\0';
  if (c.bin) {
    JsonWriter& w = okJson(c);
    w.kv("active", (uint32_t)(g_settings.activeProfile + 1u)).kv("index", (uint32_t)g_settings.activeProfile)
     .kv("name", name);
    sendJson(c, w);
  } else {
    TextLine t;
    t.s("profile ").u(g_settings.activeProfile + 1u).s(": ").s(name).nl();
    printLine(c.l, t.str());
  }
}

void cmdMeasure(Cmd& c) {
  if (!g_app.measureOnce()) { failApp(c, "cannot measure now"); return; }
  if (c.bin) {
    ok(c, nullptr);
  } else {
    LinkState& st = linkState(c.l);
    st.measurePending = true;                      // publishResults() finishes the line
    st.measureStartMs = millis();
    printLine(c.l, "Measuring... ");
  }
}

void cmdMonitor(Cmd& c) {
  if (c.argc) {
    const int on = parseOnOff(c.arg(0));
    if (on < 0) { fail(c, "usage: monitor on|off"); return; }
    if (!g_app.setMonitoring(on == 1)) { failApp(c, "cannot change monitoring now"); return; }
  }
  const bool on = g_state.mode == MODE_MONITOR;
  if (c.bin) {
    JsonWriter& w = okJson(c);
    w.kvb("on", on);
    sendJson(c, w);
  } else {
    ok(c, on ? "OK monitoring on" : "OK monitoring off");
  }
}

// "autodiag" | "autodiag status" | "autodiag start [auto|profile]" | "autodiag stop":
// Automatic Diagnostic (App.h).  Every reply carries the state; the change
// itself also goes to every link as an "autodiag" EVENT (App).
void replyAutoDiag(Cmd& c) {
  const char* setup = diagSetupKey(g_settings.diagSetup);
  if (c.bin) {
    JsonWriter& w = okJson(c);
    w.kvb("on", g_state.autoDiag).kv("setup", setup);
    sendJson(c, w);
  } else {
    TextLine t;
    t.s("Automatic Diagnostic ").s(g_state.autoDiag ? "running" : "off").s(" (setup ").s(setup).c(')').nl();
    printLine(c.l, t.str());
  }
}

void cmdAutoDiag(Cmd& c) {
  const char* sub = c.argc ? c.arg(0) : "status";
  if (sameWord(sub, "start")) {
    int setup = -1;
    if (c.argc > 1) {
      setup = diagSetupParse(c.arg(1));
      if (setup < 0) {
        TextLine t;
        t.s("unknown setup '").s(c.arg(1)).s("' (auto|profile)");
        fail(c, t.str());
        return;
      }
    }
    if (!g_app.startAutoDiag(setup)) { failApp(c, "cannot start Automatic Diagnostic now"); return; }
  } else if (sameWord(sub, "stop")) {
    g_app.stopAutoDiag();
  } else if (!sameWord(sub, "status")) {
    fail(c, "usage: autodiag [status] | autodiag start [auto|profile] | autodiag stop");
    return;
  }
  replyAutoDiag(c);
}

void cmdHold(Cmd& c) {
  if (c.argc) {
    const int on = parseOnOff(c.arg(0));
    if (on < 0) { fail(c, "usage: hold [on|off]"); return; }
    if ((on == 1) != g_state.hold) g_app.toggleHold();
  } else {
    g_app.toggleHold();
  }
  if (c.bin) {
    JsonWriter& w = okJson(c);
    w.kvb("hold", g_state.hold);
    sendJson(c, w);
  } else {
    ok(c, g_state.hold ? "OK hold on" : "OK hold off");
  }
}

// One subscription item -> masks.  false = unknown item.
bool parseSubItem(const char* it, uint32_t& subs, uint16_t& spec, uint8_t& wave, bool& all, bool& none, bool& def) {
  if (sameWord(it, "live")) { subs |= SUB_LIVE; return true; }
  if (sameWord(it, "diag")) { subs |= SUB_DIAG; return true; }
  if (sameWord(it, "features")) { subs |= SUB_FEATURES; return true; }
  if (sameWord(it, "events")) { subs |= SUB_EVENTS; return true; }
  if (sameWord(it, "log") || sameWord(it, "text")) { subs |= SUB_TEXTLOG; return true; }
  if (sameWord(it, "all")) { all = true; return true; }
  if (sameWord(it, "none")) { none = true; return true; }
  if (sameWord(it, "default")) { def = true; return true; }
  char b[32];
  strncpy(b, it, sizeof b - 1);
  b[sizeof b - 1] = '\0';
  char* p2 = strchr(b, ':');
  if (!p2) return false;
  *p2++ = '\0';
  if (sameWord(b, "spec")) {
    if (sameWord(p2, "all")) { spec = (uint16_t)((1u << SLOT_COUNT) - 1u); return true; }
    const int s = parseSlot(p2);
    if (s < 0) return false;
    spec |= (uint16_t)(1u << s);
    return true;
  }
  if (sameWord(b, "wave")) {
    char* p3 = strchr(p2, ':');
    if (p3) *p3++ = '\0';
    if (sameWord(p2, "all")) { wave = 0xFF; return true; }
    const int src = parseSensor(p2);
    if (src < 0) return false;
    if (src <= SENSOR_IMU) {
      if (!p3 || !*p3) {                           // accelerometer without axis: all three
        for (uint8_t a = 0; a < 3; ++a) wave |= (uint8_t)(1u << waveChannel((uint8_t)src, a));
        return true;
      }
      const int ax = parseAxis(p3);
      if (ax < 0) return false;
      wave |= (uint8_t)(1u << waveChannel((uint8_t)src, (uint8_t)ax));
      return true;
    }
    if (p3 && *p3) return false;
    wave |= (uint8_t)(1u << waveChannel((uint8_t)src, AXIS_NONE));
    return true;
  }
  return false;
}

void cmdSub(Cmd& c) {
  const bool add = sameWord(c.verb, "sub");
  uint32_t subs = 0;
  uint16_t spec = 0;
  uint8_t wave = 0;
  bool all = false, none = false, def = false;
  for (uint8_t i = 0; i < c.argc; ++i) {
    // items may also be separated by commas
    char* tok = c.argv[i];
    while (tok && *tok) {
      char* comma = strchr(tok, ',');
      if (comma) *comma = '\0';
      if (*tok && !parseSubItem(tok, subs, spec, wave, all, none, def)) {
        TextLine t;
        t.s("unknown item '").s(tok).s("'");
        fail(c, t.str());
        return;
      }
      tok = comma ? comma + 1 : nullptr;
    }
  }
  Link& l = c.l;
  if (add) {
    if (none) { l.subs = 0; l.specSubs = 0; l.waveSubs = 0; }
    if (def) { l.subs = l.binary ? SUBS_BIN_DEFAULT : SUBS_TEXT_DEFAULT; l.specSubs = 0; l.waveSubs = 0; }
    if (all) {
      l.subs |= SUB_LIVE | SUB_DIAG | SUB_FEATURES | SUB_EVENTS;
      l.specSubs = (uint16_t)((1u << SLOT_COUNT) - 1u);
      l.waveSubs = 0xFF;
    }
    l.subs |= subs;
    l.specSubs |= spec;
    l.waveSubs |= wave;
  } else {
    if (all || none) { l.subs = 0; l.specSubs = 0; l.waveSubs = 0; }
    if (def) l.subs &= ~(l.binary ? SUBS_BIN_DEFAULT : SUBS_TEXT_DEFAULT);
    l.subs &= ~subs;
    l.specSubs &= (uint16_t)~spec;
    l.waveSubs &= (uint8_t)~wave;
    LinkState& st = linkState(l);                  // stop sending what was just unsubscribed
    st.pendSpec &= l.specSubs;
    st.pendWave &= l.waveSubs;
    if (!(l.subs & SUB_FEATURES)) st.pendFeat = 0;
    if (!(l.subs & SUB_DIAG)) st.pendDiag = false;
  }
  if (c.bin) {
    JsonWriter& w = okJson(c);
    writeSubs(w, l);
    sendJson(c, w);
  } else {
    printSubsText(l);
  }
}

// Text mode "spec": a short summary with the strongest lines.
void printSpectrumText(Link& l, uint8_t slot, const SpectrumView& v) {
  TextLine t;
  t.s("spec ").s(slotKey(slot)).s(": ").u(v.nbins).s(" bins, df ").g(v.df, 3).s(" Hz, cid ").u(v.captureId);
  if (v.averages > 1) t.s(", ").u(v.averages).s(" avg");
  t.nl();
  printLine(l, t.str());
  // 5 strongest local maxima (bin 0/1 = DC skipped)
  uint16_t best[5] = { 0, 0, 0, 0, 0 };
  int16_t bestV[5] = { INT16_MIN, INT16_MIN, INT16_MIN, INT16_MIN, INT16_MIN };
  for (uint16_t k = 2; k + 1 < v.nbins; ++k) {
    const int16_t x = v.cdb[k];
    if (x == INT16_MIN || x < v.cdb[k - 1] || x < v.cdb[k + 1]) continue;
    for (uint8_t j = 0; j < 5; ++j) {
      if (x > bestV[j]) {
        for (uint8_t m = 4; m > j; --m) { best[m] = best[m - 1]; bestV[m] = bestV[m - 1]; }
        best[j] = k;
        bestV[j] = x;
        break;
      }
    }
  }
  t.clear();
  t.s("  top:");
  for (uint8_t j = 0; j < 5 && bestV[j] != INT16_MIN; ++j) {
    const float f = best[j] * v.df;
    const float amp = powf(10.0f, bestV[j] / 2000.0f);
    t.s(j ? ",  " : " ").g(f, 2).s(" Hz ");
    if (v.kind == SPEC_AUDIO) t.f(20.0f * log10f(amp / 20e-6f), 1).s(" dB");
    else if (v.kind == SPEC_ACC) t.g(amp, 4).s(" g (").g(amp * 9806.65f / (6.2831853f * f), 3).s(" mm/s)");
    else t.g(amp, 5);
  }
  t.nl();
  printLine(l, t.str());
}

void cmdSpec(Cmd& c) {
  if (!c.argc) { fail(c, "usage: spec <slot>  (adxl_x..xmic_env or 0..10)"); return; }
  const int slot = parseSlot(c.arg(0));
  if (slot < 0) { fail(c, "unknown slot"); return; }
  const SpectrumView v = g_spectra.view((uint8_t)slot);
  if (!v.valid || !v.nbins || !v.cdb) {
    TextLine t;
    t.s("no spectrum for ").s(slotKey((uint8_t)slot));
    fail(c, t.str());
    return;
  }
  if (!c.bin) { printSpectrumText(c.l, (uint8_t)slot, v); return; }
  queueSpectrum(c.l, (uint8_t)slot);
  JsonWriter& w = okJson(c);
  w.kv("slot", slotKey((uint8_t)slot)).kv("bins", (uint32_t)v.nbins).kv("cid", v.captureId);
  sendJson(c, w);
}

void cmdWave(Cmd& c) {
  if (!c.argc) { fail(c, "usage: wave <adxl|imu|pdm|xmic> [axis] [points]"); return; }
  const int src = parseSensor(c.arg(0));
  if (src < 0) { fail(c, "unknown sensor"); return; }
  uint8_t axis = AXIS_NONE;
  uint8_t next = 1;
  if (src <= SENSOR_IMU) {
    const VibrationResult& r = src == SENSOR_ADXL ? g_state.adxl : g_state.imu;
    axis = r.valid && r.primaryAxis < 3 ? r.primaryAxis : (uint8_t)AXIS_Z;
    if (c.argc > 1 && !(c.arg(1)[0] >= '0' && c.arg(1)[0] <= '9' && c.arg(1)[1])) {
      const int a = parseAxis(c.arg(1));           // a single digit 0..2 is an axis, longer numbers are points
      if (a < 0) { fail(c, "unknown axis (x, y or z)"); return; }
      axis = (uint8_t)a;
      next = 2;
    }
  }
  uint32_t points = WAVE_DEFAULT_POINTS;
  if (c.argc > next && !parseU32(c.arg(next), points)) { fail(c, "points must be a number (0 = full)"); return; }
  if (points > 65535u) points = 65535u;
  const uint8_t ch = waveChannel((uint8_t)src, axis);
  const uint8_t r = queueWave(c.l, ch, (uint16_t)points);
  if (!r) {
    fail(c, g_acq.streaming() ? "not available while streaming" : "no waveform captured for this sensor");
    return;
  }
  if (c.bin) {
    JsonWriter& w = okJson(c);
    w.kv("src", sensorKey((uint8_t)src)).kv("axis", axisKey(axis)).kv("points", points).kvb("deferred", r == 2);
    sendJson(c, w);
  } else if (r == 2) {
    ok(c, "waveform follows after the current capture");
  }
}

// "stream <src>[ <src> ...] [csv]": items separated by spaces or commas (like
// sub), "all" = every present sensor of the four, duplicates ignored.  The
// sensors are always reported in protocol order (ADXL, IMU, PDM, XMIC); the
// binary reply describes the first one at the top level (hosts before 1.3.0
// read only that) and every one in "sensors".
const char* const kStreamUsage = "usage: stream <adxl|imu|pdm|xmic|all>[,...] [csv] | stream off";

// Rate of one streamed sensor on this link: fs = output rate, fsIn = fs * decim.
struct StreamRate {
  float fs;
  uint16_t decim;
  uint8_t channels;
};
StreamRate streamRateOf(const Link& l, uint8_t sensor) {
  float fsIn = 0.0f;
  uint16_t decim = 1;
  linkStreamRate(l, sensor, fsIn, decim);
  return StreamRate{ decim ? fsIn / (float)decim : fsIn, decim, sensorChannels(sensor) };
}

uint8_t firstSensor(uint8_t mask) {              // lowest sensor id in a sensorBit() mask
  for (uint8_t s = 0; s <= SENSOR_XMIC; ++s) if (mask & sensorBit(s)) return s;
  return 0xFF;
}

void cmdStream(Cmd& c) {
  Link& l = c.l;
  if (!c.argc || sameWord(c.arg(0), "off") || sameWord(c.arg(0), "stop")) {
    if (c.argc) linkStopStream(l);
    const uint8_t mask = l.rawStream ? linkState(l).stream.mask : 0;
    if (c.bin) {
      JsonWriter& w = okJson(c);
      w.kvb("on", l.rawStream);
      if (l.rawStream) w.kv("sensor", sensorKey(firstSensor(mask)));
      w.key("sensors").beginArray();
      for (uint8_t s = 0; s <= SENSOR_XMIC; ++s) if (mask & sensorBit(s)) w.str(sensorKey(s));
      w.endArray();
      sendJson(c, w);
    } else if (l.rawStream) {
      char keys[24];
      TextLine t;
      t.s("stream running: ").s(sensorKeys(mask, keys, sizeof keys)).s(" (stream off to stop)");
      ok(c, t.str());
    } else {
      ok(c, "OK stream off");
    }
    return;
  }
  uint8_t mask = 0;
  bool csv = false, all = false;
  for (uint8_t i = 0; i < c.argc; ++i) {
    char* tok = c.argv[i];                         // items may also be separated by commas
    while (tok && *tok) {
      char* comma = strchr(tok, ',');
      if (comma) *comma = '\0';
      if (*tok) {
        if (sameWord(tok, "csv")) {
          csv = true;
        } else if (sameWord(tok, "all")) {
          all = true;
          mask |= (uint8_t)(g_state.sensorsPresent & STREAM_SENSOR_MASK);
        } else {
          const int s = parseSensor(tok);
          if (s < 0) { fail(c, kStreamUsage); return; }
          mask |= sensorBit((uint8_t)s);
        }
      }
      tok = comma ? comma + 1 : nullptr;
    }
  }
  if (!mask) { fail(c, all ? "no sensor present" : kStreamUsage); return; }
  const bool multi = (mask & (mask - 1u)) != 0;
  if (csv && multi) { fail(c, "csv streams one sensor"); return; }
  const uint8_t mode = (csv && !l.binary) ? SM_CSV : SM_RAW;
  char err[48];
  if (!linkStartStream(l, mask, mode, err, sizeof err)) { fail(c, err); return; }
  const uint8_t first = firstSensor(mask);
  if (c.bin) {
    const StreamRate r = streamRateOf(l, first);
    JsonWriter& w = okJson(c);
    w.kv("sensor", sensorKey(first)).kv("fs", r.fs, 2).kv("fsIn", r.fs * r.decim, 2)
     .kv("decim", (uint32_t)r.decim).kv("channels", (uint32_t)r.channels).kvb("csv", mode == SM_CSV);
    w.key("sensors").beginArray();
    for (uint8_t s = 0; s <= SENSOR_XMIC; ++s) {
      if (!(mask & sensorBit(s))) continue;
      const StreamRate q = streamRateOf(l, s);
      w.beginObject().kv("sensor", sensorKey(s)).kv("fs", q.fs, 2).kv("fsIn", q.fs * q.decim, 2)
       .kv("decim", (uint32_t)q.decim).kv("channels", (uint32_t)q.channels).endObject();
    }
    w.endArray();
    sendJson(c, w);
  } else if (!multi) {
    const StreamRate r = streamRateOf(l, first);
    TextLine t;
    t.s("OK streaming ").s(sensorKey(first)).c(' ').g(r.fs, 2).s(" Hz, ").u(r.channels).s(r.channels == 1 ? " channel" : " channels");
    if (r.decim > 1) t.s(" (1/").u(r.decim).s(" averaged for this link)");
    t.s(mode == SM_CSV ? " as CSV" : " as RAW frames").nl();
    printLine(l, t.str());
  } else {
    // "OK streaming adxl 800 Hz (3 ch), imu 104 Hz (3 ch) as RAW frames"
    TextLine t;
    t.s("OK streaming");
    for (uint8_t s = 0; s <= SENSOR_XMIC; ++s) {
      if (!(mask & sensorBit(s))) continue;
      const StreamRate q = streamRateOf(l, s);
      if (s != first) t.c(',');
      t.c(' ').s(sensorKey(s)).c(' ').g(q.fs, 2).s(" Hz (").u(q.channels).s(" ch");
      if (q.decim > 1) t.s(", 1/").u(q.decim).s(" averaged");
      t.c(')');
    }
    t.s(" as RAW frames").nl();
    printLine(l, t.str());
  }
}

void cmdPlot(Cmd& c) {
  Link& l = c.l;
  if (l.binary) { fail(c, "plot needs text mode (binary links use stream)"); return; }
  if (!c.argc || sameWord(c.arg(0), "off")) { linkStopStream(l); return; }
  const int src = parseSensor(c.arg(0));
  if (src < 0) { fail(c, "usage: plot <adxl|imu|xmic|pdm|off>"); return; }
  char err[48];
  if (!linkStartStream(l, sensorBit((uint8_t)src), SM_PLOT, err, sizeof err)) fail(c, err);
  // success: no text - the Serial Plotter would draw it as a series
}

void cmdLog(Cmd& c) {
  const char* sub = c.argc ? c.arg(0) : "count";
  if (sameWord(sub, "count")) {
    if (c.bin) {
      JsonWriter& w = okJson(c);
      w.kv("count", (uint32_t)storage::logCount()).kv("capacity", (uint32_t)storage::logCapacity());
      sendJson(c, w);
    } else {
      TextLine t;
      t.s("log: ").u(storage::logCount()).s(" of ").u(storage::logCapacity()).s(" records").nl();
      printLine(c.l, t.str());
    }
    return;
  }
  if (sameWord(sub, "get")) {
    uint32_t from = 0, n = 0xFFFF;
    if ((c.argc > 1 && !parseU32(c.arg(1), from)) || (c.argc > 2 && !parseU32(c.arg(2), n))) {
      fail(c, "usage: log get <from> <n>");
      return;
    }
    if (from > 0xFFFF) from = 0xFFFF;
    if (n > 0xFFFF) n = 0xFFFF;
    if (!c.bin && storage::logCount() > from) {
      printLine(c.l, "# idx,time,profile,point,flags,level,vel_mm_s,acc_g,peak_g,kurt,crest,rpm,"
                     "amp1x,amp2x,fault,conf,dba,temp_c,health,anomaly\n");
    }
    const uint16_t sent = queueTrend(c.l, (uint16_t)from, (uint16_t)n);
    if (c.bin) {
      JsonWriter& w = okJson(c);
      w.kv("from", from).kv("count", (uint32_t)sent).kv("total", (uint32_t)storage::logCount());
      sendJson(c, w);
    } else if (!sent) {
      ok(c, "log: no records in that range");
    }
    return;
  }
  if (sameWord(sub, "clear")) {
    bool deferred = false;
    if (!runOrDeferLogClear(deferred)) { fail(c, storage::available() ? "flash erase failed" : "storage not available"); return; }
    if (c.bin) {
      JsonWriter& w = okJson(c);
      w.kvb("deferred", deferred).kv("count", (uint32_t)storage::logCount());
      sendJson(c, w);
    } else {
      ok(c, deferred ? "OK log will be cleared after the current capture" : "OK log cleared");
    }
    return;
  }
  if (sameWord(sub, "now")) {
    if (!g_app.logNow()) { failApp(c, "no result to log"); return; }
    if (c.bin) {
      JsonWriter& w = okJson(c);
      w.kv("count", (uint32_t)storage::logCount()).kv("capacity", (uint32_t)storage::logCapacity());
      sendJson(c, w);
    } else {
      ok(c, "OK record written");
    }
    return;
  }
  fail(c, "usage: log count | log get <from> <n> | log clear | log now");
}

void replyBaseline(Cmd& c, const char* text) {
  if (c.bin) {
    JsonWriter& w = okJson(c);
    w.kvb("valid", g_state.baselineValid).kv("count", (uint32_t)g_state.baselineProgress)
     .kv("target", (uint32_t)g_state.baselineTarget).kvb("learning", g_state.mode == MODE_BASELINE);
    sendJson(c, w);
  } else {
    TextLine t;
    if (text) t.s(text).s("  ");
    t.s("baseline ").s(g_state.baselineValid ? "valid" : "none");
    if (g_state.mode == MODE_BASELINE) t.s(", learning ").u(g_state.baselineProgress).c('/').u(g_state.baselineTarget);
    t.nl();
    printLine(c.l, t.str());
  }
}

void cmdBaseline(Cmd& c) {
  const char* sub = c.argc ? c.arg(0) : "status";
  if (sameWord(sub, "learn")) {
    uint32_t n = 10;
    // 3..60 is what App::startBaseline accepts (it would clamp silently).
    if (c.argc > 1 && (!parseU32(c.arg(1), n) || n < 3 || n > 60)) { fail(c, "captures must be 3..60"); return; }
    if (!g_app.startBaseline((uint8_t)n)) { failApp(c, "cannot learn a baseline now"); return; }
    replyBaseline(c, "OK learning");
  } else if (sameWord(sub, "clear")) {
    if (!g_app.clearBaseline()) { failApp(c, "clear failed"); return; }
    replyBaseline(c, "OK cleared");
  } else if (sameWord(sub, "status")) {
    replyBaseline(c, nullptr);
  } else {
    fail(c, "usage: baseline learn [n] | baseline clear | baseline status");
  }
}

void cmdBump(Cmd& c) {
  uint32_t hits = 5;
  if (c.argc && (!parseU32(c.arg(0), hits) || hits < 1 || hits > 20)) { fail(c, "hits must be 1..20"); return; }
  if (!g_app.startBumpTest((uint8_t)hits)) { failApp(c, "cannot start the bump test now"); return; }
  if (c.bin) {
    JsonWriter& w = okJson(c);
    w.kv("target", hits);
    sendJson(c, w);
  } else {
    TextLine t;
    t.s("OK bump test: stop the machine, then tap near the sensor ").u(hits).s(" times").nl();
    printLine(c.l, t.str());
  }
}

void replyCal(Cmd& c) {
  const CalState& s = g_state.cal;
  const bool active = g_state.mode == MODE_CALIBRATE;
  if (c.bin) {
    JsonWriter& w = okJson(c);
    w.kvb("active", active);
    if (active || s.done) {
      w.kv("type", calTypeKey(s.type)).kv("name", calTypeName(s.type));
      w.kv("step", (uint32_t)s.step).kv("steps", (uint32_t)s.steps).kv("prompt", s.prompt);
      w.kvb("needsValue", s.needsValue).kv("valueLabel", s.valueLabel);
      w.kv("valueMin", s.valueMin, 4).kv("valueMax", s.valueMax, 4).kv("valueDefault", s.valueDefault, 4)
       .kv("valueStep", s.valueStep, 4);
      // The wizard's outcome is "passed" here: "ok" is already the reply's
      // command status, and a duplicate key would make JSON.parse() keep the
      // last one (a running wizard would read as a rejected command).  The
      // "cal" EVENT has no command status and carries the outcome as "ok".
      w.kvb("busy", s.busy).kvb("done", s.done).kvb("passed", s.ok).kv("result", s.result);
    }
    sendJson(c, w);
    return;
  }
  TextLine t;
  if (!active && !s.done) {
    t.s("cal: no calibration running (cal list)");
  } else if (s.done) {
    t.s("cal ").s(calTypeKey(s.type)).s(s.ok ? ": done - " : ": FAILED - ").s(s.result);
  } else {
    t.s("cal ").s(calTypeKey(s.type)).s(" step ").u(s.step + 1u).c('/').u(s.steps).s(": ").s(s.prompt);
    if (s.busy) t.s(" (measuring...)");
    else if (s.needsValue) t.s("  -> cal confirm <").s(s.valueLabel).c('>');
  }
  t.nl();
  printLine(c.l, t.str());
}

void cmdCal(Cmd& c) {
  const char* sub = c.argc ? c.arg(0) : "status";
  if (sameWord(sub, "list")) {
    if (c.bin) {
      JsonWriter& w = okJson(c);
      w.key("types").beginArray();
      for (uint8_t t = 0; t < CAL_COUNT; ++t) w.beginObject().kv("key", calTypeKey(t)).kv("name", calTypeName(t)).endObject();
      w.endArray();
      sendJson(c, w);
    } else {
      for (uint8_t t = 0; t < CAL_COUNT; ++t) {
        TextLine line;
        line.s("  ").s(calTypeKey(t)).pad(14).s(calTypeName(t)).nl();
        printLine(c.l, line.str());
      }
    }
    return;
  }
  if (sameWord(sub, "start")) {
    int type = -1;
    for (uint8_t t = 0; t < CAL_COUNT; ++t) if (sameWord(c.arg(1), calTypeKey(t))) type = t;
    uint32_t n = 0;
    if (type < 0 && parseU32(c.arg(1), n) && n < CAL_COUNT) type = (int)n;
    if (type < 0) { fail(c, "usage: cal start <adxl_flat|adxl_6pt|imu_flat|xmic_spl|pdm_spl|battery|adxl_ref>"); return; }
    if (!g_app.startCalibration((uint8_t)type)) { failApp(c, "cannot start calibration now"); return; }
    replyCal(c);
    return;
  }
  if (sameWord(sub, "confirm")) {
    float v = 0.0f;
    if (c.argc > 1) {
      if (!parseFloatArg(c.arg(1), v)) { fail(c, "value must be a number"); return; }
    } else if (g_state.cal.needsValue) {
      TextLine t;
      t.s("value required: cal confirm <").s(g_state.cal.valueLabel).c('>');
      fail(c, t.str());
      return;
    }
    if (!g_app.calibrationConfirm(v)) { failApp(c, "confirm rejected"); return; }
    replyCal(c);
    return;
  }
  if (sameWord(sub, "cancel")) {
    if (g_state.mode == MODE_CALIBRATE) g_app.cancelTask();
    replyCal(c);
    return;
  }
  if (sameWord(sub, "status")) { replyCal(c); return; }
  fail(c, "usage: cal list | cal start <type> | cal confirm [value] | cal cancel | cal status");
}

void cmdSelftest(Cmd& c) {
  if (!g_app.startSelfTest()) { failApp(c, "cannot start the self-test now"); return; }
  ok(c, "OK self-test running (results follow)");
}

void cmdCancel(Cmd& c) {
  g_app.cancelTask();
  linkStopStream(c.l);
  cancelJobs(c.l);
  linkState(c.l).measurePending = false;
  ok(c, "OK cancelled");
}

void cmdAck(Cmd& c) {
  g_app.acknowledgeAlarm();
  ok(c, "OK alarm acknowledged");
}

void cmdTime(Cmd& c) {
  if (c.argc) {
    uint32_t t = 0;
    if (!parseU32(c.arg(0), t) || t < 1500000000u) { fail(c, "usage: time <unix seconds>"); return; }
    g_app.setTime(t);
  }
  if (c.bin) {
    JsonWriter& w = okJson(c);
    w.kv("time", g_app.nowUnix()).kvb("synced", g_state.timeSynced);
    sendJson(c, w);
  } else {
    TextLine t;
    t.s("time ").u(g_app.nowUnix()).s(g_state.timeSynced ? " (synced)" : " (not set)").nl();
    printLine(c.l, t.str());
  }
}

void setMode(Cmd& c, bool bin) {
  Link& l = c.l;
  cancelJobs(l);
  if (l.plotMode) linkStopStream(l);              // the plotter is a text-mode feature
  l.binary = bin;
  c.bin = bin;
  l.subs = bin ? SUBS_BIN_DEFAULT : SUBS_TEXT_DEFAULT;
  l.specSubs = 0;
  l.waveSubs = 0;
  l.wavePoints = WAVE_DEFAULT_POINTS;
  linkState(l).measurePending = false;
  if (bin) trySendHello(l);                        // the reply to "mode bin" is the HELLO frame
  else printLine(l, "OK text mode\n");
}

void cmdMode(Cmd& c) {
  const char* m = c.arg(0);
  if (sameWord(c.verb, "bin") || sameWord(m, "bin") || sameWord(m, "binary")) { setMode(c, true); return; }
  if (sameWord(c.verb, "text") || sameWord(m, "text")) { setMode(c, false); return; }
  if (!c.argc) {
    if (c.bin) {
      JsonWriter& w = okJson(c);
      w.kv("mode", "bin");
      sendJson(c, w);
    } else {
      ok(c, "mode text");
    }
    return;
  }
  fail(c, "usage: mode text|bin");
}

void cmdName(Cmd& c) {
  const SettingDef& d = settingDef(SID_BLE_NAME);
  if (c.argc) {
    char err[48];
    err[0] = '\0';
    if (!settingSetText(SID_BLE_NAME, c.restOf(0), err, sizeof err)) { fail(c, err[0] ? err : "invalid name"); return; }
    requestApplySettings();
    emitSettingsEvent(d.key, &c.l);
  }
  char raw[MM_NAME_LEN + 4];
  if (!settingGetRaw(SID_BLE_NAME, raw, sizeof raw)) raw[0] = '\0';
  if (c.bin) {
    JsonWriter& w = okJson(c);
    w.kv("name", raw[0] ? raw : g_app.bleName()).kv("current", g_app.bleName()).kvb("reboot", c.argc > 0);
    sendJson(c, w);
  } else {
    TextLine t;
    t.s("BLE name ").s(raw[0] ? raw : g_app.bleName());
    if (c.argc) t.s("  (reboot to apply)");
    t.nl();
    printLine(c.l, t.str());
  }
}

void cmdPower(Cmd& c) {
  uint8_t a = PA_REBOOT;
  const char* text = "rebooting...";
  if (sameWord(c.verb, "dfu")) { a = PA_DFU; text = "entering the bootloader..."; }
  else if (sameWord(c.verb, "sleep")) { a = PA_SLEEP; text = "going to sleep (press the encoder to wake)"; }
  ok(c, text);
  schedulePowerAction(a);                          // after the reply has left
}

void cmdStats(Cmd& c) {
  const LinkState& su = linkState(usbLink());
  const LinkState& sb = linkState(bleLink());
  if (c.bin) {
    JsonWriter& w = okJson(c);
    w.key("usb").beginObject().kvb("host", usbLink().connected()).kv("pending", (uint32_t)usbLink().txPending())
     .kv("dropped", su.framesDropped).kv("streamDropped", su.stream.dropped).endObject();
    w.key("ble").beginObject().kvb("ready", g_comms.bleReady()).kvb("connected", bleLink().connected())
     .kvb("subscribed", bleLink().subscribed()).kv("mtu", (uint32_t)bleLink().mtu()).kv("chunk", (uint32_t)bleLink().chunk())
     .kv("pending", (uint32_t)bleLink().txPending()).kv("dropped", sb.framesDropped)
     .kv("streamDropped", sb.stream.dropped).endObject();
    sendJson(c, w);
  } else {
    TextLine t;
    t.s("usb ").s(usbLink().connected() ? "host" : "-").s(" pending ").u((uint32_t)usbLink().txPending()).s(" dropped ").u(su.framesDropped)
     .s(" | ble ").s(bleLink().connected() ? "connected" : "-").s(" mtu ").u(bleLink().mtu())
     .s(" pending ").u((uint32_t)bleLink().txPending()).s(" dropped ").u(sb.framesDropped).nl();
    printLine(c.l, t.str());
  }
}

const CommandDef kCommands[] = {
  { "help",     cmdHelp,     "list commands" },
  { "info",     cmdInfo,     "device info" },
  { "version",  cmdVersion,  "firmware version" },
  { "status",   cmdStatus,   "one-line status" },
  { "schema",   cmdSchema,   "schema [from] - settings registry (JSON)" },
  { "get",      cmdGet,      "get <key> | get all [from]" },
  { "set",      cmdSet,      "set <key> <value>" },
  { "save",     cmdSave,     "save settings now" },
  { "defaults", cmdDefaults, "defaults [keepcal]" },
  { "profile",  cmdProfile,  "profile [1-4]" },
  { "measure",  cmdMeasure,  "one measurement (fft.avg captures averaged)" },
  { "monitor",  cmdMonitor,  "monitor on|off" },
  { "autodiag", cmdAutoDiag, "autodiag [status] | start [auto|profile] | stop - Automatic Diagnostic" },
  { "hold",     cmdHold,     "hold [on|off]" },
  { "sub",      cmdSub,      "sub live diag features events spec:<slot> wave:<src>[:<axis>] all none default" },
  { "unsub",    cmdSub,      "unsub <items>" },
  { "spec",     cmdSpec,     "spec <slot>" },
  { "wave",     cmdWave,     "wave <src> [axis] [points]" },
  { "stream",   cmdStream,   "stream <adxl|imu|pdm|xmic|all>[,...] [csv] | stream off" },
  { "plot",     cmdPlot,     "plot <adxl|imu|xmic|pdm|off> (Serial Plotter)" },
  { "log",      cmdLog,      "log count | get <from> <n> | clear | now" },
  { "baseline", cmdBaseline, "baseline learn [n] | clear | status" },
  { "bump",     cmdBump,     "bump [hits] - impact test" },
  { "cal",      cmdCal,      "cal list | start <type> | confirm [value] | cancel | status" },
  { "selftest", cmdSelftest, "hardware self-test" },
  { "cancel",   cmdCancel,   "abort the running task" },
  { "ack",      cmdAck,      "acknowledge the alarm" },
  { "time",     cmdTime,     "time <unix>" },
  { "mode",     cmdMode,     "mode text|bin (@text, @bin)" },
  { "name",     cmdName,     "name <text> - BLE name (reboot)" },
  { "reboot",   cmdPower,    "restart" },
  { "dfu",      cmdPower,    "reboot into the bootloader" },
  { "sleep",    cmdPower,    "deep sleep (encoder wakes)" },
  { "stats",    cmdStats,    "link statistics" },
};
const uint8_t kCommandCount = sizeof kCommands / sizeof kCommands[0];

void cmdHelp(Cmd& c) {
  if (c.bin) {
    JsonWriter& w = okJson(c);
    w.key("cmds").beginArray();
    for (uint8_t i = 0; i < kCommandCount; ++i) w.str(kCommands[i].name);
    w.endArray();
    sendJson(c, w);
    return;
  }
  printLine(c.l, MM_PRODUCT_NAME " commands (one per line, optional \"#<id> \" prefix):\n");
  for (uint8_t i = 0; i < kCommandCount; ++i) {
    TextLine t;
    t.s("  ").s(kCommands[i].name).pad(12).s(kCommands[i].usage).nl();
    printLine(c.l, t.str());
  }
}

} // namespace

// ============================================================= entry ======
void executeCommand(Link& link, char* line) {
  if (!line) return;
  char* p = line;
  while (*p == ' ') ++p;
  if (*p == '#') {                                 // "#<id> <command>"
    ++p;
    uint32_t id = 0;
    bool any = false;
    while (*p >= '0' && *p <= '9') { id = id * 10u + (uint32_t)(*p - '0'); any = true; ++p; if (id > 99999999u) break; }
    while (*p >= '0' && *p <= '9') ++p;
    if (any) link.requestId = (int32_t)id;
    while (*p == ' ') ++p;
  }
  // trim trailing blanks
  size_t n = strlen(p);
  while (n && p[n - 1] == ' ') p[--n] = '\0';
  if (!n) { link.requestId = -1; return; }

  char orig[MAX_LINE + 2];
  strncpy(orig, p, sizeof orig - 1);
  orig[sizeof orig - 1] = '\0';

  Cmd c(link);
  c.orig = orig;
  char* verb = p;
  char* q = p;
  while (*q && *q != ' ') ++q;
  if (*q) *q++ = '\0';
  lowerInPlace(verb);
  while (*q && c.argc < kMaxArgs) {
    while (*q == ' ') ++q;
    if (!*q) break;
    c.off[c.argc] = (uint8_t)(q - p);
    c.argv[c.argc++] = q;
    while (*q && *q != ' ') ++q;
    if (*q) *q++ = '\0';
  }

  // "@bin" / "@text" are aliases of "mode bin" / "mode text"; the reply
  // carries the word without '@' (what hosts match on).
  if (verb[0] == '@') ++verb;
  c.verb = verb;
  Handler fn = nullptr;
  for (uint8_t i = 0; i < kCommandCount; ++i) {
    if (strcmp(verb, kCommands[i].name) == 0) { fn = kCommands[i].fn; break; }
  }
  if (!fn && (strcmp(verb, "bin") == 0 || strcmp(verb, "text") == 0)) fn = cmdMode;
  if (!fn) {
    TextLine t;
    t.s("unknown command '").s(verb).s("' (try help)");
    fail(c, t.str());
  } else {
    fn(c);
  }
  link.requestId = -1;
}

} // namespace mm
