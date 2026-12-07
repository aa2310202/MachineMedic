// SPDX-License-Identifier: MIT
// =============================================================================
//  MachineMedic - Storage.cpp
//  Internal-flash persistence through mbed::FlashIAP (layout in Storage.h).
//
//  Rules every function here follows
//   * Only MM_FLASH_REGION_START .. +MM_FLASH_REGION_SIZE is ever programmed
//     or erased, and only after begin() proved that the region lies above the
//     program image, below a relocated bootloader (UICR) and inside flash.
//   * NOR flash: an erase sets a 4 KB page to 0xFF, programming can only clear
//     bits, in 4-byte words, at most twice per word between erases.  Nothing
//     is programmed unless the target bytes still read 0xFF (the one exception
//     is the deliberate second write that invalidates a baseline record).
//   * Every record carries a CRC-32 and is ignored when it does not match, so
//     a power loss in the middle of a write can lose at most that one write.
//
//  Settings (pages 0 and 1).  Each bank holds floor(4096 / sizeof(Settings))
//  slots that are filled in order.  A save appends to the bank holding the
//  newest valid record; only when that bank is full is the OTHER (older) bank
//  erased and written - so the newest valid record is never erased, and most
//  saves cost a few ms of programming instead of an 85 ms page erase.
//  The newest record is the valid one with the highest Settings::seq.
//  Records of the version 1-2 layout (firmware 1.0.0 - 1.3.1, a 616-byte
//  prefix of today's struct) sit in slots of THEIR size: every bank is
//  scanned with both slot sizes, and settingsRecordAdopt() turns an old
//  record into the current layout (SettingsRecord.cpp).  A save never
//  appends behind an old record - it starts over in the other bank - so a
//  bank never mixes the two slot sizes, and the old records stay readable
//  until that bank is erased by a later save.
//
//  Baselines / bump results (pages 2 and 3).  One record per profile slot:
//  {magic, length, version, CRC32} + payload.  A slot that is still erased is
//  programmed directly; otherwise the page is repacked (other profiles copied
//  to the stack, page erased, all written back).  A power loss during a repack
//  can lose the other profiles' records of that page - acceptable for data the
//  user re-learns in minutes, and it keeps the code small.
//
//  Trend log (pages 4..15).  A ring of 12 pages x 128 records without page
//  headers, so the full 1536 records fit.  The page order is recovered at boot
//  from a lap bit in LogRecord::flags bit 7: it flips every time the ring
//  wraps to page 0, so the pages of the current lap form the prefix 0..head
//  with one value and every older page carries the other value.  Within the
//  head page the fill level is found by binary search (records are written in
//  order), so the boot scan reads ~20 records instead of 1536.
//  A record is written in three steps: (1) the word holding flags, with the
//  lap bit and an "uncommitted" bit 6 still 1; (2) the other 28 bytes;
//  (3) that word again with bit 6 cleared (its second write).  Whatever a
//  power loss interrupts, a slot that is in use carries the right lap bit,
//  and a torn record is recognisable: logRead() returns false for it.
//  flags bits 6 and 7 are therefore reserved for Storage; logRead clears them.
// =============================================================================
#include "Storage.h"

#include <Arduino.h>
#include <string.h>

#include "mbed.h"                    // mbed::FlashIAP, FLASHIAP_APP_ROM_END_ADDR
#include "CorePrivate.h"
#include "../config/Limits.h"
#include "../config/Version.h"
#include "../analysis/Baseline.h"    // sizeof(BaselineModel)

