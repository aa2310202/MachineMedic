# MachineMedic communication protocol (v1)

The device talks the **same protocol** on two links:

| Link | Transport | Notes |
|------|-----------|-------|
| USB  | CDC serial (any baud rate, 8N1) | full-rate raw streaming possible |
| BLE  | Nordic UART Service (NUS) | `6E400001-B5A3-F393-E0A9-E50E24DCCA9E` |

BLE characteristics:

| UUID | Properties | Direction |
|------|------------|-----------|
| `6E400002-B5A3-F393-E0A9-E50E24DCCA9E` (RX) | write, write-without-response | host → device (command text) |
| `6E400003-B5A3-F393-E0A9-E50E24DCCA9E` (TX) | notify | device → host (text or frames) |

The device also exposes the standard **Battery Service** (`0x180F`, Battery Level `0x2A19`) and **Device Information** (`0x180A`).
It advertises as `MachineMedic-XXXX` (XXXX = 4 hex digits of the chip ID) unless `ble.name` is set.

Because NUS is a byte stream, **frames may be split across notifications or several frames may share one** — receivers must reassemble by the length field.

---

## 1. Host → device: command lines

* ASCII lines terminated by `\n` (`\r` ignored, tabs read as spaces), max 190 characters. A longer
  line is discarded and answered with `{"re":"error","ok":false,"err":"line too long (max 190)"}`.
* Optional request id: `#<n> <command>` → the JSON response carries `"id": n` (0..99999999).
* Over BLE a line may span several writes (≤ 20 bytes per write is always safe; Windows accepts up to MTU-3).
* Keywords are case-insensitive; setting keys are lower case. Arguments are separated by spaces;
  `sub`/`unsub` items may also be separated by commas.
* One line is executed at a time, and only once the link's output buffer can take a maximum-size
  frame (§7). Hosts send the next command after the reply to the previous one.

## 2. Device → host: text mode and binary mode

Every link starts in **text mode**: human-readable responses (works with the Arduino Serial Monitor, PuTTY, nRF Connect, "Serial Bluetooth Terminal", …).

`mode bin` (aliases `@bin`, `bin`) switches *that link* to **binary mode**: every output becomes a frame, text output is wrapped in `TEXT` frames. `mode text` (aliases `@text`, `text`) switches back and answers with the plain line `OK text mode`. The reply to `mode bin` is the `HELLO` frame (there is no JSON reply, so a request id is not echoed). Switching resets the link's subscriptions: binary mode starts with `live, diag, events`, text mode with `diag, events, log`.

A new host session (USB: the host raises DTR; BLE: a central connects) always starts in text mode with the text-mode defaults, no pending transfers and no raw stream.

### 2.1 Frame format

```
offset  size  field
0       1     0xA5            SOF1
1       1     0x5A            SOF2
2       1     type            frame type (table below)
3       1     seq             increments per frame on this link (wraps) — detect loss
4       2     len             payload length, little-endian, 0..4096
6       len   payload
6+len   2     crc             CRC-16/CCITT-FALSE over bytes [2 .. 6+len-1] (type, seq, len, payload)
```

CRC-16/CCITT-FALSE: poly `0x1021`, init `0xFFFF`, no reflection, no final XOR (check value of ASCII `123456789` = `0x29B1`).
Receivers resynchronise by scanning for `A5 5A` and validating the CRC; on CRC failure skip one byte and continue scanning.

All multi-byte numbers are **little-endian**; floats are IEEE-754 binary32; `NaN` means "not available".

### 2.2 Frame types

| Type | Name | Payload |
|------|------|---------|
| 0x01 | HELLO | JSON device info (§4.1) |
| 0x02 | TEXT | UTF-8 text (console output while in binary mode) |
| 0x03 | JSON | JSON command response (§4.2) |
| 0x10 | LIVE | `LivePacket`, 100 bytes (§3.1) |
| 0x11 | SPECTRUM | `SpectrumHeader` (24 B) + `int16 cdb[count]` (§3.2) |
| 0x12 | WAVEFORM | `WaveformHeader` (24 B) + `int16 samples[count]` (§3.3) |
| 0x13 | DIAG | JSON diagnosis (§4.3) |
| 0x14 | FEATURES | JSON features of one sensor (§4.4) |
| 0x15 | TREND | `TrendHeader` (8 B) + `LogRecord[count]` (32 B each) (§3.5) |
| 0x16 | RAW | `RawHeader` (16 B) + `int16 data[frames*channels]` (§3.4) |
| 0x17 | EVENT | JSON event (§4.5) |

---

## 3. Binary payloads

### 3.1 LivePacket (type 0x10, 100 bytes, version 1)

