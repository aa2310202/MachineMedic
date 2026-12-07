# MachineMedic bring-up guide

This guide takes you from a bag of parts to a working, tested MachineMedic.

1. Build everything on a **breadboard** first.
2. Bring it up **one module at a time** with the stand-alone test sketches in
   `firmware/hardware-tests/`.
3. Run the firmware self-test.
4. Only then move the electronics into the 3D-printed case.

Keep these open next to this guide:

* `hardware/wiring-diagram.svg`: every wire, colour-coded.
* `hardware/README.md`: why the circuit looks the way it does, plus the
  wire-by-wire checklist.
* `firmware/MachineMedic/src/config/BoardConfig.h`: the pin map. It is the
  single source of truth.

**Tools.** You need a multimeter with a diode test and a continuity beeper.
Have a USB data cable for the Nano (micro-USB), a USB-C cable and a 5 V 1 A
adapter for the charger, and a breadboard with jumper wires.

**Two rules that prevent almost every disaster:**

1. **Nothing gets 5 V.** All Nano I/O is 3.3 V and not 5 V tolerant. Every
   module is powered from the Nano's **3V3** pin. The KS0012 "+5V" pin and the
   Nano "+5V" pin stay empty.
2. **Wire by the printed labels, not by position.** Pin orders differ between
   vendors (displays!). Before you power anything, beep each power pin to its rail.

---

## Step 0 — Software

1. **Install Arduino IDE 2** (or `arduino-cli`), then add the board package
   **Arduino Mbed OS Nano Boards** (`arduino:mbed_nano`, tested with 4.5.0).
2. **Install the libraries** with the Library Manager: **ArduinoBLE**,
   **U8g2** and **Arduino_BMI270_BMM150**.
3. **Select the board.** Tools ▸ Board ▸ *Arduino Nano 33 BLE*. The same entry
   covers the Sense boards.
4. **Open a test sketch.** Each one lives in its own folder, e.g.
   `firmware/hardware-tests/01_I2C_Scanner/01_I2C_Scanner.ino`. Upload it, then
   open the Serial Monitor at **115200 baud**. All test sketches wait up to 3–4 s
   for the monitor, so open it right after the upload. Any key in the monitor
   repeats a test where noted.

<details><summary>Upload fails / no COM port</summary>

| Symptom | Fix |
|---|---|
| "No device found" / port missing | Use a **data** cable; some cables only charge. Try another USB port. |
| Upload starts but times out | **Double-press** the reset button: the orange LED pulses (bootloader). Select the port that appears now and upload again. |
| Sketch crashed and the port vanished | Same double-press, then upload. A crashed mbed sketch blinks the orange LED 4 short / 4 long. |
| `Arduino_BMI270_BMM150.h: No such file` | Install the library (Step 0.2). |
</details>

---

## Step 1 — The Nano alone: which revision is it?

**Wire:** nothing. Connect only the Nano's USB.
**Run:** `01_I2C_Scanner`.

Your output looks like this on a Rev2 board (long messages shortened to
`...`). A Rev1 board lists 0x1E, 0x39, 0x5C, 0x5F and 0x6B instead. What
matters is 0x68 or 0x6B:

```
==================== MachineMedic I2C scan ====================
External bus Wire (SDA = A4, SCL = A5) - line check:
  SDA (A4): no or weak (>= 10k) external pull-up
  SCL (A5): no or weak (>= 10k) external pull-up
  [WARN] No strong external pull-up found. Normal if only a module with
         ...
External bus Wire @ 400 kHz:
  (no devices answered)
Internal bus Wire1 (onboard sensors):
  0x10  BMM150 magnetometer (Rev2)
  0x39  APDS9960 gesture/light/colour                 ID reg 0x92 = 0xAB (ok)
  0x44  HS3003 humidity + temperature (Rev2)
  0x5C  LPS22HB pressure                              ID reg 0x0F = 0xB1 (ok)
  0x68  BMI270 accel + gyro (Rev2)                    ID reg 0x00 = 0x24 (ok)
---------------------------------------------------------------
[INFO] No OLED on Wire. Fine with the 1.44" TFT (SPI: test 02b_TFT_Test).
       ...
[FAIL] ADXL345 not found on I2C: KS0012 '3.3V' -> 3V3, 'SDA' -> A4,
       ...
[INFO] Board revision: Rev2 (BMI270). Battery -> Schottky -> VIN is OK.
Next scan in 5 s (send any key to scan now).
```

