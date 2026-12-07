# MachineMedic hardware

MachineMedic is a handheld vibration and acoustic condition monitor. It screws
onto a machine through a nut in its floor and senses with:

* an **ADXL345** accelerometer bonded above that nut,
* an external **KY-037-type microphone module** (electret capsule) on short leads,
* the onboard sensors of an **Arduino Nano 33 BLE Sense**.

It shows its results on a **1.44" colour TFT** (ST7735S, 128 × 128; a 1.3"
I²C OLED works as the alternative) and is driven by a **KY-040 rotary
encoder**. It runs from a **1200 mAh Li-ion cell** that a **TP4056 USB-C module**
charges.

> **Single source of truth:** `firmware/MachineMedic/src/config/BoardConfig.h`.
> Every pin, value and drawing in this folder follows it. If anything here ever
> disagrees with that file, the file wins. Please open an issue when that happens.

| File | Contents |
|------|----------|
| [`wiring-diagram.svg`](wiring-diagram.svg) | Breadboard-style wiring for every module and every wire, with colours, a pin map and the expected voltages. The desktop app shows the same file (`desktop/assets/wiring-diagram.svg`). |
| [`schematic.svg`](schematic.svg) | Schematic with standard symbols and net labels: power path, battery sense, mic front-end, modules, optional extras. |
| [`BOM.csv`](BOM.csv) | Bill of materials (the same as the table below). |
| [`tools/`](tools/) | Python generators for both SVGs (`gen_wiring.py`, `gen_schematic.py`). Edit and re-run them rather than hand-editing the SVGs, then copy the wiring diagram to `desktop/assets/` (the two copies must stay identical). |
| [`enclosure/`](enclosure/README.md) | 3D-printed case and cover (STL + SolidWorks), renders, print settings. The cover has the display window (section 7.1). |
| `../firmware/hardware-tests/` | Stand-alone test sketches for the bring-up, `01_I2C_Scanner` … `09_BLE_Test` (`02b_TFT_Test` and `02c_TFT_Hello` for the TFT, `02_OLED_Test` for the OLED). |
| [`../docs/bring-up.md`](../docs/bring-up.md) | Step-by-step bring-up guide that uses those sketches. |

![Wiring diagram](wiring-diagram.svg)

---

## 1. Block diagram

```
                      USB-C 5 V (charger)
                             |
   BT1 1S Li-ion  ===  U5 TP4056 + DW01A          (OUT+ = B+, OUT- = system GND)
   1200 mAh            OUT+ --- S1 ---+--- D1 Schottky ---> VIN   U1 Nano 33 BLE Sense
                                VBAT_SW |                         (MP2322 -> 3V3)
                                        +-- 100k/100k --> A6        |
                                                                    | 3V3 (output, all modules)
   KY-040 encoder  --- CLK D2, DT D3, SW D4 ----------------------->|
   1.44" TFT ST7735S --- CLK D13, DIN D11, CE D10, DC D9, RST D8 -->|  Wire1 (internal):
                         BL <- R11 100R <- A3 (PWM)                 |   IMU, env. sensors
   KS0012 ADXL345 (0x53) --- SDA A4 / SCL A5 (Wire, 400 kHz) ------>|
   (alternative display: 1.3" OLED on the same I2C pins, 0x3C)      |
   KY-037 mic module AO -> R3 1k -> A0 (Direct; or circuit A0-A2)    | PDM mic (onboard)
   optional: buzzer D5, charge status D6/D7                         |  BLE (NUS) + USB
```

## 2. Bill of materials

Buy the **Rev2** Nano (ABX00069/ABX00070) if you can. A Rev1 board works too,
but it needs a 5 V boost module (U6) instead of D1 (see section 4.3).
"optional" parts can be left out. The firmware ignores them until you enable
them in the settings.