| Off | Type | Field | Unit / meaning |
|----:|------|-------|----------------|
| 0 | u8 | version | = 1 |
| 1 | u8 | mode | 0 idle, 1 monitor, 2 single, 3 stream, 4 bump, 5 baseline, 6 calibrate, 7 selftest |
| 2 | u8 | flags | bit0 capturing, bit1 hold, bit2 alarm latched, bit3 baseline valid, bit4 USB powered, bit5 ext. mic plugged, bit6 time synced, bit7 streaming |
| 3 | u8 | alarmLevel | 0 info/OK, 1 watch, 2 warning, 3 alarm |
| 4 | u32 | uptimeS | s |
| 8 | u32 | captureCount | |
| 12 | f32 | velRms | mm/s RMS, ISO overall (10–1000 Hz) |
| 16 | f32 | accRms | g RMS (primary axis) |
| 20 | f32 | accPeak | g |
| 24 | f32 | crest | – |
| 28 | f32 | kurtosis | – (3 = Gaussian) |
| 32 | f32 | rpm | RPM (NaN unknown) |
| 36 | f32 | speedConf | 0..1 |
| 40 | f32 | amp1x | mm/s RMS at 1X |
| 44 | f32 | amp2x | mm/s RMS at 2X |
| 48 | f32 | hfRms | g RMS high-frequency band |
| 52 | f32 | xmicDbA | dB(A) external mic |
| 56 | f32 | pdmDbA | dB(A) onboard mic |
| 60 | f32 | tempC | °C |
| 64 | f32 | humidity | %RH |
| 68 | f32 | pressureHpa | hPa |
| 72 | f32 | battV | V |
| 76 | u8 | battPct | % |
| 77 | u8 | isoZone | 0=A 1=B 2=C 3=D 255=n/a |
| 78 | u8 | topFault | fault index (§5) |
| 79 | u8 | topConf | 0..100 |
| 80 | u8 | health | 0..100 (0 without a diagnosis) |
| 81 | u8 | sensorsPresent | bit0 ADXL, bit1 IMU, bit2 PDM, bit3 XMIC, bit4 ENV, bit5 BATT |
| 82 | u8 | sensorsEnabled | same bits |
| 83 | u8 | activeProfile | 0..3 |
| 84 | f32 | anomaly | baseline anomaly score (NaN no baseline) |
| 88 | f32 | progress | 0..1 of the current task |
| 92 | f32 | tiltPitch | ° |
| 96 | f32 | tiltRoll | ° |

Since firmware 1.4.0 the device analyses **manually** unless Automatic Diagnostic runs (HELLO
`autodiag`, §4.1; command `autodiag`, §6). While it is off the measurement fields are filled as
before and the diagnosis fields read "no diagnosis": `alarmLevel` 0, `topFault` 0, `topConf` 0,
`health` 0, `anomaly` NaN and flags bit2 (alarm latched) clear. The layout is unchanged.

### 3.2 SPECTRUM (type 0x11)

`SpectrumHeader` (24 bytes) followed by `count` × `int16` **centi-dB** values: `amp = 10^(cdb / 2000)` (i.e. `cdb = round(100 · 20·log10(amp))`); `-32768` = zero/no data.

| Off | Type | Field | Meaning |
|----:|------|-------|---------|
| 0 | u8 | slot | 0 ADXL X, 1 ADXL Y, 2 ADXL Z, 3 ADXL envelope, 4 IMU X, 5 IMU Y, 6 IMU Z, 7 PDM, 8 PDM envelope, 9 XMIC, 10 XMIC envelope |
| 1 | u8 | source | sensor id (0 ADXL, 1 IMU, 2 PDM, 3 XMIC) |
| 2 | u8 | axis | 0 X, 1 Y, 2 Z, 255 none |
| 3 | u8 | kind | 0 = acceleration (g RMS/bin), 2 = envelope (g or Pa), 3 = acoustic (Pa RMS/bin) |
| 4 | u32 | captureId | |
| 8 | f32 | df | Hz per bin (bin k is at k·df) |
| 12 | f32 | speedHz | 1X at capture time (NaN unknown) |
| 16 | u16 | totalBins | bins in the whole spectrum |
| 18 | u16 | startBin | first bin in this frame |
| 20 | u16 | count | bins in this frame |
| 22 | u8 | averages | captures averaged |
| 23 | u8 | reserved | |

Large spectra are split into several frames with increasing `startBin`: at most 2000 bins per frame on USB and 480 on BLE (smaller frames keep BLE replies and LIVE frames flowing). A host reassembles by `slot` + `captureId`; a chunk of another capture, or a new chunk at `startBin` 0, restarts the slot. If the spectrum is replaced by a new analysis while it is being sent, the device restarts the transfer with the new data.
Hosts derive velocity: `v[mm/s] = a[g] · 9806.65 / (2π f)`; dB SPL for acoustic: `20·log10(p / 20 µPa)`.

### 3.3 WAVEFORM (type 0x12)

`WaveformHeader` (24 B) + `count` × `int16`. Physical value = `sample × scale`.

| Off | Type | Field |
|----:|------|-------|
| 0 | u8 | source (sensor id) |
| 1 | u8 | axis (0..2, 255 mono) |
| 2 | u8 | decimation (1 = full rate) |
| 3 | u8 | reserved |
| 4 | u32 | captureId |
| 8 | f32 | fs — effective sample rate after decimation |
| 12 | f32 | scale — g per count (accel) or Pa per count (audio) |
| 16 | u32 | startIndex — index of the first sample in this chunk |
| 20 | u16 | count |
| 22 | u16 | totalCount |

`wave <src> [axis] [points]` (and the `wave:` subscriptions, 1024 points) averages `decimation`
consecutive samples so that at most `points` remain (`0` = every sample), and sets
`scale = max|value| / 32000` so the samples use the full int16 range. Values are calibrated
(accelerometers: `(raw·LSB − offset)·gain`, microphones: Pa from the dB calibration, 0 dBFS =
`cal.*.db` dB SPL). Chunks hold at most 2000 samples on USB, 480 on BLE. Waveforms are read from
the capture buffers, which the next capture overwrites: what has not been sent by then is dropped
(a request made while a capture runs is answered with `"deferred":true` and served after it).

### 3.4 RAW stream (type 0x16)

`RawHeader` (16 B) + `frames × channels` int16 samples, interleaved (x,y,z for accelerometers).