If your board has pull-ups of its own on A4/A5, the line check says `OK`
instead of `no or weak`; both are fine here.

* **Rev2 (BMI270 at 0x68):** use the power path exactly as drawn (Schottky D1
  into VIN).
* **Rev1 (LSM9DS1 at 0x6B):** the Rev1 regulator needs ≥ 4.5 V. Plan the
  **5 V boost module** instead of D1 (`hardware/README.md` §4.3).

The empty external bus and the two `[FAIL]` lines are expected at this point:
no modules are connected yet.

---

## Step 2 — Power path, without the Nano

Build the power section on the breadboard: cell, TP4056, S1, D1 and the
divider R8/R9/C6. Follow the orange/brown part of the wiring diagram. **Leave
the Nano out.**

**Before you plug in the cell:**

1. **Check the JST polarity.** Measure the cell's JST plug: the lead that goes
   to TP4056 **B+** must be **+**. The TP4056 module has no reverse protection.
2. **Check D1** in diode mode, anode (VBAT_SW side) → cathode (stripe, VIN
   side). Expect 0.15–0.35 V forward and OL reversed.
3. **Check the ground.** The ground you use everywhere must be **OUT−**, never
   B−.

**Plug in the cell, S1 ON, and measure against OUT−:**

| Node | Expected |
|---|---|
| OUT+ (= B+) | 3.0–4.2 V (the cell) |
| VBAT_SW (D1 anode) | the cell with S1 ON, 0 V with S1 OFF |
| VIN (D1 cathode) | ≈ the cell (unloaded) |
| R8/R9 midpoint (goes to A6) | half the cell voltage |

**Plug the USB-C charger into the TP4056.** The "charging" LED (red on most
modules) lights. Later the "done" LED (blue/green) lights and B+ sits at about
4.2 V.

| Problem | Likely cause / fix |
|---|---|
| OUT+ reads 0 V although the cell is charged | The protection tripped (short, or the cell was over-discharged). Connect the charger for a moment: the DW01A resets. |
| VBAT_SW is 0 V with S1 ON | The switch is wired to the wrong throw. Use common + the throw that closes in the ON position. |
| VIN is 0 V but VBAT_SW is fine | D1 is reversed or open. The stripe goes towards VIN. |
| Midpoint ≠ half the cell | Wrong resistor values (read the colour bands or measure), or C6 sits where a resistor should be. |
| Module gets hot, nothing works | The cell is reversed. Unplug it **immediately**. The module is probably dead. |

---

## Step 3 — I²C bus: KS0012 (and the OLED, if you use one)

Switch S1 OFF and unplug the cell. Power the Nano from USB only for the next
steps. Insert the Nano and wire the 3V3/GND rails, then add:

| Module pin (by label!) | To |
|---|---|
| KS0012 "3.3V" / "GND" | 3V3 rail / GND rail |
| KS0012 "SDA" / "SCL" | A4 / A5 |
| KS0012 "+5V" | **nothing** |
| only with the OLED alternative: OLED VCC / GND | 3V3 rail / GND rail |
| only with the OLED alternative: OLED SDA / SCL | A4 / A5 |

**Before you plug in USB,** beep each module's labelled VCC and GND pins to the
rails. A module with VCC/GND swapped is destroyed in seconds.

**Run:** `01_I2C_Scanner` again. Expect:

```
External bus Wire (SDA = A4, SCL = A5) - line check:
  SDA (A4): OK (idles HIGH, external pull-up present)
  SCL (A5): OK (idles HIGH, external pull-up present)
External bus Wire @ 400 kHz:
  0x53  ADXL345 (SDO = GND, e.g. Keyestudio KS0012)   ID reg 0x00 = 0xE5 (ok)
...
---------------------------------------------------------------
[INFO] No OLED on Wire. Fine with the 1.44" TFT (SPI: test 02b_TFT_Test).
[PASS] ADXL345 found on Wire (DEVID 0xE5).
```