<!-- BOM:BEGIN (generated from BOM.csv) -->
| Ref | Qty | Part | Value / spec | Rating | Type / dielectric | Package | Required | Notes |
|---|---|---|---|---|---|---|---|---|
| U1 | 1 | Arduino Nano 33 BLE Sense Rev2 | ABX00069 (ABX00070 = with headers) | 3.3 V I/O | nRF52840 board | Nano | yes | Rev1 (ABX00031) also works but needs U6 instead of D1; identify with 01_I2C_Scanner (BMI270 0x68 = Rev2) |
| U2 | 1 | ADXL345 accelerometer module | Keyestudio KS0012 (5-pin: 3.3V SDA SCL GND +5V) | 3.3 V | I2C module | module | yes | I2C only, address 0x53; "3.3V" pin to 3V3, "+5V" unconnected; an 8-pin GY-291 board may be used on SPI only together with the OLED (U3B): the TFT takes the SPI pins |
| U3 | 1 | TFT display 1.44 in 128x128 colour | ST7735S, SPI, 8-pin "Nokia 5110" footprint (RST CE DC DIN CLK VCC BL GND) | 3.3 V | SPI module | module | yes | Write-only, used when no OLED answers at boot; labels may read CS / A0 / SDA / SCK / LED; BL via R11 to A3 (backlight PWM); variants A-D: Display > Driver or hold the knob at power-on |
| U3B | 1 | OLED display 1.3 in 128x64 (alternative to U3) | SH1106 (SSD1306 selectable) I2C 4-pin | 3.3 V | I2C module | module | alternative | Instead of U3; address 0x3C; pin order varies (GND-VCC-SCL-SDA or VCC-GND-SCL-SDA): wire by the labels |
| U4 | 1 | Rotary encoder module | KY-040 (CLK DT SW + GND) | 3.3 V | module with 10k pull-ups on CLK/DT | module | yes | "+" to 3V3 only; SW has no pull-up (firmware uses INPUT_PULLUP) |
| U5 | 1 | Li-ion charger module | TP4056 USB-C with DW01A + FS8205A protection | 5 V in / 1 A charge | module | module | yes | Charge current set by RPROG 1.2k = 1 A; 2k gives ~580 mA (gentler for 1200 mAh); charge from a 5 V 1 A adapter |
| U6 | 1 | 5 V boost converter module | fixed 5 V or MT3608 set to 5.0 V | ≥ 300 mA out | DC-DC module | module | Rev1 only | Rev1 boards only (MPM3610 needs ≥ 4.5 V on VIN): VBAT_SW → IN+; OUT+ → VIN; replaces D1. Set and check 5.0 V BEFORE connecting the Nano |
| BT1 | 1 | Li-ion / LiPo cell 1S | 3.7 V 1200 mAh | 1C discharge | Li-ion polymer | pouch + JST-PH 2.0 | yes | Check the JST polarity with a meter before plugging it into the TP4056 (no reverse protection) |
| S1 | 1 | Slide switch SPDT | e.g. SS12D00G3 | ≥ 0.5 A / 12 V | slide (SPDT used as on/off) | THT 2.54 mm | yes | High-side power switch: OUT+ → COM (middle pin), one outer throw → VBAT_SW, other throw unused |
| D1 | 1 | Schottky diode | 1N5817 (or SS14) | 20 V / 1 A (SS14: 40 V / 1 A) | Schottky | DO-41 (SS14: SMA) | yes | MANDATORY: anode VBAT_SW, cathode (stripe) to VIN. Blocks the Nano's USB from charging the cell |
| D2 | 1 | Schottky diode | 1N5817 (or SS14) | 20 V / 1 A | Schottky | DO-41 | optional | Run from the charger: anode TP4056 IN+ (5 V) → cathode VIN |
| D3 | 1 | Schottky diode | BAT85 / BAT54 / 1N5817 | 30 V / 200 mA | Schottky small signal | DO-35 / SOT-23 | optional | Charge status: cathode at TP4056 CHRG (IC pin 7) → anode to D6 |
| D4 | 1 | Schottky diode | BAT85 / BAT54 / 1N5817 | 30 V / 200 mA | Schottky small signal | DO-35 / SOT-23 | optional | Charge status: cathode at TP4056 STDBY (IC pin 6) → anode to D7 |
| MK1 | 1 | Microphone sound sensor module | KY-037 type (4 pins: AO G + DO; electret capsule + LM393 comparator) | 3.3 V (sold as 5 V) | module | module | yes | Input = Direct (default): "+" → R1 → 3V3 (C1 at the module), "G" → GND, "AO" → R3 → A0 (C3 to GND at A0), "DO" not connected; four bare wires work but are far noisier. With the optional mic circuit: "+" → MICVCC, "AO" → TIP. 3.3 V, never 5 V; on short leads, not on the case; trimmer: AO DC about 1-1.5 V with the DO LED fully off |
| BZ1 | 1 | Passive piezo buzzer | 12 mm piezo transducer (no built-in oscillator) | 3-5 V | piezo (capacitive) | THT | optional | D5 via R10 to BZ1 + ; BZ1 - to GND; enable Alarms > Buzzer. A magnetic 16 Ω "passive buzzer" stays within the pin limit with R10 but is quiet (use a transistor for it) |
| R1 | 1 | Resistor | 100 Ω | 0.25 W 1 % | metal film | THT | recommended | Direct: 3V3 → R1 → module "+" (noise filter with C1). Mic circuit: 3V3 → MICVCC = module "+". The module draws a few mA, so not 1 kΩ |
| R3 | 1 | Resistor | 1 kΩ | 0.25 W 1 % | metal film | THT | recommended | Direct: module "AO" → R3 → A0 (anti-alias filter with C3). Mic circuit: C2 → A0 (protects A0 from connect steps) |
| R4 | 1 | Resistor | 100 kΩ | 0.25 W 1 % | metal film | THT | optional | Mic circuit (Input = Circuit): A0 → MID (DC bias of the signal input) |
| R5 | 1 | Resistor | 47 kΩ | 0.25 W 1 % | metal film | THT | optional | Mic circuit (Input = Circuit): 3V3 → MID (mid-rail divider) |
| R6 | 1 | Resistor | 47 kΩ | 0.25 W 1 % | metal film | THT | optional | Mic circuit (Input = Circuit): MID → GND (mid-rail divider) |
| R7 | 1 | Resistor | 100 kΩ | 0.25 W 1 % | metal film | THT | optional | Mic circuit (Input = Circuit): TIP (module AO) → A2 (module sense) |
| R8 | 1 | Resistor | 100 kΩ | 0.25 W 1 % | metal film | THT | yes | VBAT_SW → A6 (battery divider top) |
| R9 | 1 | Resistor | 100 kΩ | 0.25 W 1 % | metal film | THT | yes | A6 → GND (battery divider bottom) |
| R10 | 1 | Resistor | 330 Ω | 0.25 W 5 % | metal film | THT | optional | D5 → buzzer: limits the pin current to < 10 mA (Nano limit 15 mA per pin), even with a 16 Ω magnetic buzzer |
| R11 | 1 | Resistor | 100 Ω | 0.25 W 5 % | metal film | THT | yes | A3 → TFT BL: limits the pin current if the module's BL pin feeds the LED directly (most modules switch it with a transistor); see docs/bring-up.md step 4 |
| C1 | 1 | Capacitor | 10 µF | ≥ 10 V (105 C) | aluminium electrolytic or tantalum - NOT X5R/X7R | THT radial | recommended | Direct: across module "+" and "G", soldered at the module, + to "+". Mic circuit: MICVCC → GND, + to MICVCC |
| C2 | 1 | Capacitor | 1 µF | ≥ 50 V | FILM (PET / MKT / PPS) | THT box 5 mm | optional | Mic circuit (Input = Circuit): TIP → X (audio coupling); must be film |
| C3 | 1 | Capacitor | 1 nF | 50 V | C0G / NP0 ceramic (or film) | THT 2.54 mm | recommended | Direct: A0 → GND at the A0 pin (anti-alias pole with R3 and the bias resistor of the module, about 15-50 kHz). Mic circuit: A0 → MID (~14 kHz with R3 and a 10 kΩ bias resistor) |
| C4 | 1 | Capacitor | 10 µF | ≥ 10 V (105 C) | aluminium electrolytic or tantalum - NOT X5R/X7R | THT radial | optional | Mic circuit (Input = Circuit): MID → GND; + to MID |
| C5 | 1 | Capacitor | 100 nF | 50 V | ceramic (X7R is fine: DC only) | THT 2.54 mm | optional | Mic circuit (Input = Circuit): A2 → GND (module sense filter) |
| C6 | 1 | Capacitor | 100 nF | 50 V | ceramic (X7R is fine: DC only) | THT 2.54 mm | yes | A6 → GND (battery sense filter) |
| HW1 | 1 | Hex nut | M5 (DIN 934 8 mm AF) or to suit the machine stud | - | steel | - | yes | Captive measuring nut in the case floor pocket (8.3 mm AF x 6 mm); bond with epoxy |
| HW2 | 5 | Heat-set insert | M3 (for a 4.5 mm hole) | - | brass | - | optional | 4 corner posts (the cover screws onto them) + 1 central boss (KS0012 mounting) |
| HW3 | 1 | Screw | M3 x 6 (+ washer) | - | steel | - | optional | KS0012 to the central boss insert |
| HW4 | 1 | Two-part epoxy | 5-minute or slower | - | adhesive | - | yes | Nut in the pocket; KS0012 bonded flat to the boss (no foam tape or hot glue) |
| HW5 | 1 | Enclosure | Case V4.STL + Cover V5.STL printed in PETG (or ABS/ASA) | - | 3D print | - | yes | Case with a screw-on cover; the cover has a 35 x 33 mm display window (check it against your module). 3+ perimeters, 30-40 % infill; see hardware/enclosure/README.md |
| HW6 | 4 | Screw | M3 x 8-12 | - | steel | - | optional | Cover (5 mm thick) to the corner-post inserts (HW2) |
| HW7 | 4 | Screw + nut | M2 x 6-8 (check the holes of your display module) | - | steel or nylon | - | optional | Display module behind the window in the cover |
| W1 | 1 | Solderless breadboard | 830 tie points | - | - | - | yes | For the bring-up before assembly |
| W2 | 1 | Jumper wire set | male-male and male-female (about 40 + 10) | - | - | - | yes | Breadboard wiring; use the colours of the wiring diagram where you can |
| W3 | 8 | Hook-up wire | 26 AWG (0.14 mm²) silicone; red black orange green light-green yellow purple brown | - | stranded | 1 m each | yes | Final wiring inside the case (flexible: survives vibration) |
| W4 | 1 | 4-core flexible cable | 26-28 AWG | - | stranded | ~15 cm | yes | Nano ↔ KS0012 (3V3 SDA SCL GND); strain-relieve it |
| W5 | 1 | Heat-shrink tubing assortment | 1.5 / 2.5 / 3.2 mm 2:1 | - | polyolefin | - | yes | Insulate every soldered joint; cover D1 and the divider |
| W6 | 2 | Male pin header strip | 1 x 40 2.54 mm | - | - | THT | yes | For modules that ship without headers |
| W7 | 2 | Female header | 1 x 15 2.54 mm | - | - | THT | yes | Socket for the Nano on the perfboard (keeps it replaceable) |
| W8 | 1 | Perfboard / stripboard | 50 x 70 mm 2.54 mm grid | - | FR4 | - | yes | Power distribution (and the optional mic circuit) in the final build |
| W9 | 1 | JST-PH 2.0 pigtail | 2-pin | - | - | - | optional | If the cell connector must be extended to the TP4056 |
| W10 | 1 | Foam pad / Kapton tape | - | - | - | - | yes | Hold and insulate the cell; insulate the module undersides |
<!-- BOM:END -->