| Off | Type | Field |
|----:|------|-------|
| 0 | u8 | sensor |
| 1 | u8 | channels |
| 2 | u16 | frames |
| 4 | u32 | seq — chunk counter of this sensor (gaps = dropped chunks) |
| 8 | f32 | fs |
| 12 | f32 | scale — units per count (g; audio: Pa if calibrated) |

Since firmware 1.3.0 several sensors can stream at once (up to `streamMax` = 4 of the HELLO: ADXL,
IMU, PDM and XMIC, e.g. `stream adxl imu` or both microphones). Their chunks are interleaved on the
link; `sensor` tells them apart. `seq` counts the chunks of **each sensor separately**: every
sensor's counter starts at 0 when the stream starts, and a gap in it means chunks of that sensor
were dropped because the link was too slow (or because a command line was waiting for room, §7).

Chunk size: the link's staging space (USB 384, BLE 228 int16) is shared by the k sensors streaming
on it, so a chunk holds up to floor(stage / k / channels) frames:

| k | USB xyz / mono | BLE xyz / mono |
|--:|---------------:|---------------:|
| 1 | 128 / 384 | 76 / 228 |
| 2 | 64 / 192 | 38 / 114 |
| 3 | 42 / 128 | 25 / 76 |
| 4 | 32 / 96 | 19 / 57 |

A partly filled chunk of each sensor is sent after 50 ms. On BLE the raw budget of ~6 kB/s is
shared too: each sensor is averaged by an integer factor so that it stays within 6000 / k B/s
(`decim` per sensor in the `stream` reply; `fs` in the header is the rate after averaging), e.g. a
32 kHz microphone alone arrives at 2909.09 Hz (1/11), the 800 Hz ADXL streamed together with the
IMU at 400 Hz (1/2). USB never averages. Captures and analyses pause while a stream runs.

In **text mode** `stream <src> csv` prints CSV lines instead (`x,y,z` or `s`, at most 1000 lines/s on USB and 100 on BLE; one sensor only).

### 3.5 TREND (type 0x15)

`TrendHeader` = `u16 total, u16 start, u16 count, u16 recordSize(=32)` followed by `count` consecutive `LogRecord`s with indices `start .. start+count-1` (0 = oldest). Hosts stride by `recordSize` (future firmware may append fields). At most 120 records per frame on USB, 30 on BLE.

A slot torn by a power loss during its write cannot be read; the device **skips it**: the frame ends before it and the next frame starts after it, so `start` jumps by one more than the previous `count`. The `log get` reply announces the range (`from`, `count`), not the number of records that will arrive.

| Off | Type | Field | Scale |
|----:|------|-------|-------|
| 0 | u32 | time | unix s if flags bit0, else s since boot |
| 4 | u8 | profile | 0..3 |
| 5 | u8 | point | measurement point |
| 6 | u8 | flags | bit0 time valid, bit1 alarm, bit2 manual, bit3 baseline, bit4 mic=external |
| 7 | u8 | level | severity (0 without a diagnosis) |
| 8 | u16 | velRms | ×100 mm/s |
| 10 | u16 | accRms | ×1000 g |
| 12 | u16 | accPeak | ×1000 g |
| 14 | u16 | kurtosis | ×100 |
| 16 | u16 | crest | ×100 |
| 18 | u16 | rpm | RPM |
| 20 | u16 | amp1x | ×100 mm/s |
| 22 | u16 | amp2x | ×100 mm/s |
| 24 | u8 | topFault | 0 = none (also without a diagnosis) |
| 25 | u8 | topConf | % |
| 26 | u16 | micDbA | ×10 dB(A), 0xFFFF n/a |
| 28 | i16 | temp | ×100 °C, -32768 n/a |
| 30 | u8 | health | 0..100, 0xFF n/a (no diagnosis) |
| 31 | u8 | anomaly | ×10, 0xFF n/a |

A record written while Automatic Diagnostic was off (firmware 1.4.0) holds the measurement values
only: `health` 0xFF, `anomaly` 0xFF, `topFault` 0, `topConf` 0, `level` 0 and no alarm flag. Older
firmware always wrote a health value.

---

## 4. JSON payloads

All JSON objects carry `"t"` (payload type) except command responses, which carry `"re"`.

### 4.1 HELLO

Sent in reply to `mode bin` and `info`.

```json
{"t":"hello","proto":1,"fw":"1.4.0","build":"Nov 28 2026 12:00:00",
 "name":"MachineMedic-1A2B","id":"1A2B","board":"Nano 33 BLE Sense","rev":2,
 "link":"ble","mtu":247,"storage":true,"mode":"monitor","time":1795600000,
 "sensors":{"adxl":{"present":true,"enabled":true,"bus":"I2C 0x53"},
            "imu":{"present":true,"enabled":false,"chip":"BMI270+BMM150"},
            "pdm":{"present":true,"enabled":true},
            "xmic":{"present":true,"enabled":true,"plugged":true},
            "env":{"present":true,"enabled":true,"chips":"HS3003+LPS22HB"},
            "batt":{"present":true}},
 "profiles":["Pump 1","Fan 2","Compressor 3","Machine 4"],"active":1,
 "faults":["none","unbalance","misalignment", "..."],
 "slots":["adxl_x","adxl_y","adxl_z","adxl_env","imu_x","imu_y","imu_z","pdm","pdm_env","xmic","xmic_env"],
 "addr":"c4:7a:21:9e:0b:5d","uptime":100,"settings":134,"logCap":1536,"streamMax":4,
 "autodiag":{"on":false,"setup":"auto"}}
```