With the OLED alternative the scan also lists `0x3C  OLED SH1106/SSD1306` and
says `[PASS] OLED found on Wire.`

| Problem | Likely cause / fix |
|---|---|
| `STUCK LOW` on SDA or SCL | A module has VCC/GND swapped, SDA/SCL is on GND, or a module is unpowered and clamps the line. Unplug the modules one at a time to find it. |
| `no or weak external pull-up` and no devices | The KS0012 is not powered: 3V3 isn't on its "3.3V" pin. It (and the OLED) carries 4.7 kΩ pull-ups, so the lines go up once it is powered. |
| OLED at 0x3D instead of 0x3C | Its address jumper is on the other position. The firmware probes both. |
| ADXL345 missing, OLED found | Check that the KS0012 "3.3V" pin really has 3.3 V. If its SDA/SCL are swapped, both devices usually vanish. An 8-pin GY-291 wired for SPI does not appear on I²C at all: go to Step 6. |
| Something at 0x53 with DEVID ≠ 0xE5 | It is not an ADXL345, or it is a clone. Try `04_ADXL345_Test`. |

---

## Step 4 — Display: 1.44" TFT (or the OLED)

### 4a. The 1.44" colour TFT (ST7735S, SPI)

Wire it by the labels on the module (some say CS / A0 / SDA / SCK / LED for
CE / DC / DIN / CLK / BL):

| TFT pin | To |
|---|---|
| VCC / GND | 3V3 rail / GND rail |
| CLK | D13 |
| DIN | D11 |
| CE | D10 |
| DC | D9 |
| RST | D8 |
| BL | **R11 100 Ω** → A3 |

**Backlight check first.** On most modules BL switches the backlight through a
transistor and draws only a few mA, which A3 drives easily; R11 keeps the pin
safe on modules where BL feeds the LEDs directly. Before you wire R11, put a
meter (mA range) between BL and the 3V3 rail with the module powered:

* **below ~5 mA:** a switched backlight. Wire BL → R11 → A3. The firmware dims
  it (Display ▸ Contrast and Dim) and switches it off with the screen.
* **10 mA or more:** BL feeds the LEDs. Through R11 the backlight would be dim.
  Connect BL straight to the 3V3 rail instead: always on, full brightness, no
  dimming (leave A3 free).

**Run:** `02b_TFT_Test`. The TFT is write-only, so the picture is the test. You
should see a **white frame** on the outermost pixels of all four edges, three
bars **RED, GREEN, BLUE** from the top, a white square at the top left and one
small square at the top right (variant A). If not, **press the knob** for the
next variant and note the one that is right:

| What you see with variant A | Variant |
|---|---|
| everything right | **A** (the firmware uses it by itself when no OLED is wired) |
| a line of noise at the top or bottom, the frame cut off at the other end | **B** |
| blue at the top, red at the bottom | **C** |
| a white background (a negative) | **D** |

In the firmware select it with **Display ▸ Driver ▸ TFT 1.44 B/C/D**, or hold
the knob for ~1 s while switching on: each time this picks the next variant and
the splash shows which (A → B → C → D → A).

**Then, optionally:** `02c_TFT_Hello` uses the screen on its own and writes
**MachineMedic** in large letters: a red cross, "Machine" in white, "Medic" in
red, on black. Set `#define VARIANT` at the top of the sketch to the variant
you found (0 = A, 1 = B, 2 = C, 3 = D). If the screen stays white, its Serial
Monitor keys find out why: **w** checks every data wire at the screen, **s**
tries slower and software SPI, **m** a minimal start-up for other controllers.

| Problem | Likely cause / fix |
|---|---|
| Backlight on, screen white or empty | CLK / DIN / CE / DC / RST wrong or swapped. Check them by the labels. |
| Screen dark | No VCC / GND, or BL not driven: check R11 and A3, or connect BL to 3V3 to test. |
| Mirrored picture | Unusual glass orientation: try the variants; if none fits, open an issue with a photo. |
| The yellow LED on the Nano flickers | D13 is SPI clock and also drives that LED. Harmless. |