namespace mm {
namespace storage {
namespace {

// ------------------------------------------------------------------ layout --
constexpr uint32_t kBase        = MM_FLASH_REGION_START;
constexpr uint32_t kSize        = MM_FLASH_REGION_SIZE;
constexpr uint32_t kEnd         = kBase + kSize;
constexpr uint32_t kPage        = MM_FLASH_PAGE;
constexpr uint32_t kPageCount   = kSize / kPage;
constexpr uint32_t kBankAddr[2] = {kBase + 0 * kPage, kBase + 1 * kPage};
constexpr uint32_t kBaselinePage = kBase + 2 * kPage;
constexpr uint32_t kBumpPage    = kBase + 3 * kPage;
constexpr uint32_t kLogFirst    = 4;                              // first log page index
constexpr uint8_t  kLogPages    = static_cast<uint8_t>(kPageCount - kLogFirst);
constexpr uint16_t kLogPerPage  = static_cast<uint16_t>(kPage / sizeof(LogRecord));
constexpr uint32_t kBaselineSlot = 1024;
constexpr uint32_t kBumpSlot    = 256;
constexpr uint32_t kSettingsSlot = sizeof(Settings);
constexpr uint32_t kSettingsSlots = kPage / kSettingsSlot;
constexpr uint32_t kLegacySlot  = MM_SETTINGS_V2_SIZE;           // records of settings versions 1-2
constexpr uint32_t kLegacySlots = kPage / kLegacySlot;
constexpr uint8_t  kLapBit      = 0x80;                           // LogRecord::flags bit 7
constexpr uint8_t  kOpenBit     = 0x40;                           // bit 6: 1 = not committed
constexpr uint8_t  kStorageBits = kLapBit | kOpenBit;
constexpr uint32_t kFlagsWordOff = offsetof(LogRecord, profile);  // word holding profile..level
static_assert(kFlagsWordOff == 4 && offsetof(LogRecord, flags) == 6 &&
              offsetof(LogRecord, velRms_x100) == 8, "LogRecord word layout");

struct BlobHeader {
  uint32_t magic;
  uint16_t len;                // payload bytes
  uint16_t version;
  uint32_t crc;                // CRC32 of the payload
};
template <typename T> struct Blob {
  BlobHeader h;
  T v;
};
constexpr uint16_t kBlobVersion  = 1;
constexpr uint32_t kBaselineMagic = 0x4C424D4DUL;               // "MMBL"
constexpr uint32_t kBumpMagic     = 0x55424D4DUL;               // "MMBU"

static_assert(kSize % kPage == 0 && kPageCount == 16, "Storage.h documents a 16-page layout");
static_assert(kBase % kPage == 0, "region must start on a page boundary");
static_assert(kPage % sizeof(LogRecord) == 0 && kLogPerPage == 128, "128 log records per page");
static_assert(sizeof(Settings) % 4 == 0 && kLegacySlot % 4 == 0, "Settings must be a whole number of flash words");
static_assert(kSettingsSlots >= 2 && kLegacySlots >= 2, "need at least two settings slots per bank");
static_assert(sizeof(BlobHeader) == 12, "BlobHeader layout");
static_assert(sizeof(BaselineModel) % 4 == 0 && sizeof(BumpResult) % 4 == 0, "word-sized payloads");
static_assert(sizeof(Blob<BaselineModel>) <= kBaselineSlot, "baseline record exceeds its slot");
static_assert(sizeof(Blob<BumpResult>) <= kBumpSlot, "bump record exceeds its slot");
static_assert(MM_MAX_PROFILES * kBaselineSlot <= kPage && MM_MAX_PROFILES * kBumpSlot <= kPage, "slots per page");

// ------------------------------------------------------------------- state --
mbed::FlashIAP s_flash;
bool s_inited = false;          // FlashIAP::init() done (it allocates, so only once)
bool s_ok = false;              // region validated -> flash persistence active

struct SettingsRef {
  bool valid;                   // a valid record exists
  bool legacy;                  // ... of the version 1-2 layout (kLegacySlot slots)
  uint8_t bank, slot;
  uint32_t seq;
};
SettingsRef s_newest = {false, false, 0, 0, 0};
bool s_settingsScanned = false;

struct LogState {
  uint8_t head;                 // page being written
  uint8_t oldest;               // page holding the oldest record
  uint16_t headCount;           // records in the head page
  bool lap;                     // lap bit written into the current lap's records
};
LogState s_log = {0, 0, 0, false};

// ------------------------------------------------------------ flash access --
bool inRegion(uint32_t addr, uint32_t len) {
  return addr >= kBase && len <= kSize && addr - kBase <= kSize - len;
}

bool flashRead(uint32_t addr, void* buf, uint32_t len) {
  if (!s_ok || !inRegion(addr, len)) return false;
  return s_flash.read(buf, addr, len) == 0;
}

bool flashProgram(uint32_t addr, const void* buf, uint32_t len) {
  if (!s_ok || !inRegion(addr, len) || (addr & 3u) || (len & 3u)) return false;
  return s_flash.program(buf, addr, len) == 0;
}

bool flashErasePage(uint32_t addr) {
  if (!s_ok || !inRegion(addr, kPage) || ((addr - kBase) % kPage) != 0) return false;
  return s_flash.erase(addr, kPage) == 0;
}

bool allErased(const void* p, uint32_t len) {
  const uint8_t* b = static_cast<const uint8_t*>(p);
  for (uint32_t i = 0; i < len; ++i) {
    if (b[i] != 0xFF) return false;
  }
  return true;
}

// true if every byte in [addr, addr+len) still reads 0xFF (erased).
bool isErased(uint32_t addr, uint32_t len) {
  uint32_t chunk[16];
  while (len) {
    const uint32_t n = len < sizeof chunk ? len : static_cast<uint32_t>(sizeof chunk);
    if (!flashRead(addr, chunk, n) || !allErased(chunk, n)) return false;
    addr += n;
    len -= n;
  }
  return true;
}

// Erase a page unless it is already blank (saves an 85 ms stall and a cycle).
bool ensureErased(uint32_t pageAddr) {
  return isErased(pageAddr, kPage) || flashErasePage(pageAddr);
}

// CRC32 of flash contents, streamed (no RAM copy of the record needed).
bool flashCrc(uint32_t addr, uint32_t len, uint32_t& crc) {
  uint32_t chunk[16];
  crc = 0;
  while (len) {
    const uint32_t n = len < sizeof chunk ? len : static_cast<uint32_t>(sizeof chunk);
    if (!flashRead(addr, chunk, n)) return false;
    crc = core::crc32(chunk, n, crc);
    addr += n;
    len -= n;
  }
  return true;
}

// -------------------------------------------------------------- settings --
// Slot size of a layout: the current one, or that of settings versions 1-2.
inline uint32_t slotBytes(bool legacy) { return legacy ? kLegacySlot : kSettingsSlot; }
inline uint32_t slotsPerBank(bool legacy) { return legacy ? kLegacySlots : kSettingsSlots; }
uint32_t settingsSlotAddr(uint8_t bank, uint32_t slot, bool legacy) {
  return kBankAddr[bank] + slot * slotBytes(legacy);
}

enum SlotState { SLOT_ERASED, SLOT_INVALID, SLOT_VALID };

// Classifies a settings slot of one layout without copying it to RAM; seq of
// a valid one.  A record of the other layout is INVALID here (wrong size).
SlotState checkSettingsSlot(uint8_t bank, uint32_t slot, bool legacy, uint32_t& seq) {
  const uint32_t addr = settingsSlotAddr(bank, slot, legacy);
  const uint32_t bytes = slotBytes(legacy);
  struct { uint32_t magic; uint16_t version, size; uint32_t seq; } head;
  static_assert(sizeof(head) == offsetof(Settings, seq) + sizeof(uint32_t), "Settings header layout");
  if (!flashRead(addr, &head, sizeof head)) return SLOT_INVALID;
  if (allErased(&head, sizeof head)) {
    return isErased(addr, bytes) ? SLOT_ERASED : SLOT_INVALID;
  }
  // Older versions are kept: SettingsRecord.cpp adopts their layout, App
  // migrates their meaning after loading.
  const bool versionOk = legacy ? (head.version >= MM_SETTINGS_MIN_VERSION && head.version < MM_SETTINGS_V3_VERSION)
                                : (head.version >= MM_SETTINGS_V3_VERSION && head.version <= MM_SETTINGS_VERSION);
  if (head.magic != core::SETTINGS_MAGIC || !versionOk || head.size != bytes) return SLOT_INVALID;
  uint32_t crc = 0, stored = 0;
  const uint32_t body = bytes - sizeof(uint32_t);                  // the crc is the last word
  if (!flashCrc(addr, body, crc) || !flashRead(addr + body, &stored, sizeof stored) || crc != stored) {
    return SLOT_INVALID;
  }
  seq = head.seq;
  return SLOT_VALID;
}

void scanSettings() {
  s_newest.valid = false;
  for (uint8_t bank = 0; bank < 2; ++bank) {
    for (int layout = 0; layout < 2; ++layout) {   // current layout, then the version 1-2 one
      const bool legacy = layout == 1;
      for (uint32_t slot = 0; slot < slotsPerBank(legacy); ++slot) {
        uint32_t seq = 0;
        const SlotState st = checkSettingsSlot(bank, slot, legacy, seq);
        if (st == SLOT_ERASED) break;          // slots are filled in order
        if (st == SLOT_VALID && (!s_newest.valid || seq > s_newest.seq)) {
          s_newest.valid = true;
          s_newest.legacy = legacy;
          s_newest.bank = bank;
          s_newest.slot = static_cast<uint8_t>(slot);
          s_newest.seq = seq;
        }
      }
    }
  }
  s_settingsScanned = true;
}

bool writeSettingsAt(uint8_t bank, uint32_t slot, const Settings& s) {
  uint32_t seq = 0;
  return flashProgram(settingsSlotAddr(bank, slot, false), &s, sizeof(Settings)) &&
         checkSettingsSlot(bank, slot, false, seq) == SLOT_VALID && seq == s.seq;
}

// ------------------------------------------------------------------ blobs --
struct BlobPage {
  uint32_t page;
  uint32_t slotSize;
  uint32_t magic;
};
constexpr BlobPage kBaselineBlobs = {kBaselinePage, kBaselineSlot, kBaselineMagic};
constexpr BlobPage kBumpBlobs     = {kBumpPage, kBumpSlot, kBumpMagic};

uint32_t blobAddr(const BlobPage& bp, uint8_t profile) { return bp.page + profile * bp.slotSize; }

bool blobValid(const BlobPage& bp, uint8_t profile, uint16_t len) {
  const uint32_t addr = blobAddr(bp, profile);
  BlobHeader h;
  if (!flashRead(addr, &h, sizeof h)) return false;
  if (h.magic != bp.magic || h.version != kBlobVersion || h.len != len) return false;
  uint32_t crc = 0;
  return flashCrc(addr + sizeof h, len, crc) && crc == h.crc;
}

template <typename T>
bool blobLoad(const BlobPage& bp, uint8_t profile, T& out) {
  if (!s_ok || profile >= MM_MAX_PROFILES) return false;
  if (!blobValid(bp, profile, sizeof(T))) return false;
  return flashRead(blobAddr(bp, profile) + sizeof(BlobHeader), &out, sizeof(T));
}

template <typename T>
bool blobSave(const BlobPage& bp, uint8_t profile, const T& v) {
  if (!s_ok || profile >= MM_MAX_PROFILES) return false;
  Blob<T> rec;
  rec.h.magic = bp.magic;
  rec.h.len = static_cast<uint16_t>(sizeof(T));
  rec.h.version = kBlobVersion;
  rec.h.crc = core::crc32(&v, sizeof(T));
  rec.v = v;
  const uint32_t addr = blobAddr(bp, profile);
  if (isErased(addr, sizeof rec)) {
    return flashProgram(addr, &rec, sizeof rec) && blobValid(bp, profile, sizeof(T));
  }
  // Repack: keep the other profiles' valid records, erase, write all back.
  Blob<T> keep[MM_MAX_PROFILES];
  bool has[MM_MAX_PROFILES] = {};
  for (uint8_t p = 0; p < MM_MAX_PROFILES; ++p) {
    if (p == profile || !blobValid(bp, p, sizeof(T))) continue;
    has[p] = flashRead(blobAddr(bp, p), &keep[p], sizeof keep[p]);
  }
  if (!flashErasePage(bp.page)) return false;
  bool ok = true;
  for (uint8_t p = 0; p < MM_MAX_PROFILES; ++p) {
    if (has[p]) ok = flashProgram(blobAddr(bp, p), &keep[p], sizeof keep[p]) && ok;
  }
  return flashProgram(addr, &rec, sizeof rec) && blobValid(bp, profile, sizeof(T)) && ok;
}

// --------------------------------------------------------------- trend log --
uint32_t logPageAddr(uint8_t page) { return kBase + (kLogFirst + page) * kPage; }
uint32_t logSlotAddr(uint8_t page, uint16_t slot) {
  return logPageAddr(page) + static_cast<uint32_t>(slot) * sizeof(LogRecord);
}

// A slot is in use as soon as any byte is programmed (torn records included,
// so the binary search below stays monotonic and nothing is written over them).
bool logSlotUsed(uint8_t page, uint16_t slot) {
  LogRecord r;
  if (!flashRead(logSlotAddr(page, slot), &r, sizeof r)) return true;
  return !allErased(&r, sizeof r);
}

enum PageState : uint8_t { PAGE_EMPTY = 0, PAGE_LAP0 = 1, PAGE_LAP1 = 2 };

PageState logPageState(uint8_t page) {
  LogRecord r;
  if (!flashRead(logSlotAddr(page, 0), &r, sizeof r) || allErased(&r, sizeof r)) return PAGE_EMPTY;
  return (r.flags & kLapBit) ? PAGE_LAP1 : PAGE_LAP0;
}

uint16_t logPageFill(uint8_t page) {
  uint16_t lo = 0, hi = kLogPerPage;           // slots < lo used, slots >= hi free
  while (lo < hi) {
    const uint16_t mid = static_cast<uint16_t>((lo + hi) / 2);
    if (logSlotUsed(page, mid)) lo = static_cast<uint16_t>(mid + 1);
    else hi = mid;
  }
  return lo;
}

// Rebuilds head / oldest / lap from flash (see the file header).
void logScan() {
  s_log = {0, 0, 0, false};
  PageState st[kLogPages];
  bool any = false;
  for (uint8_t i = 0; i < kLogPages; ++i) {
    st[i] = logPageState(i);
    any = any || st[i] != PAGE_EMPTY;
  }
  if (!any) return;                            // empty log
  if (st[0] == PAGE_EMPTY) {
    // Page 0 blank but data elsewhere: a wrap was interrupted right after
    // page 0 was erased.  Page 0 is the (empty) head; the oldest data follows.
    uint8_t first = 1;
    while (st[first] == PAGE_EMPTY) ++first;
    s_log.head = 0;
    s_log.oldest = first;
    s_log.lap = st[first] != PAGE_LAP1;        // new lap: the other bit value
    return;
  }
  const PageState cur = st[0];
  uint8_t h = 0;
  while (h + 1 < kLogPages && st[h + 1] == cur) ++h;
  s_log.head = h;
  s_log.lap = cur == PAGE_LAP1;
  for (uint8_t j = static_cast<uint8_t>(h + 1); j < kLogPages; ++j) {
    if (st[j] != PAGE_EMPTY) {                 // previous lap continues here
      s_log.oldest = j;
      break;
    }
  }
  s_log.headCount = logPageFill(h);
}

uint16_t logCountNow() {
  const uint16_t fullPages = static_cast<uint16_t>((s_log.head + kLogPages - s_log.oldest) % kLogPages);
  return static_cast<uint16_t>(fullPages * kLogPerPage + s_log.headCount);
}

// Moves the head to the next page, erasing it (it holds the oldest records
// once the ring has wrapped).
bool logAdvance() {
  const uint8_t next = static_cast<uint8_t>((s_log.head + 1) % kLogPages);
  if (!ensureErased(logPageAddr(next))) return false;
  if (next == s_log.oldest && logCountNow() > 0) {
    s_log.oldest = static_cast<uint8_t>((next + 1) % kLogPages);
  }
  if (next == 0) s_log.lap = !s_log.lap;
  s_log.head = next;
  s_log.headCount = 0;
  return true;
}

} // namespace

// ================================================================ lifecycle ==
bool begin() {
  if (s_inited) {                    // called again: just re-read the state
    if (s_ok) {
      s_settingsScanned = false;
      logScan();
    }
    return s_ok;
  }
  s_inited = true;
  s_ok = false;
  if (s_flash.init() != 0) return false;

  const uint32_t flashStart = s_flash.get_flash_start();
  const uint32_t flashEnd = flashStart + s_flash.get_flash_size();
  const uint32_t unit = s_flash.get_page_size();               // program unit (4 on nRF52)
  bool ok = kBase >= flashStart && kEnd <= flashEnd;
  ok = ok && s_flash.get_sector_size(kBase) == kPage && s_flash.get_sector_size(kEnd - 1) == kPage;
  ok = ok && unit != 0 && unit <= 4 && (4 % unit) == 0;
  ok = ok && s_flash.get_erase_value() == 0xFF;
  // The sketch image must end below the region (nothing stops the linker from
  // placing code there: FLASH is 0x10000..0x100000).
  ok = ok && programEnd() <= kBase;
  // A bootloader relocated to the top of flash (e.g. by the core's
  // Nano33_updateBLandSoftDevice example: UICR.NRFFW[0] = 0xE0000) owns
  // [NRFFW[0], end of flash); NRFFW[1] is its MBR parameter page.  The stock
  // bootloader lives at 0 and leaves both registers erased.
  const uint32_t blAddr = NRF_UICR->NRFFW[0];
  if (blAddr != 0xFFFFFFFFUL && blAddr > flashStart && blAddr < kEnd) ok = false;
  const uint32_t mbrParams = NRF_UICR->NRFFW[1];
  if (mbrParams != 0xFFFFFFFFUL && mbrParams >= kBase && mbrParams < kEnd) ok = false;
  if (!ok) return false;

  s_ok = true;
  s_settingsScanned = false;
  logScan();
  return true;
}

bool available() { return s_ok; }

uint32_t programEnd() { return static_cast<uint32_t>(FLASHIAP_APP_ROM_END_ADDR); }

// ================================================================= settings ==
bool loadSettings(Settings& out) {
  if (!s_ok) return false;
  scanSettings();
  if (!s_newest.valid) return false;
  Settings tmp;
  const uint32_t bytes = slotBytes(s_newest.legacy);               // <= sizeof(Settings)
  if (!flashRead(settingsSlotAddr(s_newest.bank, s_newest.slot, s_newest.legacy), &tmp, bytes)) return false;
  // Checks the record again (changed under us: treat as missing) and turns a
  // version 1-2 record into the current layout; App migrates its meaning.
  if (!settingsRecordAdopt(tmp, bytes)) return false;
  out = tmp;
  return true;
}

bool saveSettings(Settings& s) {
  if (!s_ok) return false;
  if (!s_settingsScanned) scanSettings();
  s.magic = core::SETTINGS_MAGIC;
  s.version = MM_SETTINGS_VERSION;
  s.size = static_cast<uint16_t>(sizeof(Settings));
  // Strictly newer than anything in flash, whatever the caller's seq says
  // (e.g. after settingsLoadDefaults()).
  s.seq = (s_newest.valid && s_newest.seq >= s.seq ? s_newest.seq : s.seq) + 1u;
  s.crc = settingsCrc(s);

  // 1) append behind the newest record if its bank has a blank slot left
  //    (not behind a version 1-2 record: its bank keeps the old slot size)
  if (s_newest.valid && !s_newest.legacy && s_newest.slot + 1u < kSettingsSlots) {
    const uint32_t slot = s_newest.slot + 1u;
    if (isErased(settingsSlotAddr(s_newest.bank, slot, false), kSettingsSlot) &&
        writeSettingsAt(s_newest.bank, slot, s)) {
      s_newest.slot = static_cast<uint8_t>(slot);
      s_newest.seq = s.seq;
      return true;
    }
  }
  // 2) otherwise start over in the other bank (never the newest record's
  //    bank).  One retry covers a word that failed to program.
  const uint8_t bank = s_newest.valid ? static_cast<uint8_t>(1u - s_newest.bank) : 0;
  for (int attempt = 0; attempt < 2; ++attempt) {
    if (attempt > 0 && !flashErasePage(kBankAddr[bank])) return false;
    if (attempt == 0 && !ensureErased(kBankAddr[bank])) continue;
    if (writeSettingsAt(bank, 0, s)) {
      s_newest.valid = true;
      s_newest.legacy = false;
      s_newest.bank = bank;
      s_newest.slot = 0;
      s_newest.seq = s.seq;
      return true;
    }
  }
  return false;
}

// ===================================================== baselines and bumps ==
bool loadBaseline(uint8_t profile, BaselineModel& out) { return blobLoad(kBaselineBlobs, profile, out); }
bool saveBaseline(uint8_t profile, const BaselineModel& m) { return blobSave(kBaselineBlobs, profile, m); }

// Invalidates the record by programming its magic word to 0 (the second and
// last write that word gets before the next erase) - no page erase needed.
bool clearBaseline(uint8_t profile) {
  if (!s_ok || profile >= MM_MAX_PROFILES) return false;
  const uint32_t addr = blobAddr(kBaselineBlobs, profile);
  uint32_t magic = 0;
  if (!flashRead(addr, &magic, sizeof magic)) return false;
  if (magic != kBaselineMagic) return true;            // nothing stored
  const uint32_t zero = 0;
  return flashProgram(addr, &zero, sizeof zero) && !blobValid(kBaselineBlobs, profile, sizeof(BaselineModel));
}

bool loadBump(uint8_t profile, BumpResult& out) { return blobLoad(kBumpBlobs, profile, out); }
bool saveBump(uint8_t profile, const BumpResult& r) { return blobSave(kBumpBlobs, profile, r); }

// ================================================================ trend log ==
bool logAppend(const LogRecord& r) {
  if (!s_ok) return false;
  if (s_log.headCount >= kLogPerPage && !logAdvance()) return false;
  // An empty head page may be left half-erased by a power loss during its
  // erase (its first slot then looks blank while old records remain further
  // on): make sure it is blank before its first record.
  if (s_log.headCount == 0 && !ensureErased(logPageAddr(s_log.head))) return false;
  // Never program over bytes that are not blank (flash corruption): give up
  // on the rest of that page instead.
  if (!isErased(logSlotAddr(s_log.head, s_log.headCount), sizeof(LogRecord))) {
    s_log.headCount = kLogPerPage;
    if (!logAdvance()) return false;
  }
  LogRecord rec = r;
  rec.profile = r.profile < MM_MAX_PROFILES ? r.profile : 0;   // also keeps the record != all 0xFF
  rec.flags = static_cast<uint8_t>((r.flags & ~kStorageBits) | (s_log.lap ? kLapBit : 0) | kOpenBit);
  const uint32_t addr = logSlotAddr(s_log.head, s_log.headCount);
  const uint8_t* raw = reinterpret_cast<const uint8_t*>(&rec);
  uint32_t flagsWord;
  memcpy(&flagsWord, raw + kFlagsWordOff, sizeof flagsWord);
  // The slot counts as used from the first step on, whatever happens next.
  ++s_log.headCount;
  if (!flashProgram(addr + kFlagsWordOff, &flagsWord, sizeof flagsWord)) return false;   // 1: lap bit
  if (!flashProgram(addr, raw, kFlagsWordOff) ||                                         // 2: data
      !flashProgram(addr + kFlagsWordOff + 4, raw + kFlagsWordOff + 4,
                    sizeof rec - kFlagsWordOff - 4)) {
    return false;
  }
  rec.flags = static_cast<uint8_t>(rec.flags & ~kOpenBit);                               // 3: commit
  memcpy(&flagsWord, raw + kFlagsWordOff, sizeof flagsWord);
  return flashProgram(addr + kFlagsWordOff, &flagsWord, sizeof flagsWord);
}

uint16_t logCount() { return s_ok ? logCountNow() : 0; }

uint16_t logCapacity() { return static_cast<uint16_t>(kLogPages * kLogPerPage); }

bool logRead(uint16_t index, LogRecord& out) {
  if (!s_ok || index >= logCountNow()) return false;
  const uint8_t page = static_cast<uint8_t>((s_log.oldest + index / kLogPerPage) % kLogPages);
  const uint16_t slot = static_cast<uint16_t>(index % kLogPerPage);
  LogRecord r;
  if (!flashRead(logSlotAddr(page, slot), &r, sizeof r) || allErased(&r, sizeof r)) return false;
  if (r.flags & kOpenBit) return false;          // torn by a power loss: skip this index
  r.flags = static_cast<uint8_t>(r.flags & ~kStorageBits);
  out = r;
  return true;
}

bool logClear() {
  if (!s_ok) return false;
  bool ok = true;
  for (uint8_t i = 0; i < kLogPages; ++i) ok = ensureErased(logPageAddr(i)) && ok;
  logScan();
  return ok;
}

// ============================================================ factory reset ==
bool eraseAll() {
  if (!s_ok) return false;
  bool ok = true;
  for (uint32_t i = 0; i < kPageCount; ++i) ok = ensureErased(kBase + i * kPage) && ok;
  s_newest.valid = false;
  s_settingsScanned = true;
  logScan();
  return ok;
}

} // namespace storage
} // namespace mm