| Key | Meaning |
|-----|---------|
| `link` | `usb` or `ble`; the dashboard's built-in simulator reports `sim` |
| `mtu` | USB: 64 (CDC packet); BLE: negotiated ATT MTU (23 until the central exchanged it; notifications carry MTU − 3 bytes) |
| `rev` | board revision 1 or 2 (0 = unknown) |
| `time` | device clock, unix seconds; 0 until a host sent `time` |
| `sensors.adxl.bus` | `I2C 0x53`, `I2C 0x1D`, `SPI` or `none` |
| `profiles`, `active` | profile names; `active` is the **0-based** index of the active profile (as in LIVE and the `profile` event) |
| `faults`, `slots` | the fault keys (§5) and spectrum slot names, by index |
| `addr` | BLE public address |
| `uptime` | seconds since boot |
| `settings` | number of entries in the settings registry (`schema`) |
| `logCap` | trend log capacity in records |
| `streamMax` | how many sensors one `stream` command may name, i.e. stream at once (firmware 1.3.0: 4). Hosts treat a missing key as 1 (older firmware streams one sensor at a time) |
| `autodiag` | Automatic Diagnostic (firmware 1.4.0): `on` = it runs, so analyses are diagnosed (DIAG frames, health, findings, alarms); `setup` = `auto` (assume nothing about the machine) or `profile` (use the machine details of the active profile), the `diag.setup` setting. Changes arrive as the `autodiag` event (§4.5). Hosts treat a missing key as `{"on":true}`: older firmware diagnoses every analysis |

Hosts ignore keys they do not know.

### 4.2 Command responses (JSON, type 0x03)

Every command answers with exactly one JSON frame `{"re":"<command word>","ok":true|false, ["id":n,] ...}`,
except `mode bin` (HELLO), `info` (HELLO) and `status` (LIVE). On failure the frame carries `err`, a
human-readable reason (e.g. `"unknown key 'xyz'"`, `"out of range (30..60000)"`, `"Busy: bump"`,
`"unknown command 'foo' (try help)"`). Bulk data that a command requests (spectra, waveforms, trend
records) follows **after** the reply as separate frames. The fields of each reply are listed in §6.

```json
{"re":"set","ok":true,"id":7,"key":"adxl.odr","value":"3200","text":"3200 Hz","reboot":false}
{"re":"set","ok":false,"id":8,"err":"expected one of 100,200,400,800,1600,3200"}
```

`schema [from]` — settings registry, paginated (every frame stays < 4 KB):

```json
{"re":"schema","ok":true,"count":124,"from":0,
 "settings":[{"id":0,"key":"adxl.en","label":"Enabled","group":"Sensors/ADXL345",
              "type":"bool","min":0,"max":1,"step":1,"def":1,"dec":0,"unit":"",
              "flags":[],"help":"Use the ADXL345 accelerometer on the mounting nut"},
             {"id":2,"key":"adxl.odr","label":"Sample rate","group":"Sensors/ADXL345",
              "type":"enum16","min":100,"max":3200,"step":1,"def":800,"dec":0,"unit":"Hz",
              "options":["100","200","400","800","1600","3200"],"values":[100,200,400,800,1600,3200],
              "flags":[],"help":"I2C: 800 Hz recommended, 1600 experimental; 3200 needs an SPI board"}],
 "next":14}
```

`next` is the `from` of the next page, `null` on the last page. `type` ∈ `bool,u8,u16,float,enum,enum16,string`.
`enum` values are option indices, `enum16` values are one of `values` (labels in `options`); for `string`,
`max` is the maximum length and `def` a string. `flags` may contain `profile, reboot, advanced, readonly, cal`
(`profile`: stored per machine profile; `reboot`: takes effect after a restart). An entry whose option list
would not fit is sent without its `help`.

`get all [from]` — raw values (interpret with the schema), paginated the same way:

```json
{"re":"get","ok":true,"count":124,"from":0,"values":{"adxl.en":"1","adxl.odr":"800","m.name":"Pump 1"},"next":null}
```

`get <key>` → `{"re":"get","ok":true,"key":"m.rpm","value":"1480","text":"1480 RPM"}`. `value` is the
protocol text (`bool` 0/1, `enum` index, `enum16` value, floats with the entry's `dec` decimals, strings
as stored), `text` the display text (`On`, `Hann`, `800 Hz`, `Never`, `-10.0 dB`, `Auto` for an empty
`ble.name`). `set` accepts the raw value, an option label (or a unique prefix of it), a number with its
unit (`800 Hz`), on/off/true/false/yes/no for booleans, `never`/`none` where 0 has that meaning and a
quoted string for names.

### 4.3 DIAG (type 0x13)

Sent after an analysis only while Automatic Diagnostic runs (firmware 1.4.0; older firmware sent it
after every analysis). In manual analysis there is no DIAG frame: the results are the FEATURES frames
(§4.4), the LIVE values and the spectra.

```json
{"t":"diag","cid":123,"ms":456789,"health":82,"level":2,"levelName":"warning",
 "anomaly":1.3,"sensors":["adxl","xmic"],"iso":{"zone":"B","vel":2.31,"class":"ISO I <15kW","src":"adxl"},
 "speed":{"rpm":1478.2,"conf":0.92,"src":"auto","hz":24.637},
 "findings":[{"f":"unbalance","name":"Unbalance","c":78,"s":2,"sev":"warning",
              "sens":["adxl"],"ev":"1X 4.1mm/s=86% of overall, 2X 9%",
              "advice":"Balance the rotor; check for build-up or missing weights"}],
 "na":["gear_mesh","rotor_bar"]}
```