### 4b. The OLED alternative

**Run:** `02_OLED_Test`. The serial monitor prints `[PASS] OLED answers at
0x3C.` and the display cycles through five pages:

1. **A frame on the outermost pixels with four filled corner squares.** All four
   edges must be visible. The serial monitor also prints the transfer time:
   expect **25–30 ms** per full frame at 400 kHz.
2. **A 2×2 checkerboard.** It must look uniform grey, with no stripes at the
   edges.
3. **The firmware's fonts.**
4. **A contrast sweep.**
5. **Inverse video.**

| Problem | Likely cause / fix |
|---|---|
| Image shifted by 2 px, one edge missing, random pixels in a column at the right | The module has an **SSD1306**, not an SH1106. Uncomment `#define USE_SSD1306` in the sketch. In the firmware, select **Display ▸ Driver ▸ SSD1306**, or hold the encoder button for ~1 s while powering on (this toggles the driver). |
| Screen stays black but the module answers | Contrast or driver mismatch. Try the other driver. Check that VCC is really 3.3 V. |
| Transfer much slower than 30 ms | The bus is running at 100 kHz (wires too long, or something else re-initialises Wire). Keep the I²C wires ≤ 20 cm. |

---

## Step 5 — Rotary encoder (KY-040)

**Wire:** "+" → 3V3 rail (never 5 V), GND → GND rail, CLK → D2, DT → D3,
SW → D4.
**Run:** `03_Encoder_Test`.

Expect idle levels `CLK=1 DT=1 SW=1`. Then turn the knob **clockwise, one
click at a time**:

```
pos    1  (+1 detent, +4 edges)  rest AB=11  edges/detent=4  glitches=0
pos    2  (+1 detent, +4 edges)  rest AB=11  edges/detent=4  glitches=0
button DOWN
button UP (held 112 ms)
  -> CLICK
```

The RGB LED flashes green (clockwise), blue (counter-clockwise) or red
(button), so you can also test it without the monitor.

| Problem | Likely cause / fix |
|---|---|
| Clockwise counts **−1** | The phases are swapped on your module. Set **Input ▸ Reverse** in MachineMedic, or swap the CLK/DT wires. The sketch and the firmware decode identically. |
| "edges/detent=2 (half-step type)" | This is a 30-detent clone. Set **Input ▸ Steps/detent = 2** in the firmware. |
| Steps lost when turning fast, or "x edges is not a whole number of detents" | Contact bounce or a loose breadboard contact. The decoding table already rejects bounce. Optionally add 10 nF from CLK and DT to GND. |
| SW reads 0 without pressing | SW is wired to GND instead of D4, or the module is damaged. |
| Nothing happens at all | "+" is not connected: the 10 k pull-ups on CLK/DT need it. |

---

## Step 6 — Accelerometer (ADXL345)

**Wire:** already done in Step 3 for the KS0012. *Alternative 8-pin GY-291 on
SPI, only with the OLED (the TFT uses these pins):* VCC → 3V3, GND → GND,
CS → D10, SDO → D12, SDA → D11, SCL → D13, INT1 → D9 (optional). With the TFT,
wire an 8-pin board for I²C like the KS0012.
**Run:** `04_ADXL345_Test`, with the sensor lying **flat and still**,
components up.

Example output (the numbers differ from module to module):

