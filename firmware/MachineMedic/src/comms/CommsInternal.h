// =============================================================================
//  MachineMedic - CommsInternal.h  (private to src/comms)
//  Shared state and helpers of Comms.cpp, Payloads.cpp, Commands.cpp and
//  Links.cpp.  Nothing outside src/comms includes this file.
//
//  Per-link state that does not fit the public mm::Link (declared in
//  Comms.h) lives in LinkState: deferred publish jobs, the raw-stream
//  decimators (one per streamed sensor) and the text-mode "measure"
//  bookkeeping.
//
//  Deferred jobs.  Results are big (DIAG ~1-2 KB, FEATURES ~2.5 KB per
//  sensor, spectra up to 4 KB each, waveforms 2 KB per channel) while the BLE
//  TX ring is 6 KB and drains at only a few KB/s.  Instead of copying results
//  into queues, Comms remembers WHAT is still to be sent and generates each
//  frame only when there is room - straight from g_state / g_spectra, which
//  stay unchanged until the next analysis (publishResults() resets the jobs).
//  Waveforms are the exception: they are read from the Acquisition capture
//  buffers, which the next capture overwrites, so they are only sent while
//  that buffer is provably intact (see waveDataValid()).
//
//  Threading: everything here runs in the Arduino loop() thread (ArduinoBLE
//  event handlers are dispatched from BLE.poll(), Acquisition calls the
//  stream sink from service()), so no locking is needed.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <Arduino.h>
#include "Comms.h"
#include "JsonWriter.h"
#include "NumFormat.h"
#include "CommsConfig.h"
#include "../core/Types.h"