`cid` / `ms` = capture id and millis() of the analysed capture; `iso` and `speed` are `null` without a
vibration result (`iso.src` = the sensor it came from); `findings` are sorted by severity, then
confidence (`c` %, `s` severity, `sens` contributing sensors, `ev` evidence text); `na` lists the
faults that could not be assessed (missing sensor or machine data).

### 4.4 FEATURES (type 0x14) — one frame per sensor

Vibration sensor:

```json
{"t":"features","src":"adxl","cid":123,"fs":3200,"n":4096,"df":0.78,"fmax":1250,
 "primary":"z","axial":"x","zone":"B","overall":2.31,
 "speed":{"hz":24.6,"rpm":1478,"conf":0.92,"src":"auto"},
 "tilt":{"pitch":1.2,"roll":-0.4},"clipped":false,"overrun":false,
 "bands":{"edges":[0.2,0.8,1.2,2.2,3.8,10.2],"hiHz":1000,"f1":24.637,"unit":"mm/s"},
 "axes":{"z":{"dc":0.99,"accRms":0.21,"accPeak":0.63,"p2p":1.2,"crest":3.0,"kurt":3.1,"skew":0.02,
              "velRms":2.31,"accBand":0.18,"hfRms":0.05,"dispP2P":21.0,"floor":0.01,
              "orders":[0.02,2.1,0.03,0.4,null,0.2,0.1,0.05,0.03,null,null,null,null],
              "subSync":0.02,"line2x":null,"nonSync":0.05,"harm":2,"half":0,
              "peaks":[[24.6,2.1,32.0],[49.2,0.4,18.5]],
              "bands":[[0.041,12.81,0.021],[2.119,24.64,2.104],[0.412,49.27,0.402],
                       [0.226,73.91,0.198],[0.131,98.55,0.101],[0.097,271.3,0.034]]},
         "x":{"...":"..."}, "y":{"...":"..."}},
 "env":{"band":[500,1500],"fs":1600,"df":0.78,"rms":0.01,"kurt":3.4,
        "defects":{"bpfo":[8.1,2],"bpfi":[null,0],"bsf":[1.2,0],"ftf":[0.5,0]},
        "innerSb":null,"sync":3.1,"peaks":[[88.2,0.004,9.1]]}}
```

`orders` is indexed 0.5X, 1X, 1.5X, 2X, 2.5X, 3X, 4X … 10X. `peaks` entries are `[freqHz, amplitude, prominenceDb]` (amplitude = mm/s RMS for vibration, dB SPL for acoustic, source units for envelopes). `defects` entries are `[snrDb, harmonics]`.

**Six bands** (firmware 1.4.0; `docs/diagnostics.md`, "Manual analysis: the six-band method").
The velocity spectrum of every analysed axis is cut into six bands at orders of the running speed:

* top level `bands`: `edges` = the lower edge of each band in orders of 1X (settings `band.e0` …
  `band.e5`, sorted, 2 decimals), so band *i* runs from `edges[i]`·1X up to `edges[i+1]`·1X and band
  6 from `edges[5]`·1X up to `hiHz`, the top of the velocity band (`vib.hi`, at most the last bin);
  `f1` = the 1X in Hz the bands were cut with (`null` without a speed); `unit` = always `mm/s`.
* per axis `bands`: six `[rms, peakHz, peakAmp]` entries in mm/s RMS and Hz: `rms` = the band's
  velocity RMS from the same spectrum and window correction as `velRms` (only bins inside the
  velocity band `vib.lo` … `vib.hi` count, so the six squared add up to `velRms` squared when
  `edges[0]`·1X ≤ `vib.lo`), `peakHz` = the strongest line in the band (interpolated), `peakAmp` =
  its RMS amplitude. `null` instead of the array when the speed is unknown; a band that lies
  entirely outside the velocity band (e.g. band 6 when `hiHz` is below `edges[5]`·1X) is
  `[null,null,null]`.

Old hosts ignore both keys.

Acoustic sensor (`plugged` only for `xmic`):

```json
{"t":"features","src":"xmic","cid":123,"fs":32000,"n":8192,"df":7.81,"fftN":4096,"seg":3,
 "plugged":true,"clipped":false,
 "dbfs":-31.2,"dbspl":87.3,"dba":84.1,"peakdb":99.0,"crest":4.2,"kurt":3.9,
 "octaves":[61.2,70.1,74.0,79.3,80.2,78.1,74.0,66.3,null],
 "centroid":1830,"flatness":0.21,"rolloff":5400,"hfRatio":-6.2,"hum":4.1,"tonality":14.2,
 "cavitation":0.12,"squeal":0.05,
 "peaks":[[100.0,72.1,14.2],[2350.0,66.0,11.0]],
 "env":{"...":"same shape as vibration env"}}
```

### 4.5 EVENT (type 0x17)

Sent to every link subscribed to `events` (text-mode links get a short line instead).