```
Step 1/4  Looking for the ADXL345 (Auto: I2C 0x53, 0x1D, then SPI)
  I2C 0x53 answers, DEVID = 0xE5 (ok)
[PASS] ADXL345 on I2C at 0x53 (KS0012 / I2C wiring).

Step 2/4  Datasheet self-test (keep the sensor STILL for 2 s)
  axis   ST off (g)   ST on (g)   change (g)   limits @3.3 V
   X       +0.012      +0.910      +0.898    +0.35 .. +3.72  PASS
   Y       -0.006      -0.880      -0.874    -3.72 .. -0.35  PASS
   Z       +1.002      +2.270      +1.268    +0.44 .. +5.00  PASS
  Static reading |g| = 1.002 g (expect 0.90-1.10 at rest)
[PASS] Self-test passed on all three axes.

Step 3/4  Output data rate through the FIFO (2 s each)
   800 Hz               : measured   797.9 Hz (-0.3 %), longest poll gap 2100 us, overrun: no
  1600 Hz (experimental): measured  1595.2 Hz (-0.3 %), longest poll gap 2300 us, overrun: no
  (1600 Hz on I2C is offered as 'experimental' by the firmware; overruns
   there are tolerated and flagged. 3200 Hz needs an SPI board.)

Step 4/4  Live values at 800 Hz (gravity = mean, vibration = RMS around the mean)
  ...
X +0.011  Y -0.005  Z +1.003 g  |g| 1.003   RMS X   4.9  Y   5.1  Z   8.4 mg  (400 smp)
```

Pass when:

* the self-test passes on all three axes,
* **800 Hz shows no overrun**,
* the measured rate is within a few percent of nominal,
* **Z ≈ +1 g** lying flat,
* the RMS columns jump when you tap the table.

| Problem | Likely cause / fix |
|---|---|
| Self-test FAIL on one axis | Something moved during the test. Repeat it on a solid table. If it fails again, the sensor is damaged (it was dropped) or under-powered: measure 3.3 V on its supply pin. |
| Overrun at 800 Hz | Slow I²C: long wires, or a bad breadboard contact causing retries. Shorten the wires. At 1600 Hz an occasional overrun is tolerated ("experimental"). |
| Rate off by more than 8 % | The ADXL345's internal oscillator is off; frequencies and RPM shift by the same ratio. Note the measured rate and report it. |
| SPI board: "works at 1 MHz but not at 5 MHz" | The wires are too long for 5 MHz. Shorten them. The firmware also uses 5 MHz. |
| Z ≈ −1 g | The module is upside down. That is fine for the test; in the case, mount it components-up on the boss. |

---

## Step 7 — External microphone (KY-037 module)

### 7a. Direct (the default)

**Wire** the module by the labels on its pins, with the four parts of the
noise filter (`hardware/README.md` §5.1):

| Module pin | To |
|---|---|
| **+** | **R1 100 Ω** → 3V3. **3.3 V, never 5 V**, although the module is sold as 5 V. **C1 10 µF** from "+" to "G", soldered at the module (+ leg on "+") |
| **G** | GND |
| **AO** | **R3 1 kΩ** → A0. **C3 1 nF** ceramic from A0 to GND, at the A0 pin |
| **DO** | nothing |

Keep it on short leads (≤ 20 cm), AO twisted with G. Four bare wires (no R1,
C1, R3, C3) also work, but pick up so much electrical noise that quiet sounds
are lost in it.

**Run:** `05_ExternalMic_Test` with `#define MIC_DIRECT 1` (the default in the
sketch). It reads A0 single-ended with the range the firmware would pick:

```
DC check (direct: module AO on A0, no multimeter needed)
  3V3 rail (VDD)           3.286 V  expect 3.20-3.35
  A0 = module AO level     1.240 V  -> module connected
  A lower AO level gives a finer range: about 1-1.5 V is ideal.

0-1.80V avg4 AO 1.24 V mic  RMS   0.512 mV   1.2 cnt   -61.6 dBFS  ~ 72.2 dB SPL  white   8%  peak   3%  clip   0  f    180 Hz |#####...................|
```

**cnt** is the RMS in converter counts and **white** the share of it that is
electrical noise folded into the band (sound is smooth from one sample to the
next, that noise is not). **In a quiet room the RMS must be a few counts at
most.** If it is far more and mostly white, the sketch says so:

```
0-1.80V avg4 AO 1.24 V mic  RMS  16.300 mV  37.0 cnt   -31.9 dBFS  ~102.2 dB SPL  white  97%  ...
     mostly electrical noise (white): the DO LED must be fully OFF (not dim / flickering);
     fit the noise filter (R1 100R + C1 10uF at the module, R3 1k + C3 1nF at A0: hardware/README 5.1)
```