**Not on the list: tools.** You also need a multimeter with a diode test and a
continuity beeper, a soldering iron (temperature-controlled), solder, flush
cutters, a wire stripper and a heat gun or lighter for the heat-shrink.

**Microphone capacitors.** Pick them by type, not just by value. C1, C2, C3 and
C4 sit directly in the microphone path of an instrument that is bolted to a
vibrating machine. X5R/X7R ceramics are piezoelectric: they turn vibration into
millivolts of fake "sound". So use:

* electrolytic or tantalum for the 10 µF parts (C1, C4),
* film for C2,
* C0G/NP0 for C3.

C5 and C6 only carry DC, so any ceramic is fine there.

---

## 3. Pin map

This table is identical to `BoardConfig.h`. Only 3V3 and GND power the modules;
the Nano's "+5V" pin stays unused.

| Nano pin | nRF52840 | Signal (BoardConfig) | Connects to | Wire colour |
|----------|----------|----------------------|-------------|-------------|
| **3V3** | – | 3.3 V output | 3V3 rail: TFT VCC, KS0012 "3.3V", KY-040 "+", R1 → KY-037 "+" (and R5 with the mic circuit) | red |
| **GND** (×2) | – | ground | GND rail, TP4056 OUT− | black |
| **VIN** | – | supply input | D1 cathode (stripe); D1 anode = VBAT_SW | orange |
| **A0** | P0.04 / AIN2 | `MM_PIN_XMIC_SIG` | KY-037 "AO" via R3 1k, C3 1 nF to GND (Direct); with the mic circuit: the signal via R3 1k | purple |
| A1 | P0.05 / AIN3 | `MM_PIN_XMIC_REF` | free (Direct); with the mic circuit: MID (47k/47k + 10 µF) | purple |
| A2 | P0.30 / AIN6 | `MM_PIN_XMIC_BIAS` | free (Direct); with the mic circuit: TIP (module AO) via R7 100k, C5 100 nF to GND | purple |
| **A3** | P0.29 | `MM_PIN_TFT_BL` | TFT "BL" via R11 100 Ω (backlight PWM) | teal |
| **A4** | P0.31 | SDA (Wire) | KS0012 SDA (and the OLED, if you use one) | dark green |
| **A5** | P0.02 | SCL (Wire) | KS0012 SCL (and the OLED, if you use one) | light green |
| **A6** | P0.28 / AIN4 | `MM_PIN_BATT` | divider R8/R9 100k/100k + C6 100 nF | brown |
| **D2** | P1.11 | `MM_PIN_ENC_A` | KY-040 CLK | yellow |
| **D3** | P1.12 | `MM_PIN_ENC_B` | KY-040 DT | yellow |
| **D4** | P1.15 | `MM_PIN_ENC_SW` | KY-040 SW (internal pull-up, active LOW) | yellow |
| D5 | P1.13 | `MM_PIN_BUZZER` | optional passive piezo buzzer (via R10 330 Ω) | grey |
| D6 | P1.14 | `MM_PIN_CHG_STAT` | optional TP4056 CHRG via Schottky D3 | grey |
| D7 | P0.23 | `MM_PIN_CHG_DONE` | optional TP4056 STDBY via Schottky D4 | grey |
| **D8** | P0.21 | `MM_PIN_TFT_RST` | TFT "RST" | teal |
| **D9** | P0.27 | `MM_PIN_TFT_DC` | TFT "DC" (data / command) | teal |
| **D10** | P1.02 | `MM_PIN_TFT_CS` | TFT "CE" (chip select) | teal |
| **D11** | P1.01 | COPI | TFT "DIN" | teal |
| **D13** | P0.13 | SCK (+ yellow LED) | TFT "CLK" | teal |
| D0, D1, D12, A7 | | free | for your own extensions | |

**TFT pin labels differ between vendors:** CS = CE, A0 or RS = DC, SDA = DIN,
SCK = CLK, LED = BL. Wire by the labels printed on your module.

**With the OLED instead of the TFT,** D8–D11, D13 and A3 are free, and an 8-pin
GY-291 ADXL345 may then use SPI: CS → D10, SDO → D12, SDA → D11, SCL → D13,
INT1 → D9 (optional), `adxl.bus` = SPI. With the TFT the ADXL345 must use I²C;
the firmware then only looks for it there.

The onboard parts need no wiring:

* the IMU (LSM9DS1 on Rev1, BMI270 + BMM150 on Rev2),
* the environmental sensors,
* the APDS-9960,
* the PDM microphone.

All of these sit on the internal bus `Wire1` or have their own pins.

---

## 4. Power

### 4.1 Topology (Rev2 board)

```
 BT1 ── B+ │ TP4056 │ OUT+ ── S1 ── VBAT_SW ──►|── VIN (Nano)      D1 = 1N5817 / SS14
 BT1 ── B− │ module │ OUT− ── GND (Nano GND = system ground)      anode VBAT_SW, stripe → VIN
                              VBAT_SW ── R8 100k ──┬── A6
                                                   ├── R9 100k ── GND
                                                   └── C6 100 nF ── GND
```

* **D1 is mandatory.** The Nano feeds its own USB VBUS to the VIN pin through an
  onboard Schottky diode, so VIN sits at about 4.6–4.8 V while USB is plugged in.
  Without D1 that voltage would charge the cell through VIN with no current or
  voltage control. With D1 fitted the cell can never be back-fed, and the
  laptop's USB is never loaded by the cell.
* **Take power from OUT+/OUT−, never from B−.** OUT+ is the same node as B+. The
  DW01A/FS8205A protection switches the *low* side, between B− and OUT−. So the
  system ground must be **OUT−**. Connecting a module to B− would bypass the
  over-discharge and over-current protection.
* **Switch the + side.** S1 sits in the **+** line, which lets the cell charge in
  either switch position. Don't switch the ground: with two USB cables plugged
  in, the grounds would join through the laptop and a low-side switch would not
  turn the device off.
* **Sense the cell on VBAT_SW, before D1.** A6 then always reads the cell, even
  with USB plugged in. With S1 OFF it reads ~0 V, which the firmware reports as
  "switch off / no battery" (`MM_BATT_PRESENT_MIN_V` = 2.5 V).
* **Read A6 against the 0.6 V reference.** The firmware uses the internal 0.6 V
  reference (0–3.6 V range), so the reading doesn't depend on the 3V3 rail. It
  then multiplies by `MM_BATT_DIVIDER` = 2.0. To fine-tune that ratio, measure
  the cell with a meter and enter the value in **Calibration ▸ Battery**.

### 4.2 Optional extras

* **D2 (run from the charger).** A second Schottky from TP4056 IN+ (5 V) to VIN.
  While the charger is plugged in, VIN ≈ 4.7 V and D1 is reverse-biased. The
  Nano then runs from the charger, and the cell charges unloaded with a clean
  C/10 termination. Without D2 the ~25 mA load stays on the cell during charging.
  That is acceptable, because it is far below the 100 mA termination current,
  but it causes small recharge cycles once the cell is full. **Side effect of
  D2:** S1 only switches the battery path, so with D2 fitted the device runs
  whenever the charger is plugged in, even with S1 OFF. If it must stay off
  while charging, use a DPDT switch that breaks both the D1 and the D2 path.
* **D3/D4 (charge status).** These put the TP4056 charge status on the display. The
  CHRG (IC pin 7) and STDBY (IC pin 6) outputs are open-drain, and their LEDs are
  fed from 5 V, so **never connect those pads straight to a Nano pin**. Use one
  small Schottky per line, cathode at the TP4056 and anode at D6/D7. The firmware
  reads them with INPUT_PULLUP, active LOW. Then enable **Power ▸ Charge pins**.
* **Charge current.** RPROG on the module sets it. The usual 1.2 kΩ gives 1 A,
  which is 0.83 C for a 1200 mAh cell. That works with most cells but makes the
  module warm inside a case. Replacing RPROG with **2 kΩ** gives about 580 mA, a
  gentler ≈ 2.5 h charge. Charge from a 5 V adapter rated 1 A or more; a USB 2.0
  laptop port only provides 500 mA.

### 4.3 Rev1 boards (MPM3610 regulator)

The Rev1 regulator (MPS MPM3610) only starts at about 3.9 V and is specified
from 4.5 V. Through a Schottky it would almost never start from a Li-ion cell.
On a **Rev1** board, **replace D1 with a 5 V boost module (U6)**:

* VBAT_SW → boost IN+
* boost OUT+ → Nano VIN
* boost IN− and OUT− → GND

The boost converter's own output rectifier blocks reverse current, and its
5 V output keeps the Nano's internal USB diode reverse-biased. Set and check
5.0 V on the module **before** you connect the Nano.

**Which revision do I have?**

* **Upload `01_I2C_Scanner`.** "BMI270 @ 0x68" means **Rev2**; "LSM9DS1 @ 0x6B"
  means **Rev1**.
* **Or look at the regulator.** Rev1 has one 3 × 5 mm MPM3610 module with no
  separate inductor. Rev2 has a tiny 1.5 × 2 mm MP2322 with a separate small
  inductor beside it.

### 4.4 Behaviour over the discharge (Rev2, with D1 ≈ 0.25 V)