```json
{"t":"event","ev":"capture_start","cid":1235}
{"t":"event","ev":"capture_done","cid":1235,"ms":2563}
{"t":"event","ev":"alarm","level":3,"fault":"bearing_outer","text":"Bearing outer race 81%"}
{"t":"event","ev":"alarm_clear"}
{"t":"event","ev":"autodiag","on":true,"setup":"auto"}
{"t":"event","ev":"mode","mode":"bump"}
{"t":"event","ev":"cal","type":"adxl_6pt","name":"Accel 6-point","step":2,"steps":6,
 "prompt":"Got +Z up. Now place -X up, hold still, confirm","needsValue":false,
 "busy":false,"done":false,"ok":false,"result":""}
{"t":"event","ev":"cal","type":"xmic_spl","name":"Ext mic level","step":1,"steps":1,"prompt":"Done",
 "needsValue":true,"valueLabel":"Ref level dB SPL","valueMin":40,"valueMax":130,"valueDefault":94,"valueStep":0.5,
 "busy":false,"done":true,"ok":true,"result":"Ext mic 118.7 dB (x4 ref), -24.7 dBFS"}
{"t":"event","ev":"selftest","items":[{"name":"Display","status":"pass","detail":"TFT 1.44 A on SPI"},
 {"name":"ADXL345","status":"running","detail":""}],"done":false}
{"t":"event","ev":"bump","hits":2,"target":5,"freqs":[],"done":false}
{"t":"event","ev":"bump","hits":5,"target":5,"freqs":[37.4,112.3],"done":true}
{"t":"event","ev":"bump","hits":1,"target":5,"freqs":[],"done":false,"cancelled":true}
{"t":"event","ev":"baseline","count":4,"target":10,"done":false,"valid":false}
{"t":"event","ev":"profile","active":1,"name":"Fan 2"}
{"t":"event","ev":"settings","keys":["adxl.odr"]}
{"t":"event","ev":"error","text":"ADXL345 not found"}
```

* `cal` — the wizard state (App `CalState`): `step` is **0-based** (`steps` when finished), `busy` =
  measuring, `done` + `ok` = finished and whether it succeeded, `result` its summary. The `value*` fields
  are present only while the current step needs a number (`cal confirm <value>`). A cancelled wizard ends
  with `done:true, ok:false, result:"Cancelled"`.
* `selftest` — `status` ∈ `pending, running, pass, fail, warn, skip`; sent at the start, per item and
  with `done:true` at the end.
* `bump`, `baseline` — progress of the impact test / baseline learning; `cancelled:true` only when
  aborted; `freqs` (natural frequencies, Hz) only in the final bump event, `valid` = a baseline exists.
* `profile` — `active` is the **0-based** profile index (0..3, as in LIVE and HELLO), so the example
  announces profile 2. The reply of the `profile` command instead carries `active` = 1..4 (the
  user-facing number, like the `profile` setting) plus `index` = 0..3.
* `settings` — a setting was changed through **another** link (the link that sent `set`, `name` or
  `defaults` already has the result in its reply); `keys` is `["*"]` after `defaults`. Hosts re-read
  those keys (`get <key>`, or `get all` for `*`).
* `alarm` `level` is a severity (§5); `alarm_clear` when the level is back to OK (also when `ack`
  unlatches an alarm whose cause has gone). Since firmware 1.4.0 alarms are raised only while
  Automatic Diagnostic runs; stopping it sends `alarm_clear` if an alarm was raised.
* `autodiag` (firmware 1.4.0) — Automatic Diagnostic started or stopped, or its setup changed while
  it runs; same fields as the HELLO `autodiag` key. Sent for every cause: the `autodiag` command,
  the device menu, start at power-up (`diag.auto`), and the implicit stop when the recording it
  needs ends (`monitor off`, Record stopped on the device). A change of the `diag.setup` setting
  while it is off also sends it, so hosts can keep their copy of the HELLO key up to date.
* `capture_start` / `capture_done` — once per capture; a `measure` with `fft.avg` = N sends N pairs.

---

## 5. Fault ids

| # | key | name |
|--:|-----|------|
| 0 | none | — |
| 1 | unbalance | Unbalance |
| 2 | misalignment | Misalignment |
| 3 | bent_shaft | Bent shaft |
| 4 | looseness | Mechanical looseness |
| 5 | bearing_outer | Bearing outer race |
| 6 | bearing_inner | Bearing inner race |
| 7 | bearing_ball | Bearing rolling element |
| 8 | bearing_cage | Bearing cage |
| 9 | bearing_wear | Bearing wear / lubrication |
| 10 | gear_mesh | Gear mesh |
| 11 | blade_pass | Blade / vane pass |
| 12 | electrical | Electrical (2× line frequency) |
| 13 | rotor_bar | Rotor bar |
| 14 | cavitation | Cavitation / flow noise |
| 15 | rub | Rub / squeal |
| 16 | subsync | Sub-synchronous (whirl / belt) |
| 17 | resonance | Resonance |
| 18 | anomaly | Deviation from baseline |
| 19 | sensor | Measurement quality |

Severity: 0 info, 1 watch, 2 warning, 3 alarm.

---

## 6. Command reference

Every JSON reply also carries `re`, `ok`, optional `id`, and `err` when `ok` is false.