The key **a** switches the averaging off and on (the firmware averages 4
conversions per sample at 32 kHz); with folded noise the RMS roughly doubles
without it.

**Set the trimmer** so AO sits at about **1–1.5 V**: a lower level selects a
finer range (`0-1.80V` above). The module's second (DO) LED must stay **fully
off**, also with loud sound: dim or flickering, its comparator chatters and
adds hiss; switching, it adds thumps. If 1–1.5 V puts it at its threshold, give
the LED priority (any AO level of about 0.5–2.5 V works). Whistle near the mic and **f** shows the pitch (about
1–3 kHz); talk and the level rises by 20 dB or more. Disconnect AO for a
moment: the sketch must report "module DISCONNECTED".

In the firmware **Sensors ▸ External mic ▸ Input** must be **Direct** (the
default).

### 7b. Optional: the mic circuit (Input = Circuit)

For about ten times finer resolution, build the network exactly as in the
schematic's section 2 (`hardware/schematic.svg`, `hardware/README.md` §5.2):
R1 (100 Ω), R3–R7, C1–C5, with the module's pins:

| Module pin | To |
|---|---|
| **+** | MICVCC (after R1, at C1's + lead). **3.3 V, never 5 V**, although the module is sold as 5 V |
| **G** | GND |
| **AO** | the TIP net (C2 and R7) |
| **DO** | nothing |

* **Capacitor types.** C2 = **film**, C3 = **1 nF C0G**, C1/C4 =
  **electrolytic or tantalum**, with + towards MICVCC and MID.
* **No R2, no jack.** The module biases its own capsule.
* **Leads.** Keep the module on short leads (≤ 20 cm), AO twisted with G.

**Run:** `05_ExternalMic_Test` with `#define MIC_DIRECT 0`, and set **Input**
to **Circuit** in the firmware. The sketch reads the SAADC through registers,
exactly like the firmware. First comes a DC check, with no multimeter needed:

```
DC check of the front-end (no multimeter needed)
  3V3 rail (VDD)           3.286 V  expect 3.20-3.35
  A1 = MID (47k/47k)       1.640 V  expect 1.643 +/- 5 %      PASS
  A0 = signal DC           1.641 V  expect MID +/- 0.05 V   PASS
  A2 = module AO level     2.410 V  -> module connected
  Multimeter only: MICVCC (module "+", after the 100R) = ~2.9-3.2 V.
```

Then it measures continuously:

```
x4  AO 2.41 V mic   DC   +0.3 mV  RMS   0.420 mV   -48.0 dBFS  ~ 70.5 dB SPL  peak   2%  clip   0  f    180 Hz |#########...............|
```

**Set the trimmer.** If the AO level is outside about 1–3 V, turn the blue
trimmer until it is inside (the sketch says "outside 1-3 V: try the trimmer").
If you can do it within that window, also set it so the module's second (DO)
LED stays off with loud sound: when that LED switches, its current pulls MICVCC
down and the signal gets a thump. Disconnect AO for a moment: the sketch must
report "module DISCONNECTED" (below 0.3 V).

Whistle near the mic and **f** shows the pitch (about 1–3 kHz). Talk and the
level rises by 20 dB or more. Keys `1`/`2`/`4` switch the gain; `d` repeats the
DC check.

| Problem | Likely cause / fix |
|---|---|
| MID FAIL | Check both 47k resistors, the C4 polarity (+ to MID), and the wire from MID to A1. |
| A0 FAIL (A0 near 0 V or 3.3 V) | R4 (A0 → MID) is missing, or C2/C3 is shorted. |
| AO level < 0.3 V ("module NOT connected") | AO isn't reaching A0 (Direct) or the TIP net (circuit), "+" or G is missing, or the module is unpowered. Check the three wires by the module's labels. |
| AO level > 3.25 V ("AO at the rail") | No current through the capsule: try the trimmer; otherwise the capsule or the module is faulty. |
| Weak signal, the level hardly moves when you talk | The trimmer is at an extreme (AO near 0 V or near MICVCC). Set AO to about 1.5–2.5 V. |
| Constant hum at 50/60 Hz, or a "signal" when you tap the table | Long unshielded wires, or a ceramic X7R capacitor in C1–C4: they are microphonic. Use the specified dielectrics. |
| Clipping in a quiet room | Gain ×4 with a very hot capsule, or an oscillation. Try `2`. If the level doesn't drop 6 dB, look for a wiring fault. |

---

## Step 8 — Onboard PDM microphone

**Wire:** nothing.
**Run:** `06_PDM_Mic_Test`.

```
>>> PDM running: 16000 Hz, gain 20 (-10.0 dB)
16000 Hz  gain 20  DC    -3.1  RMS    35.2   -56.4 dBFS  peak   0.3%  clip   0  f    140 Hz |########................|
```

Pass when:

* the measured rate settles at **16000** (41667 after pressing `f`),
* the level is lowest in a quiet room and rises 20 dB or more when you speak,
* a whistle shows its pitch,
* blowing on the board gives a burst of low frequencies.

| Problem | Likely cause / fix |
|---|---|
| "No PDM data at all" | Re-upload and power-cycle the board. Make sure no other sketch on the board uses the PDM peripheral. |
| Level never changes | The sound port is covered (tape, the case). It is the small hole at the mic package on the top side. |

---

## Step 9 — Onboard IMU

**Wire:** nothing.
**Run:** `07_Onboard_IMU_Test`. It reports the chip (LSM9DS1 = Rev1, BMI270 =
Rev2), compares the measured accelerometer rate with the configured one, then
prints live values (Rev2 shown; Rev1 is configured for 952 Hz):

```
BMI270 found at 0x68 (CHIP_ID 0x24) -> board is a Nano 33 BLE Sense Rev2
  Power: battery -> switch -> Schottky -> VIN is the supported wiring.
Accelerometer data rate: configured 100 Hz, measured 100 Hz (+0.2 %) PASS
  (library default 100 Hz; the firmware reprograms up to ~800 Hz via registers)

Live values (lay the board flat, then tilt and rotate it):
a +0.012 -0.008 +1.001 g |a| 1.001     tilt   0.8 deg   gyro    +0.2    -0.1    +0.0 dps   mag  +21.3   -4.6  -38.2 uT |B|  44.0
```

Pass when:

* |a| = 1.00 ± 0.05 g at rest,
* the gyro follows when you rotate the board and returns to about 0,
* |B| changes when you turn the board.

Nearby steel and magnets distort the field.

---

## Step 10 — Battery path with the Nano

**Wire** (S1 OFF and USB unplugged while you wire): connect the power section
from Step 2 to the Nano:

* D1 cathode → **VIN**,
* TP4056 OUT− → **GND**,
* R8/R9 midpoint → **A6**.

Optional: CHRG/STDBY → D6/D7 through Schottkys, cathode at the TP4056.

**Run:** `08_Battery_Test`. Every second it prints a line like this:

```
A6 1.968 V (raw 3358)  VBAT 3.936 V  ~ 72 %  ~28.8 h left @25 mA  | Nano USB yes | TP4056: not detected (no charger, or D6/D7 not wired)
```

1. **S1 ON, USB in the Nano.** VBAT must match your meter at OUT+ within ~2 %.
   If it is consistently off, the firmware's **Calibration ▸ Battery** fixes it
   later.
2. **S1 OFF.** The line says `switch OFF / no battery`.
3. **Unplug the Nano's USB, S1 ON.** The board must start from the cell (the
   green power LED lights). The RGB LED shows the state:

   | LED | Meaning |
   |---|---|
   | green | ≥ 3.7 V |
   | yellow | 3.4–3.7 V |
   | red | < 3.4 V |
   | short red flash | no battery |
   | magenta | > 4.3 V: a fault |

   If D6/D7 are wired, a second flash follows: blue = charging, cyan = charged.