namespace mm {

// ------------------------------------------------------------ link state ---
enum : uint8_t { LINK_USB = 0, LINK_BLE = 1, LINK_COUNT = 2 };

static const uint8_t MAX_LINE = 190;           // docs/protocol.md 1: max command length

// Wave channel = bit index of Link::waveSubs: ADXL X,Y,Z, IMU X,Y,Z, PDM, XMIC
static const uint8_t WAVE_CHANNELS = 8;
static const uint16_t WAVE_DEFAULT_POINTS = 1024;

// Default subscriptions of a fresh session
static const uint32_t SUBS_TEXT_DEFAULT = SUB_DIAG | SUB_EVENTS | SUB_TEXTLOG;
static const uint32_t SUBS_BIN_DEFAULT = SUB_LIVE | SUB_DIAG | SUB_EVENTS;

enum StreamMode : uint8_t { SM_RAW = 0, SM_CSV = 1, SM_PLOT = 2 };

// Most sensors one link streams at once (HELLO "streamMax"): ADXL, IMU, PDM, XMIC.
static const uint8_t STREAM_MAX_SENSORS = 4;
static_assert(STREAM_MAX_SENSORS == SENSOR_XMIC + 1, "StreamState::sub is indexed by SensorId");

struct SensorStream {                // one streamed sensor of a link: decimator + RAW chunk
  uint8_t channels = 0;
  bool configured = false;           // decimator set up for fsIn/channels
  uint16_t decim = 1;                // output 1 sample per `decim` input frames
  uint16_t phase = 0;                // input frames accumulated in the current group
  uint16_t stageOff = 0;             // first int16 of this sensor's part of StreamState::stage
  uint16_t stageCap = 0;             // frames that part holds (= RAW chunk size)
  uint16_t stageFrames = 0;          // frames waiting in it
  float fsIn = 0.0f;                 // rate delivered by Acquisition
  float scale = 0.0f;                // units per count delivered by Acquisition
  float acc[3] = {0.0f, 0.0f, 0.0f}; // averaging decimator sums
  float mn = 0.0f, mx = 0.0f;        // audio plot envelope (min / max of the group)
  uint32_t chunkSeq = 0;             // RawHeader.seq of this sensor (gaps = dropped chunks)
  uint32_t stageStartMs = 0;
};

// Raw stream / plot / CSV of one link: any set of sensors (CSV and plot: one).
// The link's staging space is shared: each of the k streamed sensors gets
// stage/k int16 of it, so a sensor's chunk holds floor(stage / k / channels)
// frames (k = 1: the whole stage, as with a single sensor).
struct StreamState {
  uint8_t mask = 0;                  // sensorBit()s routed to this link (0 = none)
  uint8_t count = 0;                 // sensors in mask (k)
  uint8_t mode = SM_RAW;             // StreamMode
  bool seen = false;                 // Acquisition reported the stream running
  uint32_t startMs = 0;              // when this link asked for it (grace period)
  uint32_t dropped = 0;              // chunks / lines that did not fit the TX ring (all sensors)
  SensorStream sub[STREAM_MAX_SENSORS];   // by SensorId (ADXL, IMU, PDM, XMIC)
  int16_t stage[cc::USB_STAGE_SAMPLES];
};

struct WaveTask {                    // one waveform transfer in progress
  bool active = false;
  bool text = false;                 // text mode: values as text lines
  uint8_t channel = 0;
  uint8_t decim = 1;
  uint32_t captureId = 0;
  uint32_t total = 0;                // decimated samples in the whole waveform
  uint32_t next = 0;                 // next decimated sample to send
  float scale = 0.0f;                // physical units per transmitted count
};

struct LinkState {
  // deferred result publishing
  bool pendDiag = false;
  uint8_t pendFeat = 0;              // bit per SensorId (ADXL, IMU, PDM, XMIC)
  uint16_t pendSpec = 0;             // bit per SpecSlot
  uint8_t specSlot = 0xFF;           // spectrum currently being sent
  uint16_t specBin = 0;
  uint32_t specCid = 0;
  uint8_t pendWave = 0;              // wave channels to send now (capture buffer valid)
  uint8_t deferWave = 0;             // wave channels to send after the next analysis
  uint16_t wavePts[WAVE_CHANNELS] = {0};   // max points per channel (0 = full length)
  WaveTask wave;
  bool trendActive = false;
  bool trendText = false;
  uint16_t trendNext = 0, trendLeft = 0;
  // text mode
  bool measurePending = false;
  uint32_t measureStartMs = 0;
  // line assembly
  bool rxOverflow = false;           // discarding an over-long line
  bool lineTooLong = false;          // report it when its '\n' arrives
  // raw stream / plot
  StreamState stream;
  // statistics
  uint32_t framesDropped = 0;
};

uint8_t linkIndex(const Link& l);
LinkState& linkState(const Link& l);
Link* linkAt(uint8_t index);                 // nullptr if index invalid
bool isBle(const Link& l);
size_t linkPending(Link& l);                 // bytes queued, not yet sent
size_t linkCapacity(Link& l);

// true while a block capture or a raw stream runs: sensor FIFOs have
// deadlines, so comms must keep every poll short.
bool realtime();

// Called by the transports when a host session starts or ends (USB DTR edge,
// BLE connect/disconnect): back to text mode, default text subscriptions,
// no jobs, no stream for this link.
void commsSessionReset(Link& l);

// Room checks (all sizes are complete frame sizes incl. the 8 framing bytes)
bool roomForBulk(Link& l, size_t frameBytes);       // deferred result data
bool roomForStream(Link& l, size_t frameBytes);     // raw stream chunks

// --------------------------------------------------------------- scratch ---
// One 4 KB build buffer shared by all JSON / payload builders.  Single
// threaded: a builder fills it and sends it before anything else runs.
char* scratch();
JsonWriter& scratchJson();                   // reset writer over scratch()

// ------------------------------------------------------------- name tables --
const char* sensorKey(uint8_t sensor);       // "adxl","imu","pdm","xmic","env","batt"
const char* sensorKeys(uint8_t mask, char* out, size_t n);   // sensorBit() mask -> "adxl+imu" (out)
int parseSensor(const char* s);              // -1 if unknown (only adxl/imu/pdm/xmic)
const char* slotKey(uint8_t slot);           // "adxl_x" ... "xmic_env"
int parseSlot(const char* s);                // name or number, -1 if unknown
const char* axisKey(uint8_t axis);           // "x","y","z", nullptr for none
int parseAxis(const char* s);                // -1 if unknown
const char* severityKey(uint8_t sev);        // "info","watch","warning","alarm"
const char* speedSourceKey(uint8_t src);     // "none","manual","auto","acoustic"
uint8_t waveChannel(uint8_t source, uint8_t axis);   // 0xFF if invalid
void waveChannelInfo(uint8_t ch, uint8_t& source, uint8_t& axis);
uint8_t sensorChannels(uint8_t sensor);      // 3 for accelerometers, 1 for mics
bool sameWord(const char* a, const char* b); // ASCII case-insensitive equality

// ---------------------------------------------------- payload builders -----
//  (Payloads.cpp)  All return false when the document did not fit.
bool buildHello(JsonWriter& w, Link& l);
bool buildDiag(JsonWriter& w, uint8_t maxFindings, bool withAdvice);
bool buildFeatures(JsonWriter& w, uint8_t sensor);   // ADXL/IMU vibration, PDM/XMIC acoustic
bool resultValid(uint8_t sensor);                    // g_state has a valid result for sensor
uint32_t resultCaptureId(uint8_t sensor);
const VibrationResult* primaryVibration();           // ADXL if valid, else IMU, else nullptr
void fillLive(proto::LivePacket& p);

// Send helpers: false = no room right now (the caller keeps the job and
// retries later).  A document that cannot be built at all is dropped and
// counts as sent (true), so a job can never block its link forever.
bool sendJsonFrame(Link& l, uint8_t type, const JsonWriter& w);
bool trySendHello(Link& l);
bool trySendDiag(Link& l);
bool trySendFeatures(Link& l, uint8_t sensor);

// Text-mode output (Payloads.cpp)
void printInfoText(Link& l);
void printStatusText(Link& l);
void printResultText(Link& l, uint32_t elapsedMs);  // "done (1.3 s)  vel ..." + findings
void printSummaryText(Link& l);                     // one line per analysis (sub diag)
void printEventText(Link& l, const char* json);     // short line for an EVENT

// Tiny JSON field readers for the event texts (flat objects only).
bool jsonGetStr(const char* json, const char* key, char* out, size_t n);
bool jsonGetNum(const char* json, const char* key, float& out);
bool jsonGetBool(const char* json, const char* key, bool& out);

// ------------------------------------------------------------- jobs --------
//  (Comms.cpp)
void pumpJobs(Link& l, uint8_t maxFrames, uint32_t budgetUs);
bool waveDataValid(uint32_t captureId);
bool queueSpectrum(Link& l, uint8_t slot);               // false: slot has no data
// 1 = queued now, 2 = deferred until after the next analysis, 0 = no data
uint8_t queueWave(Link& l, uint8_t channel, uint16_t maxPoints);
uint16_t queueTrend(Link& l, uint16_t from, uint16_t count);   // records that will be sent
void cancelJobs(Link& l);
bool waveAvailable(uint8_t channel);         // channel present in the last capture

// ------------------------------------------------------- raw streaming -----
// Starts the acquisition stream of the sensors in `mask` (sensorBit()s, if it
// is not running yet) and routes them to l.  A link joins a stream that
// another link runs only with the identical set of sensors.
bool linkStartStream(Link& l, uint8_t mask, uint8_t mode, char* err, size_t errLen);
void linkStopStream(Link& l);
bool anyLinkStreaming();
// Rate of `sensor` in the stream of link l: what Acquisition delivers (fsIn)
// and the averaging factor of this link (the output rate is fsIn / decim).
void linkStreamRate(const Link& l, uint8_t sensor, float& fsIn, uint16_t& decim);

// ------------------------------------------- deferred actions (Comms.cpp) --
enum PowerAction : uint8_t { PA_NONE = 0, PA_REBOOT, PA_DFU, PA_SLEEP };
void schedulePowerAction(uint8_t action);
// Flash writes stall the CPU (page erase ~85 ms): run them now when no
// capture is running, otherwise right after the next analysis.
bool runOrDeferSave(bool& deferred);         // false = storage error
bool runOrDeferLogClear(bool& deferred);
void requestApplySettings(uint16_t extraFlags = 0);  // apply SF_APPLY_* flags when no capture runs
// {"t":"event","ev":"settings","keys":[key]} to every link except `origin`
// (the link that made the change already has the new value in its reply).
void emitSettingsEvent(const char* key, const Link* origin = nullptr);

// --------------------------------------------------------- text helper -----
// Fixed-size line builder (no heap, no printf for floats).
class TextLine {
public:
  TextLine() { b_[0] = '\0'; }
  TextLine& s(const char* t) {
    if (!t) return *this;
    while (*t && n_ + 1 < sizeof(b_)) b_[n_++] = *t++;
    b_[n_] = '\0';
    return *this;
  }
  TextLine& c(char ch) {
    if (n_ + 1 < sizeof(b_)) { b_[n_++] = ch; b_[n_] = '\0'; }
    return *this;
  }
  // fixed decimals (not trimmed) - NaN/Inf print `nanText`
  TextLine& f(float v, uint8_t dec, const char* nanText = "-") {
    char t[24];
    if (fmt::fmtFloat(t, sizeof t, v, dec, false) == 0) return s(nanText);
    return s(t);
  }
  // compact (trailing zeros trimmed)
  TextLine& g(float v, uint8_t dec, const char* nanText = "-") {
    char t[24];
    if (fmt::fmtFloat(t, sizeof t, v, dec, true) == 0) return s(nanText);
    return s(t);
  }
  TextLine& i(int32_t v) { char t[12]; fmt::fmtI32(t, sizeof t, v); return s(t); }
  TextLine& u(uint32_t v) { char t[12]; fmt::fmtU32(t, sizeof t, v); return s(t); }
  TextLine& pad(size_t col) { while (n_ < col && n_ + 1 < sizeof(b_)) b_[n_++] = ' '; b_[n_] = '\0'; return *this; }
  TextLine& nl() { return c('\n'); }
  const char* str() const { return b_; }
  size_t len() const { return n_; }
  void clear() { n_ = 0; b_[0] = '\0'; }
private:
  char b_[200];
  size_t n_ = 0;
};

// Text output that is all-or-nothing (a line is never cut in half).
bool printLine(Link& l, const char* text);

// Velocity / temperature in the user's display units (Settings units.*)
// for text-mode output.
float velDisplay(float mmS);
const char* velUnit();
float tempDisplay(float c);
const char* tempUnit();

} // namespace mm