| Command | Description | JSON response fields |
|---------|-------------|----------------------|
| `help` | list commands | `cmds` |
| `info` | HELLO frame (text: summary) | – (HELLO) |
| `version` | firmware version | `fw`, `proto`, `build` |
| `status` | LIVE frame (text: one-line status) | – (LIVE) |
| `schema [from]` | settings schema page | `count`, `from`, `settings`, `next` (§4.2) |
| `get <key>` \| `get all [from]` | read setting(s) | `key`, `value`, `text` \| `count`, `from`, `values`, `next` |
| `set <key> <value>` | write a setting (validated, saved after 3 s) | `key`, `value`, `text`, `reboot` |
| `save` | write settings to flash now | `deferred` (true: after the running capture) |
| `defaults [keepcal]` | restore defaults (optionally keep calibration) | `keepcal` |
| `profile [1-4]` | get/set the active machine profile | `active` (1..4), `index` (0..3), `name` |
| `measure` | one measurement: `fft.avg` captures (1.4.0; before: one). Their spectra form a fresh average (`fft.avgmode`, SPECTRUM `averages`); FEATURES, LIVE and (only while Automatic Diagnostic runs) DIAG are the analysis of the last capture | – (results follow as frames) |
| `monitor [on\|off]` | continuous recording (`off` also stops Automatic Diagnostic) | `on` |
| `autodiag [status]` \| `autodiag start [auto\|profile]` \| `autodiag stop` | Automatic Diagnostic (1.4.0), see below | `on`, `setup` |
| `hold [on\|off]` | freeze/unfreeze results (no argument: toggle) | `hold` |
| `sub <items>` / `unsub <items>` | subscriptions of this link, see below | `subs` |
| `spec <slot>` | send one spectrum (name or 0..10) | `slot`, `bins`, `cid` (SPECTRUM frames follow) |
| `wave <src> [axis] [points]` | send the last waveform (default ≤ 1024 points, `0` = full; default axis = primary) | `src`, `axis` (null for mics), `points`, `deferred` |
| `stream <adxl\|imu\|pdm\|xmic\|all>[,...] [csv]` | raw streaming of one or several sensors on this link, see below (`csv`: text mode only, one sensor) | `sensor`, `fs` (rate on this link), `fsIn` (sensor rate), `decim`, `channels`, `csv` of the first sensor; `sensors: [{sensor, fs, fsIn, decim, channels}]` for every one |
| `stream off` / `stream` | stop / query the stream | `on`, `sensor` (the first, while on), `sensors` (keys; `[]` when off) |
| `plot <adxl\|imu\|xmic\|pdm\|off>` | Arduino Serial Plotter output (text mode only) | – (error in binary mode) |
| `log count` | trend log size | `count`, `capacity` |
| `log get <from> <n>` | send records `from .. from+n-1` (TREND frames) | `from`, `count` (records in that range, 0 = none), `total` |
| `log clear` / `log now` | erase the log / write a record now | `deferred`, `count` / `count`, `capacity` |
| `baseline learn [n]` / `clear` / `status` | healthy fingerprint (`n` = 3..60 captures, default 10) | `valid`, `count`, `target`, `learning` |
| `bump [hits]` | impact test (1..20 hits, default 5) | `target` (progress as `bump` events) |
| `cal list` | calibration wizards | `types: [{key, name}]` |
| `cal start <type>` / `confirm [value]` / `cancel` / `status` | calibration wizards (`adxl_flat, adxl_6pt, imu_flat, xmic_spl, pdm_spl, battery, adxl_ref`) | `active`; while running or after it finished also `type, name, step, steps, prompt, needsValue, valueLabel, valueMin, valueMax, valueDefault, valueStep, busy, done, passed, result` |
| `selftest` | hardware self-test | – (`selftest` events) |
| `cancel` | abort the running task, stream and pending transfers of this link | – |
| `ack` | acknowledge (unlatch) the alarm | – |
| `time [unix]` | set / read the clock (the dashboard sets it on connect) | `time`, `synced` |
| `mode text\|bin` (`@text`, `@bin`) | output mode of this link | – (`mode` without argument: `mode`) |
| `name [text]` | BLE name (reboot) | `name`, `current`, `reboot` |
| `stats` | link statistics | `usb: {host, pending, dropped, streamDropped}`, `ble: {ready, connected, subscribed, mtu, chunk, pending, dropped, streamDropped}` |
| `reboot` / `dfu` / `sleep` | restart / bootloader / deep sleep (after the reply) | – |

**`cal` replies** report the wizard's outcome as `passed`: `ok` is the command status (a
running wizard is `"ok":true,"passed":false`). The `cal` event carries the outcome as `ok`.