4. **Leave USB in the Nano with S1 ON for a few minutes.** VBAT must **not**
   creep above 4.2 V. If it does, D1 is missing or shorted and USB is charging
   the cell.

| Problem | Likely cause / fix |
|---|---|
| `[FAIL] A6 at full scale` | R9 (A6 → GND) is missing. Never put more than 3.3 V on A6. |
| `[FAIL] VBAT above 4.3 V` | The divider isn't 100k/100k, or the cell is being charged through VIN (no D1, or D1 shorted). |
| Board does not start on battery | Rev1 board without the boost module, D1 reversed, S1 wired wrong, or the cell is deeply discharged. |
| Board restarts when BLE or the display turns on | The cell is nearly empty (below ≈ 3.65 V the 3V3 rail starts to sag), or a poor breadboard contact in the VIN/GND path. |
| Charge state shows "both LOW" | No charger input (the pins can clamp), or CHRG/STDBY are swapped. Check which LED pad goes to which pin. |

---

## Step 11 — Bluetooth

**Wire:** nothing.
**Run:** `09_BLE_Test`.

1. Install **nRF Connect for Mobile** (Android/iOS) or any "BLE UART" terminal
   app.
2. Scan and connect to **MM-BLE-Test-XXXX**. The RGB LED goes from blinking
   blue to solid blue.