| Cell voltage | What happens |
|--------------|--------------|
| 4.2–3.7 V | 3V3 regulated at ≈ 3.26 V (the MP2322's feedback divider; 3.2–3.3 V on a meter) |
| below ≈ 3.65 V | the MP2322 runs out of headroom and 3V3 starts to track ≈ 0.97 × VIN, about 3.05 V at the 3.4 V cut-off. The ADXL345 is specified down to 2.0 V; most display modules keep working near 3.0 V, but check yours at the cut-off (a dim or blank screen there means raising `pwr.cutoff`). |
| 3.50 V | low-battery warning on the display (cut-off + 0.1 V) |
| **3.40 V** | after 10 s below the cut-off the firmware enters deep sleep (System OFF) (**Power ▸ Cut-off**, `pwr.cutoff`, adjustable 3.0–3.7 V) |
| ≈ 2.9 V | the Nano's regulator stops (VIN ≈ 2.63 V) |
| 2.4 V | the DW01A disconnects the cell. It only recovers when a charger is connected. This is the last line of defence, not a normal operating point. |

### 4.5 Battery life

| Load (3V3 rail, estimates — measure yours) | mA |
|---|---|
| Nano 33 BLE Sense running DSP + BLE connected (power LED off) | 10–15 |
| 1.44" TFT: controller + backlight at full brightness (module dependent) | 15–30 |
| (or the 1.3" OLED: typical screen, contrast ~200) | (6–12) |
| onboard sensors + PDM mic | ≈ 1.5 |
| ADXL345, KY-040 pull-ups, mic bias, dividers | ≈ 1 |
| **Total** | **≈ 30–45 with the TFT, plan with 35 mA (≈ 20–30 with the OLED)** |

At **~35 mA** the 1200 mAh cell lasts about **29 hours** (85 % usable down to
the 3.4 V cut-off), about 1–1.5 days of continuous recording; with the OLED
(~25 mA) about 40 hours. The display is the biggest variable: the TFT
backlight follows **Display ▸ Contrast**, **Dim** cuts it to 1/16 and **Off**
switches it off, so the timeouts add many hours. With S1 OFF only the DW01A
(3–6 µA) and the TP4056 (< 2 µA) draw from the cell. Store the device switched
OFF and top it up every few months.

---

## 5. Microphone: the KY-037 module

**The module.** A KY-037-type sound sensor: an electret capsule with its own
bias resistor, and an LM393 comparator that only drives DO and its second LED.
**AO is the capsule itself**: the sound as a few millivolts on a DC level, with
no amplifier. Power it from **3.3 V**: it is sold as a 5 V module, but at 5 V
AO and DO would exceed the Nano's 3.3 V limit. DO stays unconnected; the
firmware does not use it. There are two ways to connect it, chosen with
**Sensors ▸ External mic ▸ Input** (`xmic.input`).

### 5.1 Direct (the default): AO straight to A0

| Module pin | Nano | Noise filter (recommended) |
|---|---|---|
| **+** | 3V3 | through **R1 100 Ω**; **C1 10 µF** from "+" to "G" (+ leg on "+"), soldered at the module |
| **G** | GND | |
| **AO** | A0 | through **R3 1 kΩ**; **C3 1 nF** ceramic from A0 to GND, at the Nano's A0 pin |
| **DO** | nothing | |

A1 and A2 stay free. The four bare wires work too, but fit the four filter
parts (all in the BOM): without them the external mic is far noisier than the
onboard one.

**Why the filter.** AO is the capsule's bias node: the capsule draws a nearly
constant current through the module's bias resistor, so AO = "+" − that
resistor's voltage, and **every wiggle on the module's "+" appears on AO at
full size**. The sound itself is only about 0.1–1 mV at AO. On top of 3V3's own
ripple, the module adds noise: its LM393 chatters whenever its input sits near
the trimmer's threshold, and its current steps flow through the supply wires.
Most of this is far above the audio band (hundreds of kHz to MHz), but the
converter samples whatever is on A0 at that instant, so all of it **folds into
0–16 kHz as white noise**. A test recording made this way had about 70 counts
RMS of white noise in a quiet room, about 100 times the onboard microphone's
floor; a good hookup reads a few counts.

* **R1 + C1** (corner about 160 Hz) keep the supply ripple and the module's
  own current steps off "+": C1 supplies them locally.
* **R3 + C3** form an anti-alias low-pass in front of A0 (with the module's
  bias resistor about 15–50 kHz): noise at 1 MHz is cut by 25 dB or more
  before it can fold. C3 also feeds the converter's sampling capacitor, so the
  source impedance stops mattering.
* R1 drops a few tenths of a volt (the module draws a few mA): set the trimmer
  again afterwards.

**How it is read.** A0 single-ended with the nRF52840 SAADC. Before every
record the firmware picks the input range (0.6 V / gain, from 0–0.15 V up to
0–3.6 V) that still leaves 0.3 V above AO's DC level, records, and subtracts
the record's mean (AO's DC). Every sample is the average of 4 conversions
taken back to back (8 at 16 / 20 kHz, 16 at 8 kHz): that halves folded
wideband noise and costs the band less than 1.5 dB at 16 kHz. It helps, but
it is no substitute for the filter. The module is detected by reading A0 with
the SAADC's internal pull-down: an open input reads about 0 V.

**Trade-offs** against the circuit in 5.2:

* **Resolution.** One count of the 12-bit converter is range / 4096, so a lower
  AO level gives a finer range. Set the trimmer so AO sits at about
  **1–1.5 V**:

  | AO DC level | Range | 1 count |
  |---|---|---|
  | 0.5 V | 0–1.2 V | 0.29 mV |
  | 1.0 V | 0–1.8 V | 0.44 mV |
  | 1.5 V | 0–2.4 V | 0.59 mV |
  | 2.0 V | 0–3.0 V | 0.73 mV |
  | 2.5 V | 0–3.6 V | 0.88 mV |

  The circuit at ×4 resolves 0.073 mV, 4 to 12 times finer: quiet bearings
  show up earlier with it. Loud machines are fine either way.
* **Supply noise.** The capsule's bias comes from 3V3: without R1 + C1, ripple
  from the radio and the regulator lands in the signal.
* **Anti-alias filter.** R3 + C3 is a single pole, the circuit has more
  filtering and a reference that moves with 3V3. Without R3 + C3 there is no
  filter at all (see "Why the filter").

**Setting up the module.**

* **Trimmer.** On these boards the blue trimmer can shift AO's DC level. Set
  it to about **1–1.5 V** (measure AO to GND, or run `05_ExternalMic_Test`).
  Not much lower: the capsule needs some voltage to work.
* **DO LED.** The second (DO) LED must stay **fully off**, also with loud
  sound. When it is dim or flickers, the comparator is chattering right at its
  threshold, and that shows up as broadband hiss; when it switches, the signal
  gets a thump. If the window of 1–1.5 V puts it at its threshold, give the
  LED priority: the range adapts to any AO level from about 0.5 to 2.5 V.
* **Mounting.** On short leads (≤ 20 cm, AO twisted with G), aimed at the spot
  you measure, **not on the case**: the case is bolted to a vibrating machine,
  and a board-mounted capsule hears that vibration as sound.

**Module detection (A0 with the pull-down).**

| A0 voltage | Meaning |
|---|---|
| < 0.30 V | module not connected |
| 0.30–3.25 V | module connected; about 1–1.5 V is ideal |
| > 3.25 V | AO at the rail: no capsule current (capsule or module fault) |

**Calibrate** with **Calibration ▸ Ext mic SPL**: the capsule's sensitivity
and the module's bias resistor are unknown. The level stays calibrated when
the range changes, because the firmware corrects for the range of every
record.

### 5.2 Optional: the mic circuit (Input = Circuit)

For about ten times finer resolution, a filtered supply and an anti-alias
filter, connect the module through this network and set **Input** to
**Circuit**. All its parts are "optional" in the BOM.

```
 3V3 ─R1 100R─┬─ MICVCC ──────── module "+"         module "G" → GND, "DO" not connected
              C1 10µF (+)
              elec./tant.        module "AO" = TIP ──C2 1µF FILM── X ─R3 1k─┬── A0  (SAADC AIN2, +)
              GND                      │                                     ├─R4 100k──┐
                                       ├─R7 100k─┬── A2 (AIN6)               └─C3 1nF C0G─┤
                                       │         C5 100 nF → GND                         MID ── A1 (AIN3, −)
                                                                3V3 ─R5 47k─ MID ─R6 47k─ GND
                                                                             MID ─C4 10µF (+)─ GND
```

**How it is read.** The firmware reads the mic **differentially**, A0 − A1, with
the nRF52840 SAADC. It uses the internal 0.6 V reference and a gain of ×1, ×2
or ×4, so no op-amp is needed.

**Why each part is there:**

* **R1/C1** filter the module's supply (≈ 160 Hz corner) against BLE current
  steps and regulator ripple: the capsule's bias comes from that supply, so its
  noise would land in the signal. R1 is only 100 Ω because the module draws a
  few mA (its power LED and the comparator); 1 kΩ would drop most of the 3.3 V.
* **C2** is the AC coupling capacitor. It must be **film**.
* **R3** protects A0 from the step when AO is connected or disconnected.
  Without it, a 3 V → 0 V step would push A0 below GND through C2.
* **R3 and the module's bias resistor with C3** (1 nF C0G) form the anti-alias
  pole: ≈ 14 kHz with a 10 kΩ bias resistor. The module's value isn't
  published; with less the pole is higher, which is harmless.
* **R4** keeps A0 at MID for DC.
* **R5/R6/C4** make a quiet mid-rail. About 98 % of any noise on MID ends up in
  the result, because it is **not** common-mode, so keep C4 non-piezoelectric
  and the MID wiring short.
* **R7/C5** sense AO's DC level: that is how the firmware detects the module.

**Setting up the module** is as in 5.1, but AO can sit anywhere in about
1–3 V: the coupling capacitor removes the DC.

**Module detection (A2).**

| A2 voltage | Meaning |
|---|---|
| < 0.30 V | module not connected (nothing pulls TIP up) |
| 0.30–3.25 V | module connected; about 1–3 V is ideal |
| > 3.25 V | AO at the rail: no capsule current (capsule or module fault) |

The firmware ignores the mic for about 1 s after this state changes, while C2
settles. **Sensors ▸ External mic ▸ Mic detect** (`xmic.detect`) off records the
mic whatever A2 says.

**Headroom.** The capsule's sensitivity is unknown until you calibrate it with
**Calibration ▸ Ext mic SPL**. The figures below are for a typical −44 dBV/Pa
capsule (6.3 mV/Pa) with a 2.2 kΩ load; the module's bias resistor may be
larger, which gives proportionally more signal and earlier clipping.

| SAADC gain (`xmic.gain`) | Full scale | Sine clips at | Impulsive signals (crest 4) clip at | 1 LSB (12 bit) |
|---|---|---|---|---|
| **×4** (default) | ±150 mV | **≈ 118 dB SPL** | ≈ 110 dB SPL | 73 µV ≈ 55 dB SPL |
| ×2 | ±300 mV | **≈ 124 dB SPL** | ≈ 116 dB SPL | 146 µV ≈ 61 dB SPL |
| ×1 | ±600 mV | **≈ 130 dB SPL** | ≈ 122 dB SPL | 293 µV ≈ 67 dB SPL |

Near loud machines, impacts such as bearing defects or looseness clip ×4
first. The firmware counts clipped samples and warns you; switch to ×2 or ×1
when it does.

**Expected DC voltages.** At these test points, with 3V3 = 3.30 V:

| Test point | Expected |
|---|---|
| MICVCC (module "+") | ≈ 2.9–3.2 V (the module's few mA through R1) |
| TIP = AO (= A2) | ≈ 1–3 V with the module connected, ≈ 0 V with AO disconnected |
| MID (= A1) | 1.65 V (half of 3V3) |
| A0 | equal to MID within ≈ 20 mV (a 10 MΩ meter loads the 100k R4 slightly; `05_ExternalMic_Test` reads it without that error) |

---

## 6. Accelerometer: I²C (KS0012) or SPI (8-pin boards)

* **Keyestudio KS0012: I²C only.** It has only a 5-pin header (**3.3V SDA SCL GND +5V**). CS and SDO are strapped on the board, so its address is **0x53**.
  * **Wiring.** "3.3V" goes to 3V3, SDA to A4, SCL to A5. "+5V" stays
    unconnected.
  * **Bus.** It has `Wire` (400 kHz) to itself with the TFT; the OLED
    alternative shares it.
  * **Data rate.** At 400 kHz ADI recommends at most **800 Hz** output data
    rate, which is the firmware default and gives a 400 Hz bandwidth. That
    covers 1× to about 8× running speed at 3000 rpm.
  * **1600 Hz.** This rate is offered as *experimental*: overruns are detected
    and flagged.
  * **No interrupts.** No interrupt pins are broken out, so the firmware polls
    the 32-sample FIFO (40 ms at 800 Hz). It also sends the display one row at a
    time during a capture, so the FIFO never overflows.
* **8-pin GY-291-type boards (GND VCC CS INT1 INT2 SDO SDA SCL): SPI possible,
  but only with the OLED** (the TFT uses the SPI pins; with the TFT, wire them for I²C).
  * **Wiring.** CS→D10, SDO→D12, SDA→D11, SCL→D13, INT1→D9 (optional).
  * **Speed.** SPI mode 3, ≤ 5 MHz, up to **3200 Hz**.
  * **Bus setting.** Set **Sensors ▸ ADXL345 ▸ Bus** (`adxl.bus`) to SPI. Auto
    tries I²C 0x53, then 0x1D, then SPI.
  * **Yellow LED.** D13 is also the yellow LED, which lights or flickers during
    SPI traffic. That is harmless.
* **Resolution and noise.**
  * Full resolution gives 3.9 mg/LSB. At 1600/3200 Hz the lowest bit is always
    0 (7.8 mg).
  * Noise is 290 µg/√Hz on X/Y and **430 µg/√Hz on Z**, the axis through the nut.
    That is roughly 6 mg RMS on X/Y and 9 mg RMS on Z over 400 Hz.
  * Spectral averaging in the firmware lowers the floor of the spectrum.
* **Self-test.** **Sensors ▸ ADXL345 ▸ Self-test** and `04_ADXL345_Test` apply
  the datasheet limits scaled to VS = 3.3 V. The device must be stationary.

| Axis | Minimum change |
|---|---|
| X | ≥ +0.35 g |
| Y | ≤ −0.35 g |
| Z | ≥ +0.44 g |
* **Onboard IMU.** It sits on the Nano's PCB, not on the nut, so it is a
  secondary vibration channel. It is also used for tilt and the bubble level.

## 7. Mounting and orientation

1. **Bond the ADXL345 rigidly to the nut.**
   * Mount the KS0012 flat on the case's central boss, directly above the
     captive nut. The chip's **Z axis then goes through the nut**, perpendicular
     to the mounting face.
   * Bolt it through its mounting hole (M3 insert in the boss) and/or bond it
     with a thin layer of epoxy.
   * No foam tape, no hot glue, no loose cable pulling on it.
2. **Mark X on the case.** After mounting, draw the module's printed **X** arrow
   on the outside of the case. When you screw the device onto a machine, turn it
   so that **X points along the shaft** (axial) if you can. Y and Z are then
   radial. Set **Machine ▸ Axial axis** to match.
3. **Strain-relieve the sensor cable** (4-core, ~15 cm) so the harness adds no
   mass to the module and cannot whip against it.
4. **Keep the microphone off the case.** Run the mic module on short leads and
   hold or clamp it near the area of interest: a bearing housing, the pump
   casing. A module fixed to the vibrating case measures the case.
5. **Keep the onboard parts clear.** Leave the onboard PDM mic port open, and
   keep the Nano's antenna end away from the cell and any metal.

### 7.1 The case and its cover

The enclosure CAD in [`enclosure/`](enclosure/README.md) is a case
(`Case V4.STL`, `Case.SLDPRT`) with a screw-on cover (`Cover V5.STL`,
`Cover.SLDPRT`). The fit of the cover to the modules has **not been checked on
a built device**, so check each opening against your parts before you print:

* **Cover fixing.** The four corner posts have Ø 4.5 mm holes from the top,
  sized for **M3 heat-set inserts** (BOM HW2). The cover has Ø 3.5 mm holes
  over them and is screwed on with 4 × M3 (HW6).
* **Display.** The cover has a **35 × 33 mm window**. Mount the module behind
  it on its corner holes (usually M2, HW7; check your module). A small TFT
  looks best from one side: check which before you fix its angle.
* **Encoder.** A KY-040 bushing is M7. The cover has no opening for it; the
  front wall's 7.2 mm hole can take the bushing, held by the encoder's own nut
  and washer (`enclosure/README.md` lists the wall openings).
* **Other openings.** The back wall has two cut-outs. Check them against the
  slide switch, the TP4056 USB-C and the Nano's USB, and plan where the mic
  module's leads leave the case (a grommet). Keep the onboard PDM mic port
  open and the antenna end clear of metal.

On the bench, before the cover is fitted, keep the display and encoder on
short flexible leads and the cell and the bare modules away from conductive
surfaces.

## 8. Assembly order

1. **Breadboard everything first** (section 10). This needs no soldering except
   headers on modules that ship without them.
2. **Power section on perfboard.**
   * Fit D1, S1 and the divider R8/R9/C6.
   * Wire the TP4056 OUT+/OUT− to it.
   * Test it *without the Nano* (section 10.2).
3. **Mic front-end on the same perfboard.**
   * Keep it compact, away from the BLE antenna, and from the boost module on a
     Rev1 board.
   * Run its ground as **one wire** to a Nano GND pin. Don't daisy-chain it
     through the display or encoder grounds.
4. **Socket the Nano.** Use 2 × 15-pin female headers on the perfboard, so it
   stays replaceable and can be removed for tests.
5. **Fit the case hardware.** Epoxy the M5 nut into the floor pocket, then
   mount and bond the KS0012 on the boss (section 7).
6. **Wire the modules with silicone hook-up wire.** Use the diagram's colours
   and keep the SPI wires to the TFT and the I²C wires to the sensor short
   (≤ 20 cm).
7. **Firmware.**
   * Upload it (`firmware/README.md`).
   * Run **Tools ▸ Self-test**.
   * Calibrate: **Calibration ▸ Battery**, **Accel flat** (on a level surface)
     and, if you have a calibrator or a reference meter, **Ext mic SPL**.
8. **Plug in the cell last.** Pad it, route it away from screw tips, and fit
   the cover (section 7.1).

## 9. Soldering tips

* **Iron temperature.** 330–350 °C for leaded solder, 360–380 °C for lead-free.
  Heat the pad and the lead together for 2–3 s and feed solder into the joint,
  not onto the iron.
* **Polarised parts.** Check them twice before soldering:
  * **D1–D4**: the stripe (cathode) faces VIN, or the TP4056 pin for D3/D4.
  * **C1/C4**: on an *aluminium electrolytic* the stripe marks **−** and the
    long lead is **+**; on a *tantalum* the marking (stripe or "+") marks
    **+**. C1's + goes to MICVCC, C4's + to MID.
  * **The cell's JST plug**: measure it, because vendors swap red and black.
* **TP4056 module.** Solder the cell to B+/B− **last**, with the switch OFF.
  Never let the iron bridge B+ and B−. Don't hold the iron on the module's
  battery pads for long: the DW01A and FS8205A sit right next to them.
* **Insulation.** Put heat-shrink on every free-wired joint, D1, and the
  divider, and Kapton under the modules if they rest on each other.
* **Wire.** Use stranded silicone wire for anything that moves or vibrates.
  Solid wire breaks at the joint on a vibrating machine.
* **Mic wiring.** Twist the module's AO wire with its G wire, and keep the
  leads short (≤ 20 cm).

---

## 10. Test before you assemble

Work through this on the breadboard. [`docs/bring-up.md`](../docs/bring-up.md)
has the detailed version of every step, with troubleshooting.

### 10.1 Continuity (no power, cell unplugged, Nano removed)

| Check | Meter mode | Expected |
|---|---|---|
| 3V3 rail ↔ GND rail | resistance | **not** a short. Several kΩ or more is normal with the modules connected. Below ~100 Ω means find the short. |
| VIN ↔ GND | resistance | not a short |
| D1 anode (VBAT_SW) → cathode (VIN) | diode | 0.15–0.35 V forward, OL reversed |
| TFT VCC → 3V3 rail, TFT GND → GND rail | beep | beeps, measured **at the module's labelled pins** |
| KS0012 "3.3V" → 3V3, "GND" → GND; "+5V" → nothing | beep | the "+5V" pin must **not** beep to anything |
| KY-040 "+" → 3V3, "GND" → GND | beep | beeps |
| Mic module "+" → R1 → 3V3, "G" → GND, "AO" → R3 → A0 (with the mic circuit: "AO" → TIP) | beep | beeps, measured **at the module's labelled pins** |
| TP4056 B+ ↔ OUT+ | beep | beeps (same node) |
| Cell JST: red lead | DC volts | **+** 3.0–4.2 V relative to the black lead |

### 10.2 First power-up without the Nano

Plug in the cell, switch S1 ON, and measure against **TP4056 OUT−** (the system
ground). Don't use the breadboard's GND rail here: in the wiring diagram the
module rails reach OUT− only through the Nano's two GND pins, so with the Nano
out the rails float.

| Node | Expected | If not |
|---|---|---|
| TP4056 OUT+ (= B+) | cell voltage, 3.0–4.2 V | ~0 V: the protection has tripped. Connect the charger once to reset it. |
| VBAT_SW (D1 anode) | = cell with S1 ON, 0 V with S1 OFF | the switch is wired to the wrong throw |
| VIN (D1 cathode) | ≈ cell (nothing loads it yet) | 0 V: D1 is reversed or open |
| A6 node (R8/R9 midpoint) | **cell / 2** (1.5–2.1 V) | R8 and R9 aren't both 100k, or they're swapped with C6 |
| 3V3 rail | 0 V (no Nano) | something feeds the rail from elsewhere. Stop and find it. |

Plug the USB-C charger into the TP4056: one LED shows charging (red on most
modules) and B+ rises towards 4.2 V. When charging ends the other LED lights.

### 10.3 Power-up with the Nano, then each module

With S1 OFF, insert the Nano (never plug it into a powered breadboard). Keep
USB unplugged and switch S1 ON. The green power LED lights. 3V3 reads about 3.2–3.3 V on Rev2 (3.26 V nominal; a little lower when
the cell is below ≈ 3.7 V). VIN reads the cell voltage minus 0.15–0.35 V.

Then plug the Nano's USB in to upload and watch the sketches. With D1 fitted
that is safe with the cell connected and S1 in either position: USB lifts VIN
to ≈ 4.7 V and D1 blocks it from the cell. Add the modules **one at a time**
and run their sketch (`firmware/hardware-tests/`, 115200 baud):

| Step | Sketch | Wire first | Pass when |
|---|---|---|---|
| 1 | `01_I2C_Scanner` | KS0012 | ADXL345 at 0x53 with DEVID 0xE5, and the board revision is reported (with the OLED alternative also the OLED at 0x3C) |
| 2 | `02b_TFT_Test` | TFT (+ R11) | white frame on all four edges, bars red / green / blue from the top, black background. If not, press the knob for the next variant (A–D) and note the one that is right. Then `02c_TFT_Hello` (`#define VARIANT` set to it) writes "MachineMedic": red cross, "Machine" white, "Medic" red. (OLED instead: `02_OLED_Test`, all four edges visible; shifted by 2 px → SSD1306.) |
| 3 | `03_Encoder_Test` | KY-040 | each click gives exactly ±1, and each press gives one "click" |
| 4 | `04_ADXL345_Test` | KS0012 (or SPI board) | self-test PASS on X/Y/Z, 800 Hz measured with 0 overruns, Z ≈ +1 g lying flat |
| 5 | `05_ExternalMic_Test` | KY-037 module (`MIC_DIRECT 1`; the circuit: 0) | the module is detected (AO 0.3–3.25 V, best 1–1.5 V: set the trimmer), a whistle shows its pitch; with the circuit also the MID and A0 checks |
| 6 | `06_PDM_Mic_Test` | – | 16000 Hz measured, and the level follows your voice |
| 7 | `07_Onboard_IMU_Test` | – | the chip is detected, \|a\| = 1.00 ± 0.05 g at rest |
| 8 | `08_Battery_Test` | power section | VBAT matches your meter within ~2 %, S1 OFF reads "switch OFF", and the LED code works on battery alone |
| 9 | `09_BLE_Test` | – | the phone finds `MM-BLE-Test-XXXX`, and "ping" gets "pong" back |

### 10.4 Firmware self-test

Upload the MachineMedic firmware and run **Tools ▸ Self-test**, or send
`selftest` over USB/BLE. It checks the display, ADXL345, onboard IMU,
environmental sensors, PDM mic, external mic, battery measurement, encoder, BLE
and flash storage, and shows PASS/WARN/FAIL with a short detail for each item.

### 10.5 Wire-by-wire checklist

Tick each row on the breadboard and again on the final build.

| # | From | To | Colour | Check |
|---|---|---|---|---|
| 1 | Nano 3V3 | 3V3 rail | red | 3.2–3.3 V |
| 2 | Nano GND | GND rail | black | 0 Ω to TP4056 OUT− |
| 3 | TP4056 OUT− | Nano GND | black | **not** B− |
| 4 | TP4056 OUT+ | S1 common | orange | = B+ |
| 5 | S1 "on" throw | VBAT_SW node | orange | cell V with S1 ON |
| 6 | VBAT_SW | D1 anode → D1 cathode (stripe) → Nano VIN | orange | stripe towards VIN |
| 7 | VBAT_SW | R8 100k → A6; R9 100k A6 → GND; C6 100 nF A6 → GND | brown | A6 = cell / 2 |
| 8 | TFT VCC / GND | 3V3 / GND rails | red / black | **by the labels** |
| 9 | TFT CLK / DIN / CE / DC / RST | D13 / D11 / D10 / D9 / D8 | teal | labels may read SCK / SDA / CS / A0 / RESET |
| 9a | A3 → R11 100 Ω → TFT BL | | teal | backlight; see bring-up step 4 |
| 10 | KS0012 3.3V / GND | 3V3 / GND rails | red / black | "+5V" unconnected |
| 11 | KS0012 SDA / SCL | A4 / A5 | dark / light green | – |
| 12 | KY-040 + / GND | 3V3 / GND rails | red / black | never 5 V |
| 13 | KY-040 CLK / DT / SW | D2 / D3 / D4 | yellow | – |
| 14 | 3V3 → R1 100 Ω → KY-037 "+"; C1 10 µF "+" → "G" at the module (+ leg on "+"); "G" → GND; "AO" → R3 1 kΩ → A0; C3 1 nF A0 → GND at the pin; "DO" not connected | | red / black / purple | "+" ≈ 2.9–3.2 V; A0 = AO ≈ 1–1.5 V (trimmer), DO LED off |
| 15–19 | Only with the optional mic circuit (Input = Circuit): see section 5.2 and `schematic.svg` | | | |
| 20 | (optional) D5 → R10 330 Ω → buzzer + ; buzzer − → GND | | grey | – |
| 21 | (optional) TP4056 CHRG ─\|◄─ D6, STDBY ─\|◄─ D7 | | grey | cathode at TP4056 |
| 22 | (optional) TP4056 IN+ ─►\|─ VIN (D2) | | grey | cathode at VIN |

---

## 11. Safety

* Li-ion cells store a lot of energy. Don't short, puncture, bend or overheat
  them, and don't charge them unattended at first.
* Charge only between 0 and 45 °C.
* The TP4056 module has **no reverse-polarity protection**. A reversed cell
  destroys it, and can damage the cell.
* The device is clamped to running machinery. Mount it only when the machine is
  stopped and locked out. Keep the cables and the mic module clear of rotating parts.