**Automatic Diagnostic** (`autodiag`, firmware 1.4.0). Out of the box the device only measures:
LIVE, FEATURES (with the six bands), spectra, waveforms and trend records, but no diagnosis, no
DIAG frames and no alarms (LED, buzzer, `alarm` events, log-on-alarm). `autodiag start` turns the
diagnosis on: from idle it also starts the recording (`monitor`) and stops it again on
`autodiag stop`; started while recording, stopping leaves the recording running. The optional
argument sets `diag.setup` first: `auto` (no machine data needed: speed found from the spectrum,
no bearing, gear, blade or motor data, generic machine; the analysis of that recording follows the
same assumptions) or `profile` (the active profile's machine details as entered). Without it the
stored setup is used; `start` while it runs only changes the setup. `stop` and `status` always
succeed; `autodiag` alone is `status`. It also stops by itself when its recording ends
(`monitor off`, Record stopped on the device). Replies, as sent:

```json
{"re":"autodiag","ok":true,"id":42,"on":false,"setup":"auto"}
{"re":"autodiag","ok":true,"id":43,"on":true,"setup":"profile"}
{"re":"autodiag","ok":false,"id":33,"err":"Busy: bump"}
{"re":"autodiag","ok":false,"id":45,"err":"unknown setup 'x' (auto|profile)"}
{"re":"autodiag","ok":false,"id":46,"err":"usage: autodiag [status] | autodiag start [auto|profile] | autodiag stop"}
```

`start` fails with `"Busy: <mode>"` while a task (measure, stream, bump, baseline, calibration,
self-test) runs and with `"No sensor enabled"` when there is nothing to record; neither changes
anything. In text mode the reply is `Automatic Diagnostic running (setup auto)` /
`Automatic Diagnostic off (setup auto)`. The `diag.auto` setting ("Start at boot", default off)
starts it at power-up.

**Subscriptions** (`sub` adds, `unsub` removes; the reply lists the result in this order):
`live`, `diag`, `features`, `events`, `log` (alias `text`: console lines as TEXT frames),
`spec:<slot>` (name or 0..10), `spec:all`, `wave:<adxl|imu>:<x|y|z>`, `wave:<adxl|imu>` (all three
axes), `wave:pdm`, `wave:xmic`, `wave:all`, and `all` (everything except `log`), `none`, `default`
(the binary defaults `live, diag, events`; `sub default` also drops `spec:`/`wave:` items). After
each analysis a subscribed link gets DIAG (only while Automatic Diagnostic runs), then the
subscribed waveforms, the FEATURES of every analysed sensor (ADXL, IMU, PDM, XMIC order) and the
subscribed spectra. A host that needs the results of a `measure` in manual analysis therefore
subscribes to `features` (or waits for the LIVE frame sent after every analysis).

**Raw streaming** (`stream`, RAW frames §3.4). The sensors are separated by spaces or commas
(`stream adxl imu`, `stream pdm,xmic`); `all` is every present sensor of the four; a sensor named
twice counts once. Replies always list the sensors in the order ADXL, IMU, PDM, XMIC, whatever the
order of the request. The command is all or nothing. These errors change nothing: an unknown word
(the usage text `usage: stream <adxl|imu|pdm|xmic|all>[,...] [csv] | stream off`), a sensor that is
not fitted (`"<sensor> not present"`, e.g. `"imu not present"`; `all` when none of the four is:
`"no sensor present"`), `csv` with more than one sensor (`"csv streams one sensor"`). Both links can receive the same stream, but a link joins a stream that
the other one runs only with the identical set of sensors, otherwise `"stream busy (adxl+imu on
USB)"`, again without a change. A new `stream` on the same link replaces its stream; if one of the
new sensors then does not start, the ones already started are stopped again and the command fails
(the link streams nothing). `plot` stays one sensor. Example reply (USB):

```json
{"re":"stream","ok":true,"id":7,"sensor":"adxl","fs":800,"fsIn":800,"decim":1,"channels":3,"csv":false,
 "sensors":[{"sensor":"adxl","fs":800,"fsIn":800,"decim":1,"channels":3},
            {"sensor":"imu","fs":104,"fsIn":104,"decim":1,"channels":3}]}
```

The top-level fields describe the first sensor, so a host written for firmware 1.2 that sends
`stream adxl` gets the same reply and the same RAW frames as before (plus `sensors`, which it
ignores). The query `stream` answers `{"on":true,"sensor":"adxl","sensors":["adxl","imu"]}`, and
`{"on":false,"sensors":[]}` when nothing streams on the link.

Text-mode examples (Serial Monitor, 115200, newline; event lines such as `mode single` or
`Automatic Diagnostic on (setup auto)` and the per-capture summary lines are left out):

```
> get adxl.odr
adxl.odr = 800 Hz
> set m.rpm 2950
OK m.rpm = 2950 RPM
> measure
Measuring... done (1.3 s)  vel 2.31 mm/s [B]  1X 24.6 Hz (1478 RPM)
  bands mm/s: 0.04 2.12 0.41 0.23 0.13 0.10  (from 0.2 0.8 1.2 2.2 3.8 10.2 X)
> autodiag start
Automatic Diagnostic running (setup auto)
> measure
Measuring... done (1.3 s)  vel 2.31 mm/s [B]  1X 24.6 Hz (1478 RPM)
  bands mm/s: 0.04 2.12 0.41 0.23 0.13 0.10  (from 0.2 0.8 1.2 2.2 3.8 10.2 X)
  1. Unbalance            78%  WARNING  1X 4.1mm/s=86% of overall, 2X 9%
> plot adxl
```

---

## 7. Flow control and timing

Each link has a transmit ring (USB 5 KB, BLE 6 KB) that the device drains without blocking its
sensor deadlines. Hosts see these rules:

* A command line is executed only when its link can take one maximum frame (4096 + 72 bytes), so a
  reply is never cut or dropped. Behind a large FEATURES frame on BLE a reply may wait ~0.5 s.
* Bulk data (results, spectra, waveforms, trend records) is generated frame by frame while there is
  room; on BLE only while at most ~1 KB is queued, so LIVE frames, events and replies are not stuck
  behind seconds of bulk data. While a capture runs, at most one bulk frame per loop is queued.
* Raw stream chunks stop 2 KB (BLE) / 1 KB (USB) short of a full ring and give way to a waiting
  command line; chunks that do not fit are dropped and show up as gaps in that sensor's
  `RawHeader.seq`.
* LIVE frames come every `ble.live` ms (≥ 100 ms) to links subscribed to `live`, and once after
  every analysis.
* A USB host that keeps DTR asserted but stops reading for 250 ms has its queue discarded; it
  resynchronises on the next frame (seq gap).
* `seq` increments per frame on each link; a gap means frames were dropped (`stats` counts them).

## 8. Conformance test (golden frames)

`firmware/tests/comms_golden/` builds the firmware's real comms layer (`src/comms`, the settings
registry, the spectrum store and the fault tables) for the PC, feeds it a known measurement and
records the frames it sends for the commands the desktop app sends: `firmware/tests/comms_golden/frames/*.bin`
(raw wire bytes) plus `expected.json` (the values that were fed in). `tools/test_mmproto.py` and
`desktop/tests/test_golden.py` decode those exact bytes with the Python decoders, and
`desktop/tests/test_sim.py` checks that the desktop simulator uses the firmware's settings schema and
the same reply, document and event shapes. `manual_usb.bin` holds what a host receives while Automatic Diagnostic
is off (LIVE without a diagnosis, FEATURES without DIAG, HELLO `autodiag.on` false). Regenerate
after any change to the protocol (see the README there).