3. Enable notifications on the TX characteristic (`6E400003-…`). A welcome line
   arrives.
4. Write `ping` to RX (`6E400002-…`) and receive `pong`. Any other text is
   echoed back.
5. `flood` reports the throughput. ≥ 2 kB/s is fine for live data.
6. Text typed into the Serial Monitor appears on the phone.

| Problem | Likely cause / fix |
|---|---|
| Not found in the scan | Make sure the phone's Bluetooth and location permission are on. Power-cycle the board. Some phones hide unnamed devices: look for the NUS service UUID. |
| Disconnects, poor RSSI (< −80 dBm at 1 m) | The antenna end of the Nano (opposite USB) is covered by the cell, metal or your hand. |

---

## Step 12 — MachineMedic firmware and self-test

1. **Upload the firmware** as described in `firmware/README.md`.
2. **Check the first boot.** The splash screen appears, then the dashboard.
3. **Run the self-test:** **Tools ▸ Self-test**, or send `selftest` in the
   Serial Monitor. Each item shows PASS, WARN or FAIL with a short detail:
   Display, ADXL345, IMU, Environment, PDM mic, External mic, Battery, Encoder,
   BLE, Flash. Fix every FAIL with the step above that covers that part. A WARN
   on "External mic" means the mic module is not detected (check AO).
4. **Calibrate:**
   * **Calibration ▸ Battery:** enter the voltage your meter shows at OUT+.
   * **Calibration ▸ Accel flat:** place the sensor flat and still.
   * **Calibration ▸ Ext mic SPL:** only with a 94 dB calibrator or a reference
     sound level meter.
5. **Connect the desktop app** over USB or BLE (`desktop/README.md`). The live
   view must update.

---

## Step 13 — Into the case

Only move the electronics into the case once Steps 1–12 pass on the
breadboard. Follow `hardware/README.md` §8 (assembly order) and
`hardware/enclosure/README.md`:

* captive M5 nut in the floor pocket (epoxy),
* KS0012 bonded and bolted on the central boss: **Z through the nut, X marked
  on the case along the shaft**,
* perfboard with the Nano in a socket,
* silicone wires, heat-shrink, cell padded and away from the antenna,
* the display behind the window of the **cover** (`Cover V5.STL`) and the
  encoder in the front wall; check both openings against your parts first
  (`hardware/README.md` §7.1).

**After assembly**, repeat the quick checks:

1. **Before the first power-up**, check continuity 3V3↔GND and VIN↔GND for
   shorts.
2. **Self-test** (Step 12.3).
3. **`04` live values:** Z ≈ +1 g with the case standing on its floor.
4. **Mic:** the module is detected, and a whistle shows its pitch.
5. **BLE range** with the cover fitted.
6. **Bump test:** screw the device onto a test machine and run **Tools ▸ Bump
   test**. This shows the case's own resonances, and the firmware uses them.

When all of that passes: well done. Read `firmware/README.md` for how to
measure, and `docs/diagnostics.md` for what the findings mean.
