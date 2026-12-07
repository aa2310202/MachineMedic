# MachineMedic diagnostics

This document explains how MachineMedic turns measurements into fault findings. It lists every feature the
engine uses, the exact rule tables (thresholds and weights, matching `src/analysis/Diagnosis.cpp`), how sensors
are fused, how severity and the health score are computed, and what the device **cannot** tell you.

It is written for users who want to know why the device says what it says, and for contributors who want to
tune or extend the rules. If you change a number in the code, change it here as well. The unit tests in
`firmware/tests/test_diagnosis.cpp` pin most of these numbers down, and the Monte-Carlo campaign in
`firmware/tests/test_e2e_robustness.cpp` measures what they achieve on synthetic machines (section 10).

> MachineMedic is a screening tool. Its findings are likelihoods based on published vibration-analysis rules
> of thumb. Confirm them (inspection, phase measurement, current analysis, oil analysis) before you spend money
> or take a machine out of service.

---

## Manual analysis and Automatic Diagnostic

Since firmware 1.4.0 the device **measures and shows** by default, and diagnoses only on request. The fault
diagnosis of sections 4 to 7 runs only while **Automatic Diagnostic** runs.

| | Manual analysis (default) | Automatic Diagnostic (optional) |
|---|---|---|
| When | every analysed capture | while started: device menu Automatic Diagnostic ▸ Start, the apps, `autodiag start`, or at power-up with `diag.auto` (Start at boot, default off) |
| Computed | every feature of `VibrationAnalyzer` and `AcousticAnalyzer` (sections 1 and 3): velocity RMS and ISO zone, orders, peaks, the **six bands** (next section), envelope and defect SNRs, acoustic features | in addition the `Diagnoser` (sections 4 to 6) and the baseline anomaly (section 7) |
| Shown and sent | Dashboard values, Spectrum, Peaks, Bands, Envelope, ...; FEATURES, LIVE, spectra, trend records | in addition the Diagnosis screen, health, findings, DIAG frames |
| Alarms | none: no LED warning colours, no banner, buzzer or record on alarm | the profile's alarm limits (user manual, section 7) |

Automatic Diagnostic has two **setups** (`diag.setup`):

* **Auto** (default) assumes nothing about the machine. `applyAutoDiagSetup()` sets speed mode Auto without
  an RPM hint (the 1X search covers the whole velocity band), machine type Generic and no bearing, gear
  teeth, blades or motor poles, so the bearing-defect (5.5), gear-mesh (5.7), blade-pass (5.8) and rotor-bar
  (5.10) rules report "not assessable". ISO class, line frequency, axial axis, band edges, window and
  calibration stay as set. While it runs, the whole analysis follows these assumptions, so the features the
  diagnosis uses are the ones shown and sent.
* **Machine details** uses the active profile as entered (`m.*` settings), as every analysis did up to
  firmware 1.3.

Stopping Automatic Diagnostic clears the findings, the health and any alarm (with an `alarm_clear` event if
an alarm was raised). A trend record written without a diagnosis carries health and anomaly `0xFF` (n/a),
top fault 0 and level 0. `firmware/tests/test_autodiag.cpp` checks the Auto setup and that the measurement
values need no diagnosis.

## Manual analysis: the six-band method

The six-band method splits the velocity spectrum of each axis into six bands at fixed multiples (orders) of
the running speed 1X and reports the velocity RMS in each band. Each band collects the lines of a family of
faults, so the largest band, and a band that grows over time, point to where to look before any rule is
applied. MachineMedic computes the bands for every analysed axis of the ADXL345 (and of the onboard IMU when
it is analysed), in manual analysis and while Automatic Diagnostic runs alike.

Default edges (settings `band.e0` … `band.e5`, Analysis ▸ Six bands, in orders of 1X):

| Band | Setting, default | Orders | Typical sources |
|---|---|---|---|
| 1 | `band.e0` 0.20 | 0.2X to 0.8X | sub-synchronous: oil whirl (0.42 to 0.48X), rub and looseness (0.5X), belts (a belt turns below 1X) |
| 2 | `band.e1` 0.80 | 0.8X to 1.2X | 1X: unbalance, bent shaft, eccentricity, resonance near running speed |
| 3 | `band.e2` 1.20 | 1.2X to 2.2X | 2X: misalignment, looseness, bent shaft; 2 × line frequency on 2-pole motors |
| 4 | `band.e3` 2.20 | 2.2X to 3.8X | 3X: misalignment, looseness; ball-bearing outer-race tones (BPFO ≈ 0.4 × balls × 1X, 3.6X with 9 balls) |
| 5 | `band.e4` 3.80 | 3.8X to 10.2X | 4X to 10X: looseness (harmonic series), blade / vane pass, inner-race tones (BPFI ≈ 0.6 × balls × 1X, 5.4X with 9 balls), 2 × line frequency on 4- to 8-pole motors |
| 6 | `band.e5` 10.20 | 10.2X to `vib.hi` | gear mesh, rotor bar / slot pass, bearing harmonics, flow and cavitation |

The edges sit between the shaft harmonics (0.8X, 1.2X, 2.2X, 3.8X, 10.2X), so a harmonic that is off by up to
0.2X (speed estimate, slip) stays in its band. Allowed ranges: `band.e0` 0.05 to 1, `band.e1` 0.3 to 1.5,
`band.e2` 0.8 to 2.5, `band.e3` 1.5 to 5, `band.e4` 2.5 to 15, `band.e5` 5 to 50; edges that are not in
rising order are used sorted. They change only the result, so the spectrum averages do not restart.

**Computation** (`VibrationAnalyzer`, `sixBands()` and `dsp::bandRmsPeak()`). `v_k` is the single-sided RMS
velocity spectrum of the axis (mm/s per bin, the windowed FFT of the acceleration integrated per bin, the
same spectrum the ISO overall `velRms` uses), `Δf` the bin spacing, `f1` the speed estimate (1X, Hz) of this
analysis, `ENBW` the window's equivalent noise bandwidth in bins (Hann 1.5) and `e_1 … e_6` the sorted edges:

* band *i* holds the bins `k0_i ≤ k ≤ k1_i` with `k0_i = ⌈e_i · f1 / Δf⌉` and
  `k1_i = ⌈e_(i+1) · f1 / Δf⌉ − 1`, i.e. `e_i · f1 ≤ f_k < e_(i+1) · f1`; band 6 ends at the last bin of the
  velocity band (`vib.hi`, at most the last bin of the spectrum). Bins outside the velocity band
  `vib.lo` … `vib.hi` do not count (each range is clipped to it), so the bands never contain the DC
  leakage below `vib.lo`;
* `rms_i = sqrt( Σ v_k² / ENBW )` over the band, the same power sum as the ISO overall. When `e_1 · f1` is at or
  below `vib.lo`, the six bands tile the velocity band and `Σ rms_i² = velRms²`;
* `peakHz_i` = the frequency of the band's largest bin, refined by a parabola through the logarithms of it and
  its two neighbours; `peakAmp_i` = the RMS of that line, `sqrt( Σ v_k² / ENBW )` over ±⌈ENBW⌉ bins around it,
  counted only inside the band (a neighbour band's line never inflates it);
* without a speed estimate every band is NaN, and a band that lies entirely outside the velocity band is
  NaN (for example band 6 at 1X = 49 Hz with `vib.hi` 360 Hz: 10.2X = 502 Hz).

Example (the demo pump of the user manual, 1X = 24.7 Hz, unbalance plus an outer-race defect at 3.59X, axis
Z): 0.07, 3.92, 1.13, 0.52, 0.41, 0.12 mm/s. Band 2 (1X) dominates, so unbalance or another 1X source comes
first; the 0.52 mm/s in band 4 is the bearing tone at 88.6 Hz, which the Peaks screen shows with its
non-integer order.

**Where to see them.** The device's **Bands** screen (one axis, bars or each band's strongest line), the text
result of `measure` (`bands mm/s: …` of the primary axis) and the FEATURES frame (`bands`: edges, `hiHz`, `f1`
at the top level, `[[rms, peakHz, peakAmp] × 6]` per axis; protocol section 4.4).
`firmware/tests/test_bands.cpp` checks the maths: band RMS and peak of a known spectrum, 1X in band 2 and 2X
in band 3 with `Σ rms_i² = velRms²`, band 6 up to `vib.hi` at 3200 Hz, edges from the settings used sorted,
no bands without a speed, and NaN for bands above the velocity band.

---

## 1. Pipeline

```
                         manual analysis: always                 Automatic Diagnostic only
ADXL345 (on the nut) ─► VibrationAnalyzer ─► VibrationResult ┐
onboard IMU (fallback) ─► VibrationAnalyzer ─► VibrationResult ┤
external mic (KY-037) ─► AcousticAnalyzer ─► AcousticResult ┼─► Diagnoser ─► DiagnosisResult
onboard PDM mic ─────► AcousticAnalyzer ──► AcousticResult  ┤     (findings, level, health,
baseline model, bump-test result, temperature, profile ─────┘      not-assessable bits)
```

* `VibrationAnalyzer` (fw-dsp) produces per-axis time and frequency features: velocity RMS (ISO band), orders
  0.5X to 10X, peaks, the six bands, the noise floor, sub-synchronous and non-synchronous energy, the 2×LF
  line, HF RMS, kurtosis and crest. It also produces the accelerometer envelope with bearing-defect SNRs and the speed
  estimate (1X). The envelope counts defect harmonics with the same rule as the microphone envelope (section 3,
  `env.defectHarmonics`). Sub-synchronous lines below the 10 Hz edge of the ISO band are searched separately
  (section 5.13), and a 2×LF line next to a shaft harmonic is reported when it can be told apart (section 5.9).
* `AcousticAnalyzer` (section 3) does the same job for sound. It is calibrated in pascal and adds
  acoustic-only features: dB(A), octave bands, spectral shape, hum, squeal and the cavitation index.
* `Diagnoser` (sections 4 to 6) scores the evidence for each fault, fuses the sensors, and assigns a confidence
  and a severity to each finding. It also computes the overall level and the health score. It runs only while
  Automatic Diagnostic runs (`App::runAnalysis(diagnose)`); in manual analysis the `DiagnosisResult` stays
  invalid ("no diagnosis").
* `Baseline` (section 7) learns a healthy fingerprint per machine profile and scores deviations from it.

## 2. Scoring primitives

| Primitive | Definition | Why |
|-----------|-----------|-----|
| **ramp** | `ramp(x, lo, hi) = clamp((x − lo)/(hi − lo), 0, 1)`; NaN gives 0 | Soft limits: a ratio of 49 % and one of 51 % give nearly the same score, and missing data counts as "no evidence". |
| **key × support** | `pattern = key × (a + (1 − a) × weightedMean(support))` | Without the key evidence the fault is absent. Supporting evidence moves the score between `a` and 100 % of the key. |
| **significance gate** | `g = ramp(overallVel, 0.3·A/B, A/B)`, multiplied into amplitude-based rules | Every machine has some 1X. A pattern matters only once the vibration is noticeable. Below 0.3 × A/B these findings vanish; below A/B they are INFO, because the fault amplitude is then inside zone A. In custom alarm mode, `A/B` is replaced by `min(A/B, 0.5·velWarn)`. |
| **speed factor** | Order-based rules are multiplied by the speed confidence s (1.0 for manual RPM). Bearing-defect and gear-mesh findings use `s + (1 − s) × corroboration` instead (sections 5.5 and 5.7) | If 1X is wrong, every order is wrong. A defect line series or a sideband comb found exactly where the estimated 1X predicts it is evidence that the 1X is right: a weak 1X on a quiet machine (speed confidence 0.4) must not scale a clear 26 dB BPFO series down to 40 %. |
| **data quality** | A clipped or overrun capture halves the evidence from that sensor and adds a *Measurement quality* finding | Clipping creates false harmonics and impacts. |
| **sensor trust** | ADXL 1.0 (envelope 0.9), onboard IMU 0.7 (envelope 0.6), external mic 0.9, PDM mic 0.7; a clipped mic is halved | The ADXL is screwed to the machine. The IMU sits inside the handheld enclosure. The external mic module is aimed at the machine, while the onboard mic hears more of the room. |
| **fusion** | `fuse(a, b, k) = clamp(max(a, b) + (min(a, b) > 0.25 ? k·min(a, b) : 0))` | A single sensor can report a fault on its own. Agreement between sensors raises the confidence. |

Confidence is `100 × final score`. Findings below `diag.minconf` (default 40 %) are dropped. Up to 8 findings
are kept, sorted by severity and then by confidence.

**Vibration sensor choice.** The ADXL345 is used when it delivered a valid capture. Otherwise the onboard IMU
is used, with trust 0.7. **R** is the primary radial axis: Z, which is perpendicular to the mounting face, or
X if Z is axial. **A** is the axial axis (`m.axial`, default X). **R2** is the remaining radial axis, which is
known only when the axial axis is known.

---

## 3. Acoustic features (`AcousticAnalyzer`)

Input: int16 mono samples. The PDM mic runs at 16 kHz or 41.667 kHz; the external mic runs at 8 to 40 kHz on
the SAADC. Both share an audio arena of 12288 samples (`MM_AUDIO_ARENA_N`, `src/config/Limits.h`): while both
microphones record, the external mic gets min(`xmic.n`, 8192) samples (0.26 s at 32 kHz) and the PDM mic the
rest, min(`pdm.n`, 4096) with the defaults (0.26 s at 16 kHz); one microphone alone may use all 12288 samples
(0.38 s at 32 kHz). The analyzer accepts any length from 256 samples up; lengths need not be a power of two.

| Feature | Computation |
|---------|-------------|
| `levelDbFs` | 20·log10(RMS / 23170.475). The RMS is taken about the mean (DC from the bias or the SAADC removed). 0 dBFS is a full-scale sine. |
| `levelDbSpl` | `levelDbFs + cfg.micDbOffset` (calibration offset, `cal.xmic.db` / `cal.pdm.db`). |
| `peakDbSpl` | Peak sound level L<sub>pk</sub> = 20·log10(\|p\|<sub>max</sub> / 20 µPa), the IEC 61672 definition. A sine reads L<sub>rms</sub> + 3.01 dB. |
| `crest`, `kurtosis` | Peak/RMS and the 4th standardised moment of the waveform. A sine gives 1.41 and 1.5; Gaussian noise gives 3. |
| `clipped` | Any sample \|x\| ≥ 32500 counts (about −0.07 dBFS). |
| Welch spectrum | Segments of `audio.fft` samples, rounded down to a power of two in 256..4096 and ≤ n, with 50 % overlap, `fft.win` window and power averaging. The samples are scaled to **pascal** while loading, so the spectrum is Pa RMS per bin. It is stored in `SLOT_XMIC` / `SLOT_PDM`. |
| `levelDbA` | A-weighting applied **per bin**: IEC 61672-1 Annex E poles 20.598997 / 107.65265 / 737.86223 / 12194.217 Hz, normalised to 0 dB at 1 kHz. The weighted power sum is divided by the window ENBW. Tested to within 0.03 dB of the formula at 100 Hz, 1 kHz and 10 kHz. |
| `octaveDb[9]` | IEC 61260-1 base-10 bands. Exact centres are f<sub>m</sub> = 1000·10<sup>0.3x</sup> (63.1 … 15849 Hz) with edges f<sub>m</sub>·10<sup>±0.15</sup>. Nominal labels are 63 … 16k. The band value is the power sum of the bins inside it. A band whose **centre** is above Nyquist is NaN. A band that straddles Nyquist is summed up to Nyquist and reads low for broadband sound. |
| `centroidHz`, `flatness`, `rolloffHz` | Computed over 100 Hz … Nyquist, so handling and wind rumble do not dominate. Flatness = geometric mean / arithmetic mean of the power (1 = white noise, 0 = pure tone). Roll-off is the frequency below which 85 % of the power lies. |
| `hfRatioDb` | 10·log10(P(> 2 kHz) / P(≥ 20 Hz)), always ≤ 0. NaN when Nyquist ≤ 2 kHz. |
| `humDb` | Maximum prominence of the lines at 1× and 2× `m.line`, each searched within ±1 Hz (at least one bin). The floor is the median of ±0.4·LF (at least 9 bins). |
| `peaks[8]`, `tonalityDb` | Local maxima with ≥ 8 dB prominence over the local median floor, from max(20 Hz, 2 bins) to 0.45 fs, strongest first. `amp` is the line level in **dB SPL**. Tonality is the largest prominence (0 if there are no tones). |
| `squealIndex` | Considers up to 4 tones in [1 kHz, 0.45 fs] with ≥ 10 dB prominence. Tones that are shaft harmonics are skipped: k × GMF or k × BPF at any order, or an integer order ≤ 12.5, within max(1.5 bins, 1 % f). Above about 12X a plain order test would match every frequency. The index is `ramp(prominence, 12, 30)`, × 0.7 when the speed is unknown, and the maximum over the tones is kept. |
| `cavitationIndex` | `ramp(hfRatioDb, −20, −6) × ramp(hfFlatness, 0.3, 0.7) × (1 − ramp(strongest tone ≥ 2 kHz, 10, 25 dB))`. hfFlatness is the flatness of the 2 kHz … 0.45 fs band. This captures random broadband HF noise without tones, and stops the tonal low-frequency machine noise of a pump from masking it. |
| Envelope (`env`) | Band `envm.lo … envm.hi` (default 2–8 kHz), clamped to 0.45 fs; if lo > 0.8·hi, lo becomes hi/2. The needed envelope bandwidth is max(250 Hz, (4.2 × the largest defect order + 1.2) × 1X) when a bearing is configured, otherwise 1 kHz. It is limited to 0.8·lo, then decimated with `dsp::envelopeDecimation(…, 2.5 × bandwidth)` and transformed with a Hann FFT over the largest power of two of samples. The decimation is the largest one that meets the bandwidth and leaves a power of two of samples, so the whole record reaches the FFT (8192 samples at 32 kHz → 16 → 512 points, 3.9 Hz bins; 12288 → 12 → 1024 points, 2.6 Hz bins). The usable range is 0.4 fs<sub>env</sub>. The spectrum is stored in `SLOT_XMIC_ENV` / `SLOT_PDM_ENV`. |
| `env.rms` | RMS of the envelope minus its mean, i.e. the modulation strength, in Pa. |
| `env.defectSnrDb[4]` | Line at BPFO, BPFI, **2×BSF** and FTF. Each is searched within ±(2 % f + 1 bin) (rolling-element slip) and compared with the median of ±max(25 % f, 10 bins), excluding the line itself; near the ends of the spectrum that window is shifted inwards instead of clipped, so it keeps its size (a clipped 7-bin median scatters by ±2 dB and once turned a noise bin next to DC into a "16 dB cage line"). NaN without bearing geometry or speed, when f > 0.4 fs<sub>env</sub>, or when f is closer than 4 bins to DC (not resolvable from the slow wander of the envelope; the 6205 cage line at 1480 RPM is 2.5 bins up at 3.9 Hz/bin). |
| `env.defectHarmonics[4]` | Number of lines k = 1..4 of the defect series with SNR ≥ 6 dB, counted **only at exact multiples of a line that was found**: the fundamental if it reaches +6 dB, otherwise the 2nd harmonic if it reaches +8 dB; the multiples are searched within ±max(1.5 bins, 0.5 % f). A ±2 % window at 4× the defect frequency spans many bins, and one noise bin in 40 exceeds +6 dB with p ≈ 0.9, so loose windows "found" harmonics in most noise spectra. |
| `env.innerSidebandDb` | Mean SNR of the lines at BPFI ± 1X (load-zone modulation of an inner-race defect). |
| `env.syncSnrDb` | Envelope line at 1X (once-per-revolution impacts: rattling, rub). |
| `env.peaks[4]` | The strongest envelope lines with ≥ 6 dB prominence, amplitude in Pa. |

Ball defects are matched at **2×BSF**: a defective ball strikes both races once per spin, so the impact rate is
twice the conventional BSF. The CWRU "rolling element" factors are 2×BSF as well. Do not copy the SKF CM5003
ball-defect formula, which has an error (see the references).

---

## 4. Fault-to-sensor matrix

P = primary evidence, S = supporting or confirming evidence, – = not used.

| Fault | ADXL345 | Onboard IMU | Ext. mic | PDM mic | Needs |
|-------|:---:|:---:|:---:|:---:|-------|
| Unbalance | P | S (fallback) | – | – | speed |
| Misalignment | P | S | – | – | speed (axial axis for "angular") |
| Bent shaft | P | S | – | – | speed + axial axis |
| Mechanical looseness | P | S | S (rattle) | S | speed |
| Bearing outer / inner / ball / cage | P (envelope) | S | P (envelope) | S | bearing geometry + speed |
| Bearing wear / lubrication | P | S | S | S | – |
| Gear mesh | P (GMF < f<sub>max</sub>) | S | P (GMF > accel bandwidth) | S | gear teeth + speed |
| Blade / vane pass | P | S | S | S | blades + speed |
| Electrical (2×LF) | P | S | S (hum) | S | line frequency |
| Rotor bar | P | S | – | – | motor poles + speed + fine resolution |
| Cavitation / flow noise | S (HF floor) | – | P | S | a microphone |
| Rub / squeal | P (half orders) | S | P (squeal) | S | speed or a microphone |
| Sub-synchronous | P | S | – | – | speed |
| Resonance | P | S | – | – | bump test + speed |
| Deviation from baseline | P | – | P | S | learned baseline |
| Measurement quality | P | S | S | S | any sensor |

A fault whose required sensor or configuration is missing gets its bit set in `notAssessable`. The desktop app
lists these faults with a hint on what to enable (`desktop/mmdesk/kb.py`).

---

## 5. Rule tables

Notation: `1X_R` is the velocity (mm/s RMS) of the line at 1X on axis R, and `vel_R` is the velocity RMS of
axis R. All percentages are amplitude ratios.

### 5.1 Unbalance
| Term | Formula | Role |
|------|---------|------|
| 1X dominance | `ramp(1X_R / vel_R, 0.5, 0.8)` | key |
| little else | `1 − ramp(h / 1X_R, 0.15, 0.5)` with h = the largest of 2X..5X (blade-pass order excluded), the half orders 0.5X/1.5X/2.5X and the strongest 0.2–0.8X line (SKF: harmonics < 15 % of 1X) | key, scaled `0.4 + 0.6·e`. Strong half orders point to rub or looseness, a sub-synchronous line to whirl or belts |
| radial > axial | `1 − 0.8·ramp(A_1X / R_1X, 0.35, 0.8)` (only when the axial axis is known) | key factor: unbalance keeps the axial 1X below about 50 % of the radial; axial 1X near radial 1X points to a bent shaft, angular misalignment or an overhung rotor |
| both radial directions | `ramp(min/max of 1X on R and R2, 0.2, 0.5)`, weight 0.5 | support |
| no impacting | `1 − ramp(crest_R, 5, 8)`, weight 0.5 | support |

pattern = 1X dominance × low-harmonics factor × axial factor × (0.6 + 0.4 × support). The result is multiplied
by g and the speed factor. Severity comes from max(1X on R, R2). Example evidence: `1X 4.00mm/s=93% of overall, 2X 8%, harm max 8%`
("harm max" is h / 1X).

### 5.2 Misalignment
| Term | Formula | Role |
|------|---------|------|
| parallel (offset) | `ramp(2X/1X, 0.4, 1.0)`, the maximum over R and R2 | key of the parallel pattern |
| 3X present | `ramp(3X/1X, 0.2, 0.5)` | support of the parallel pattern, `0.75 + 0.25·e` |
| angular | `ramp(max(A_1X, A_2X) / max(R_1X, R_2X), 0.25, 0.6) × (0.6 + 0.4·ramp(A_2X/A_1X, 0.3, 0.8))` | key of the angular pattern: axial above about 50 % of the radial (SKF), full evidence at 60 % |
| radial 2X raised | `ramp(2X/1X, 0.2, 0.6)` | support of the angular pattern, `0.75 + 0.25·e` (the bent coupling also loads the shaft twice per revolution; angular cases seldom show 3X) |

pattern = max(parallel pattern, angular pattern). The evidence names the type (the larger pattern) and the SKF CM5003 2X/1X tier:
< 50 % "ok", 50–150 % "coupling dmg likely", > 150 % "severe". The severity amplitude is max(√(R_2X² + R_3X²),
√(A_1X² + A_2X²)). The "severe" tier forces at least WATCH when g ≥ 0.5.

### 5.3 Bent shaft
| Term | Formula |
|------|---------|
| axial 1X ≈ radial 1X | `ramp(A_1X/R_1X, 0.5, 0.75) × (1 − 0.4·ramp(A_1X/R_1X, 1.2, 2.0))` (key) |
| axial 2X < 1X | `1 − 0.7·ramp(A_2X/A_1X, 0.4, 0.8)` (key factor; strong axial 2X means angular misalignment) |
| 1X dominant | `ramp(max(R_1X, A_1X) / max(vel_R, vel_A), 0.4, 0.7)`, support `0.6 + 0.4·e` |

The confidence is **capped at 75 %**. SKF confirms a bent shaft with a 180° axial phase difference across the
machine, and MachineMedic has no phase reference. The evidence ends with "needs phase". Not assessable when the
axial axis is unknown.

### 5.4 Mechanical looseness
* **Count** synchronous multiples 2X, 3X … 10X (the blade-pass order excluded) above max(20 % of 1X, 3 × the
  noise floor) (SKF). Count **half orders** 0.5X, 1.5X and 2.5X above max(15 % of 1X, 3 × the floor).
* key = `clamp(ramp(count, 1.5, 3.5) + 0.5·ramp(half, 0.5, 2))`. Three multiples give 0.75; four or more give 1.
* support (weight 0.5 each): impacting `max(ramp(crest, 5, 8), ramp(kurtosis, 4, 8))`; raised floor
  `ramp(floorFrac, 0.3, 0.6)`. floorFrac is the broadband share of vel_R estimated from the median floor:
  1.2 × floor × √(bins/1.5) / vel_R.
* pattern = key × (0.75 + 0.25·support). **Mic rattle**: when a microphone shows the 1X line in its envelope
  (`ramp(syncSnr, 6, 15)`) or impulsive sound (`ramp(kurtosis, 4, 8)`) and key > 0.3, 0.15 × rattle is added
  and the mic is listed as a sensor.
* Half orders are reported as "type C: fits" (internal or rotating looseness, a raised floor). Severity uses the
  RSS of all order lines.

### 5.5 Rolling-element bearing defects (BPFO, BPFI, 2×BSF, FTF)
Requires the bearing geometry (`m.brg`) and the speed. For each sensor envelope:

```
evidence(snr, h) = max( ramp(snr, 8, 14 dB) × (0.8 + 0.2·ramp(h, 1, 3)),   fundamental (+ harmonics)
                        0.6 × ramp(h, 2.5, 4) )                             a full series, weak fundamental
```

* BPFI: × (0.8 + 0.4·ramp(innerSidebandDb, 3, 10)), because inner-race defects carry ±1X sidebands.
* Accelerometer evidence × 0.9 (ADXL) or 0.6 (IMU) × data quality. Microphone evidence × mic trust.
  fused = fuse(accel, mic, 0.3).
* **Microphone without speed.** The App passes the ADXL speed to the microphones only at speed
  confidence ≥ 0.5 (`App::runAnalysis`). A quiet machine with a weak 1X can give 0.4 while the mic envelope
  carries a clear BPFO series, and the mic analyzer then has no defect SNRs. The diagnosis then scores the defect
  from the mic's list of the 4 strongest envelope lines, using the vibration speed: snr = prominence of the
  listed line within the slip window (0 if none is listed), h = listed lines at exact multiples of it, BPFI
  sidebands = listed lines at ±1X.
* **Leakage suppression**: when the strongest defect has fused ≥ 0.4, a weaker defect (< 80 % of it) whose
  frequency lies within 3 % of k·f<sub>best</sub> + m·1X (k = 1..4, m = −2..2) is multiplied by 0.4.
* **Stage 3 line**: if the envelope already shows the defect (fused ≥ 0.35) and the line at 1× or 2× the defect
  frequency is among the velocity peaks with ≥ 12 dB prominence (±(1 % + 1 bin)), add 0.1.
* Cage (FTF ≈ 0.4X) × (0.55 + 0.25·ramp(h, 1, 3)): belts and whirl live there too, and at about 10 Hz the
  envelope floor rises towards DC, so a cage line without harmonics counts little.
* **Confidence** = fused × (s + (1 − s) × corroboration), s = speed confidence, corroboration =
  max over the sensors of `ramp(snr, 10, 20 dB) × ramp(h, 1, 3)`. A wrong 1X puts the defect frequency
  elsewhere, and a +10 dB line with two harmonics at exact multiples happens in fewer than 0.1 % of noise
  spectra. The ISO velocity gate is **not** applied: ISO velocity severity charts are "of little help" for early
  bearing damage (SKF CM5003).

Why the thresholds start at 8 dB: an envelope bin of pure noise (Rayleigh-distributed) exceeds k times the
median floor with p = 2<sup>−k²</sup>: +6 dB with p ≈ 6 %, +8 dB with p ≈ 1.3 % and +12 dB with
p ≈ 2·10<sup>−5</sup>, and the slip window holds 3–12 bins. Every capture probes 4 defects × 2 sensors.
Starting at 6 dB produced false WATCH findings on a healthy simulated motor. A harmonic at an exact multiple
(±1.5 bins) passes +6 dB by chance with p ≈ 18 %, so a full count of 4 next to a 6–8 dB fundamental still
happens in about 0.1–0.3 % of noise spectra per defect, roughly as often as a single 11 dB line. It is
therefore weighted like one (0.6). The old weight of 0.75 × ramp(h, 2, 4) raised WATCH findings on healthy
machines in the Monte-Carlo campaign.

**Stage estimate** (the sources disagree on the stage-2 band; it is shown as an estimate):

| Stage | Condition | Severity |
|-------|-----------|----------|
| 2 (early) | envelope evidence only | WATCH |
| 3 | defect line also in the velocity spectrum, or ≥ 3 envelope harmonics with a fundamental ≥ 12 dB, or BPFI sidebands ≥ 6 dB | WARNING |
| 4 (late) | stage 3 plus a raised floor (ramp(floorFrac, 0.3, 0.6) ≥ 0.7) or HF RMS ≥ `m.acca` | ALARM |

HF RMS ≥ `m.accw` raises the severity to at least WARNING. Example evidence:
`BPFO 88Hz env 31dB x3, mic 40dB x4, in spectrum; stage 3`.

### 5.6 Bearing wear / lubrication (no geometry needed)
| Sensor | Terms (weights) |
|--------|-----------------|
| accelerometer | `ramp(kurtosis, 3.5, 8)` 0.30, `ramp(crest, 5, 8)` 0.15, `ramp(hfRms, 0.3·accWarn, accWarn)` 0.25, `ramp(nonSyncVel/vel_R, 0.3, 0.6)` 0.15, `ramp(env band kurtosis, 4, 10)` 0.15 |
| microphone | `ramp(kurtosis, 4, 10)` 0.4, `ramp(env band kurtosis, 4, 10)` 0.4, `ramp(hfRatioDb, −12, −3)` 0.2, then × mic trust × 0.8 (sound is supporting evidence) |
| envelope line series (accel × 0.9 or IMU × 0.6, mic × trust; fused with 0.3) | the strongest of the 4 listed envelope lines that is not a shaft order (±0.04X), not below 1.5X, not a mains multiple and, when a bearing is configured, not at 1× or 2× one of its defect frequencies (±3 %; those belong to section 5.5). It needs a partner: its 2nd harmonic, or **both** ±1X sidebands. Evidence `ramp(prominence, 10, 18 dB)`, × 0.4 without a partner, × 0.6 when the speed is unknown |

fused = fuse(fuse(accel, mic, 0.25), line series, 0.25). Impacts at a non-synchronous rate with harmonics are
the classic bearing signature (B&K BO0210). This term detects a bearing defect without any geometry; the
evidence then says `env line 88Hz=3.58X (accel+mic), non-sync: set bearing for type`. One sideband-like
neighbour is not enough: a strong shaft tone inside the envelope band (a pump's vane pass at 7X in 150–360 Hz)
leaves a shelf in the envelope spectrum whose edge looks like a line, often with a second edge 1X away.
Severity: kurtosis ≥ `m.kurtw` or crest ≥ `m.crestw` → WATCH, line series ≥ 0.5 → WATCH (stage 2),
HF ≥ `m.accw` → WARNING, HF ≥ `m.acca` → ALARM. The finding is suppressed when a specific bearing-defect finding
with at least max(min confidence, 50 % of the wear confidence) explains the impacts. Kurtosis of a healthy
bearing is about 3. Note that in very late damage both kurtosis and crest factor can fall back.

### 5.7 Gear mesh (`m.teeth` > 0)
GMF = teeth × 1X. If GMF ≤ 0.95 f<sub>max</sub> of the accelerometer, the velocity peak lists are searched;
otherwise (and in addition) the microphone tonal lines are searched. The search window is ±(1.5 % + 1.5 bins);
for the mic, 2×GMF also counts.

* accel: `ramp(prominence, 6, 20) × (0.35 + 0.65·max(ramp(sidebands, 0, 2), ramp(GMF/vel_R, 0.3, 0.8)))`,
  plus 0.1 when 2×GMF is present, × (0.5 + 0.5·g).
* mic: `(ramp(prominence, 8, 20) × (0.35 + 0.65·ramp(sidebands, 0, 2)) + 0.1 if GMF and 2×GMF are both tonal) × trust`.
  A whine 20 dB over the local floor next to the housing is pronounced; the shaft-rate sidebands (modulation by
  wear or eccentricity) are the key, because a healthy gear whines too.
* Sidebands are lines at GMF ± 1X and GMF ± 2X. fused = fuse(accel, mic, 0.25). Confidence = fused ×
  (s + (1 − s) × ramp(sidebands, 1, 3)): a comb at exactly ±1X, ±2X around teeth × 1X confirms the speed estimate
  (s = speed confidence, as for bearings). Severity comes from the velocity of the GMF line (accelerometer
  path); for mic-only detection it is WATCH, or WARNING with ≥ 2 sidebands at confidence ≥ 70 %.
* Limitation: sidebands are found only when they are among the strongest 8 lines and resolvable. The mic with a
  4096-point FFT at 32 kHz has 7.8 Hz bins. At the default 800 Hz ODR a typical GMF (23 teeth × 24.7 Hz = 568 Hz)
  lies above the accelerometer bandwidth, so only the microphone can judge it (section 10).

### 5.8 Blade / vane pass (`m.blades` > 0)
BPF = blades × 1X, taken from the order table if blades ≤ 10, otherwise from the peak list.
accel = `max(ramp(BPF/vel_R, 0.35, 0.7), 0.8·ramp(BPF/1X, 1.0, 2.5))` × g. The mic BPF tone (normal fan noise)
is supporting evidence only: `0.5·ramp(prominence, 10, 25)`. It adds 0.2 × mic (or gives 0.6 × mic alone).
Severity comes from the BPF line velocity. The BPF order is excluded from the unbalance and looseness harmonic
sums.

### 5.9 Electrical, 2 × line frequency
* accel: `ramp(line2xVel / vel_R, 0.15, 0.45)` (× 0.3 when the line is below 3 × the floor) × g.
  `line2xVel` is reported when no shaft harmonic 1X..8X lies within 3 bins of 2×LF. Closer than that (2X of a
  2-pole motor, 4X of a 4-pole motor at 1465–1490 RPM with 0.78 Hz bins) it is reported only when the line is
  ≥ 12 dB prominent, its interpolated frequency lies within 0.3 bin of 2×LF and ≥ 0.6 bin from every harmonic:
  mains is stable to about 0.1 %, so the electrical line then dominates the shared main lobe.
* mic: `ramp(humDb, 10, 25) × trust`. It adds 0.3 × mic to the accel evidence, or gives 0.5 × mic alone (hum
  can come from transformers or other motors).
* Machine type: motor 1.0, gearbox 0.6, others 0.85. Severity comes from line2xVel. The evidence recommends the
  **power-off test** (SKF): electrical vibration disappears the instant the power is cut.

### 5.10 Rotor bar (`m.poles` > 0)
Synchronous speed N<sub>s</sub> = 2·LF/poles; slip s = (N<sub>s</sub> − 1X)/N<sub>s</sub> must be 0.2–10 %.
Pole-pass frequency F<sub>p</sub> = poles × (N<sub>s</sub> − 1X). The bin width must be ≤ F<sub>p</sub>/3
(longer captures), otherwise the fault is not assessable. The rule looks for lines at 1X ± F<sub>p</sub>
(±max(1 bin, 15 % F<sub>p</sub>)): `ramp(sideband dB re 1X, −40, −25)` (× 0.7 if only one sideband) × g × speed
factor, × 0.6 for non-motor types. Severity is WATCH, or WARNING above −20 dB at ≥ 60 % confidence. These
sideband levels are heuristics (no authoritative vibration limit was found). Confirm with motor current
signature analysis.

### 5.11 Cavitation / flow noise
mic = cavitationIndex × trust. The accelerometer HF floor support is `ramp(hfRms/accBandRms, 0.5, 0.8)`.
fused = mic × (0.8 + 0.2·accel) (0.85 without an accelerometer) × type factor (pump 1.0; compressor, fan and
generic 0.6; others 0.35). Severity: WATCH, or WARNING for pumps at ≥ 70 %. For non-pumps the evidence says
"flow noise". Envelope analysis separates periodic bearing impacts (lines) from random cavitation impacts (no
lines).

### 5.12 Rub / squeal
* accel: `max(ramp(0.5X/1X, 0.1, 0.35), 0.8·ramp(#half orders > 15 %, 1, 3)) × (0.75 + 0.25·ramp(|skewness|, 0.3, 1.0))`
  × speed factor × g. A truncated orbit (partial rub) makes the waveform asymmetric, but the acceleration
  skewness of a partial rub is often small, so it is minor support only.
* mic: squealIndex × trust.
* conf = min(85 %, fuse(0.8·accel, 0.8·mic, 0.3)). Rubs are hard to confirm without an orbit. Severity is
  WATCH, or WARNING when both are > 0.5, or when both are > 0.25 at a confidence ≥ 70 % (squeal plus clear
  half orders: two independent sensors agree). A squeal can also be belt slip (it quiets with a water spray) or a
  dry bearing; the evidence says so.

### 5.13 Sub-synchronous (0.2X–0.8X)
The key is the strongest discrete **line** between 0.2X and 0.8X in the R and R2 peak lists:
`max(ramp(line/vel, 0.15, 0.4), ramp(line/1X, 0.25, 0.6))` on its own axis, × g × speed factor. The band RMS
`subSyncVel` is not used as evidence: the accelerometer noise integrates to velocity as 1/f, so 10–20 Hz of pure
ADXL345 noise is already about 0.15 mm/s, 30–50 % of a healthy machine's 1X. At 1480 RPM, 0.2X–0.8X is
4.9–19.7 Hz, but the ISO velocity band starts at 10 Hz, while belts run at 0.2–0.5X and oil whirl at about
0.42X = 10.4 Hz. `VibrationAnalyzer` therefore searches the whole 0.2X–0.8X range separately, down to
max(2 Hz, 4 bins), in the **whitened** spectrum velocity × f (proportional to acceleration, in which the sensor
noise is flat). A median floor on the rising 1/f velocity floor made noise bins at the band edge look 10 dB
prominent. Lines ≥ 12 dB over that flat floor replace the main list's entries in the range; the band values
(velRms, ISO, nonSyncVel, subSyncVel) are unchanged. A line at exactly 0.5X (±0.03X) is halved, because it belongs
to looseness or rub. Evidence: "near FTF: cage" if a bearing is
configured and the line is within 0.03X of FTF. "oil whirl if journal brg" for 0.38–0.49X and no rolling bearing
configured; oil whirl exists only in fluid-film bearings. Otherwise "belt/whirl?".

### 5.14 Resonance (bump test)
The forcing frequencies 1X, 2X, BPF and GMF are compared with the natural frequencies found by the bump test.
`bumpNearestNatural(…, 15 %)` picks the closest one. closeness = `ramp(1 − |f − f_n| / (0.15 f_n), 0, 0.6)`,
which is 1 within 6 %; significance = `ramp(line/vel_R, 0.2, 0.5)`; e = closeness × (0.4 + 0.6·significance) ×
g × speed factor. Severity comes from that line's velocity. ISO 10816-3 calls a support rigid when its natural
frequency is ≥ 25 % above the excitation.

### 5.15 Deviation from baseline
score = `baselineScore()` (section 7). conf = `ramp(score, 0.4·anomw, 1.2·anomw)`. Severity: ≥ 0.75·anomw →
WATCH, ≥ anomw → WARNING, ≥ 3·anomw → ALARM. Your own threshold defines this severity, so low confidence does
not demote it. The evidence lists the three most deviating features with signed z-scores.

### 5.16 Measurement quality
A clipped accelerometer (95 %), FIFO overrun (90 %) or clipped microphone (95 %) gives severity WATCH. This
finding does not lower the health score: it is a measurement problem, not machine damage.

---

## 6. Severity, level and health

**Finding severity** comes from the fault-related amplitude:

| Mode | INFO | WATCH | WARNING | ALARM |
|------|------|-------|---------|-------|
| ISO zones (`m.alarm` = ISO) | < A/B | A/B … B/C | B/C … C/D | ≥ C/D |
| Custom | < 0.5·velWarn | < velWarn | < velAlarm | ≥ velAlarm |

The rule tables above note where a rule uses its own scale (bearings, cavitation, rotor bar, anomaly). Then:
if the rule is amplitude-gated and g = 0, the finding is INFO; if the confidence is < 60 %, it is demoted one
level. Weak evidence never raises a full alarm.

The ISO limits come from `isoLimits(m.iso)`: ISO 10816-1 classes I–IV (legacy, ISO 2372 values) or ISO 10816-3
groups 1/2, rigid or flexible.

**Overall level** (`DiagnosisResult.level`) is the worst of:
* the finding severities (excluding measurement quality),
* the ISO zone of the overall velocity: zone C → WARNING, zone D → ALARM (custom mode: ≥ velWarn → WARNING,
  ≥ velAlarm → ALARM). Zone B is "acceptable for unrestricted long-term operation" and does not raise the
  level by itself,
* the profile thresholds: primary-axis acceleration RMS ≥ `m.accw` → WARNING, ≥ `m.acca` → ALARM;
  kurtosis ≥ `m.kurtw`, crest ≥ `m.crestw`, mic dB(A) ≥ `m.dbw` and temperature ≥ `m.tempw` → WATCH. These are
  indicators, not severity measures.

The **alarm level** (`App::updateAlarms`: LED, banner, buzzer, `alarm` events; only while Automatic Diagnostic
runs, otherwise it stays INFO) is the worst of this level and the
same profile limits used as the user's own limits. Sound ≥ `m.dbw`, temperature ≥ `m.tempw` and anomaly ≥
`m.anomw` raise a WARNING there. A loud but healthy machine can therefore alarm at WARNING while
`DiagnosisResult.level` stays WATCH; 85 dB(A), the default `m.dbw`, is also the usual hearing-protection action level.

**Health score** = 100 − (largest penalty + 30 % of the sum of the other penalties), clamped to 0..100.

| Source | Penalty |
|--------|---------|
| each finding (except measurement quality) | {INFO 2, WATCH 10, WARNING 25, ALARM 45} × (0.5 + 0.5 × confidence) |
| overall velocity | 0–5 in zone A, 5–20 in B, 20–45 in C, 45–70 in D (saturating at 1.6 × C/D), linear in between |
| profile thresholds | WATCH 5, WARNING 20, ALARM 40 |

A healthy zone-A machine scores about 95. A clear single fault in zone C scores 50–75.

---

## 7. Baseline anomaly (`Baseline`)

While the machine is known to be good, *Tools ▸ Learn baseline* collects K captures (default 10) per profile.
The feature vector (24 entries, fixed order, stored in flash) is:

| # | Feature | # | Feature | # | Feature |
|---|---------|---|---------|---|---------|
| 0 | overall velocity | 8 | R velocity noise floor | 16 | ext. mic HF ratio (dB) |
| 1 | R 1X | 9 | R non-synchronous | 17 | ext. mic centroid |
| 2 | R 2X | 10 | axial velocity RMS | 18 | ext. mic flatness |
| 3 | R RSS 3X..10X | 11 | other radial velocity RMS | 19 | ext. mic envelope RMS |
| 4 | R acceleration RMS | 12 | accel envelope RMS | 20 | PDM dB(A) |
| 5 | R HF RMS | 13 | R sub-synchronous | 21 | PDM kurtosis |
| 6 | R kurtosis | 14 | ext. mic dB(A) | 22 | PDM HF ratio (dB) |
| 7 | R crest | 15 | ext. mic kurtosis | 23 | PDM centroid |

* Amplitudes are compared in the **log domain** (log10). Machine amplitudes are roughly log-normal and a fault
  multiplies them. Values below a per-feature epsilon (for example 0.005 mm/s) are clamped. dB features are used
  as they are.
* Per feature: mean and sample SD over the captures in which it was present. A feature must appear in ≥ 60 % of
  the captures (and at least 2) to enter the model.
* **SD floor** = max(5 % of the mean, absolute floor). The 5 % is applied to the physical quantity: 0.021
  decades for log features and 0.42 dB for dB features. Absolute floors: amplitudes 0.05–0.08 decades
  (12–20 %), kurtosis and crest 0.03, dB 1.0 dB. Without the floor, a very steady learning session would make
  every later re-mount of the sensor look like an anomaly. The test re-mounts with +12 % amplitude and scores 0.4.
* **Non-synchronous lines (#9)** are the power sum of peak-list lines that are not shaft orders. On a healthy
  machine this jumps between "no line" and a single 10 dB noise line of 0.02–0.1 mm/s, a decade from one
  capture to the next. With the generic 0.08-decade floor one such jump scored +18 sd and raised a false WARNING
  on a healthy motor in the Monte-Carlo campaign. The feature therefore has eps 0.02 mm/s and an SD floor of
  0.3 decades: a jump to a noise line adds about 2 sd, while a real bearing line (0.3–1 mm/s) still adds 4–6 sd.
* The floors, and the eps clamp of the model's log means, are applied again at scoring time, so models stored
  by older firmware are scored the same way (no re-learning needed).
* **Score** = RMS of the per-feature z-scores (each clamped to ±25) over the features valid in both the model
  and the capture. It is about 1 or less for captures like the learning set. The default warning `m.anomw` is 3.
  Tests: healthy < 2 (worst of 20: 0.6), simulated early bearing damage 3.6.
* The model carries magic `MMB1`, version 1, the profile, the count, the valid mask, the creation time and a
  CRC-32 (IEEE/zlib) of all preceding bytes. `baselineValid()` rejects bad magic or version, a CRC mismatch, or
  a non-positive SD.

Record the baseline with the same mounting point, the same mic position and distance, and normal load. A
baseline is only as good as the conditions it was learned in.

---

## 8. Limitations

* **Accelerometer bandwidth.** The KS0012 ADXL345 module only exposes I2C. The default
  800 Hz ODR gives about 360 Hz usable bandwidth (1600 Hz ODR is experimental: about 700 Hz). Bearing resonances
  (1–20 kHz), most gear-mesh frequencies and cavitation noise lie above that. The accelerometer envelope works
  in the 150–380 Hz band at the bottom of the bearing resonances. **Bearings, gears and cavitation therefore lean
  on the microphones.** Airborne sound is noisier than structure-borne vibration and depends on mic placement
  and room noise. Use the mic module close to the bearing housing, and the SPI GY-291 board (3200 Hz ODR)
  for better accelerometer coverage. With the SPI board, raise the accelerometer envelope band to about
  `enva.lo` 500 / `enva.hi` 1400 Hz: the 150–380 Hz default suits only the 800 Hz ODR. In the validation
  model, accelerometer-only outer-race detection at 3200 Hz rose from 64 % to 100 % (section 10).
* **Aliasing.** The validation assumes that the ADXL345's internal filter (bandwidth ODR/2) removes everything
  above Nyquist. Its real roll-off is gentle. A strong component above ODR/2, for example a 570 Hz gear mesh at
  800 Hz ODR, can alias into the band and look like a high shaft order or an envelope line.
* **Shaft tones inside the envelope band.** A strong tone in the band (a vane pass at 7X lies inside 150–360 Hz
  at 800 Hz ODR) multiplies the noise into a shelf in the envelope spectrum, and the edge of that shelf looks
  like a line. The rules require harmonic or two-sided sideband partners for that reason. Choose an envelope
  band above the strong shaft harmonics where the ODR allows it.
* **Speed shared with the microphones.** The App passes the ADXL speed to the acoustic analysis only at speed
  confidence ≥ 0.5 (`SPEED_CONF_SHARE`). Below that the mic envelope has no defect SNRs and the diagnosis falls
  back to the mic's list of the 4 strongest envelope lines (section 5.5). That fallback is coarser than the
  analyzer's own search.
* **No phase.** Without a tachometer or a second synchronised sensor, bent shaft vs angular misalignment,
  unbalance vs eccentricity, and the looseness types A/B cannot be separated with certainty. The confidences
  reflect that, and bent shaft is capped at 75 %.
* **One measurement point per capture.** ISO severity is the maximum over all positions and directions. Measure
  every bearing in H, V and A (using profiles or measuring points) before you conclude.
* **Early bearing damage is out of reach.** Stage-1 signals (lubrication, sub-surface cracks) are ultrasonic
  (about 20–60 kHz, SKF HFD/SEE) and beyond both microphones. Stage 2 is visible only through the envelope.
* **Speed.** All order-based rules depend on the 1X estimate. Variable-speed drives and machines with several
  shafts can mislead the automatic estimate: enter the RPM manually.
* **Resolution.** 2×LF vs 2X of a 2-pole motor, and rotor-bar sidebands, need fine bins (≤ 0.25 Hz: at least
  4 s captures). Sidebands are searched only among the strongest peaks of each spectrum.
* **Electrical vs mechanical.** Only the power-off test settles it. Hum can also come from nearby transformers.
* **Leaks** are normally found with ultrasonic detectors. The audible band does not reliably detect small leaks,
  so MachineMedic does not claim leak detection.
* **Thresholds are guidance.** The ISO class table (ISO 10816-1 Annex B / ISO 2372) is legacy guidance;
  ISO 20816-1:2016 is the current general part. No authoritative absolute alarm limits exist for kurtosis,
  crest factor or the "1X > 80 %" and "axial > 50 %" rules of thumb, so those numbers here are engineering
  judgement and are configurable or baseline-relative.
* **Microphone calibration.** dB SPL and dB(A) are only as good as `cal.xmic.db` / `cal.pdm.db`. Calibrate with
  a 94 dB / 1 kHz calibrator or a reference meter. The PDM mic's calibration is valid only at the gain at which
  it was measured.

---

## 9. References

* ISO 2372:1974, class I–IV zone limits (preview): <https://cdn.standards.iteh.ai/samples/7212/de49f13622c94143be01424e717028aa/ISO-2372-1974.pdf>
* ISO 10816-1:1995, zones and Annex B (preview): <https://cdn.standards.iteh.ai/samples/18866/cbf2325cd95f4125adc74ac89ec41c19/ISO-10816-1-1995.pdf>
* ISO 10816-1:1995/Amd 1:2009 (preview): <https://cdn.standards.iteh.ai/samples/52123/63defcb69749490d9393bdc15997cee6/ISO-10816-1-1995-Amd-1-2009.pdf>
* ISO 20816-1:2016 (preview): <https://cdn.standards.iteh.ai/samples/63180/ace1232a76714dc48087a6cfe49c2bda/ISO-20816-1-2016.pdf>
* ISO 20816-3:2022: <https://www.iso.org/standard/78311.html>; ISO 10816-3 group limits: <https://infosys.beckhoff.com/content/1033/tf3600_tc3_condition_monitoring/2708344331.html>, <https://blog.vibrationdata.com/?p=150393>
* SKF CM5003, *Vibration diagnostic guide* (unbalance, misalignment, looseness, bearings, electrical): <https://skftechnicalsupport.zendesk.com/hc/en-us/article_attachments/360042513054>
* Brüel & Kjær BO0210, *Detecting faulty rolling element bearings* (resonance band, envelope, crest factor): <https://www.bksv.com/media/doc/BO0210.pdf>
* Case Western Reserve University Bearing Data Center (6205/6203 defect factors): <https://engineering.case.edu/bearingdatacenter/bearing-information>
* NSK bearing data (ball count and diameter), e.g. <https://www.nsk.com/engineering/6205-dgbb-sr.html>
* ACOEM, bearing failure stages: <https://www.acoem.com/en/blog/do-you-know-the-4-stages-of-bearing-failure/>; Reliabilityweb: <https://reliabilityweb.com/articles/entry/vibration_analysis_reporting_-_bearing_failure_stages_responses>
* ACOEM, looseness types: <https://www.acoem.com/en/?p=1172>
* NPTEL, gear and rub signatures: <https://archive.nptel.ac.in/content/storage2/courses/112103024/module15/lec2/5.html>, <https://archive.nptel.ac.in/content/storage2/courses/112103024/module15/lec1/8.html>
* Fluid-induced instability (oil whirl / whip): <https://turbomachinerymag.com/view/back-to-basics-fluid-induced-instability-i-e-oil-whirloil-whip>; Bently Nevada Orbit, rub diagnostics: <https://www.bakerhughes.com/bently-nevada/orbit-home/orbit-article/rub-diagnostics-based-vibration-data>
* Kurtosis of bearing vibration (US 4,089,055): <https://patents.google.com/patent/US4089055A/en>; crest factor: <https://www.fluke.com/en-gb/learn/blog/vibration/what-is-the-crest-factor-and-why-is-it-used>
* Belt squeal vs chirp (water bottle test): <https://na.daycoaftermarket.com/wp-content/uploads/WBTEST-TB-0619-The-Water-Bottle-Test-Tech-Bulletin.pdf>
* Acoustic bearing and motor fault diagnosis review: <https://pmc.ncbi.nlm.nih.gov/articles/PMC10054103/>; MIMII dataset (sound-based anomaly detection of fans, pumps, slide rails, valves): Purohit et al., DCASE 2019, <https://arxiv.org/abs/1909.09347>
* Transformer / motor magnetostriction hum: <https://blogs.sw.siemens.com/simcenter/why-are-power-transformers-so-noisy/>; gear whine: <https://ntrs.nasa.gov/citations/19940029448>; ultrasonic leak detection: <https://www.uesystems.com/en-gb/ultrasound-leak-detection/>
* IEC 61672-1 A-weighting: <https://en.wikipedia.org/wiki/A-weighting>, <https://www.nti-audio.com/en/support/know-how/frequency-weightings-for-sound-level-measurements>
* IEC 61260-1:2014 octave bands (reference implementation): <https://python-acoustics.github.io/python-acoustics/_modules/acoustics/standards/iec_61260_1_2014.html>

---

## 10. Validation

`firmware/tests/test_e2e_robustness.cpp` runs the complete chain the firmware runs, on synthetic machines:
int16 ADXL345 captures (3.9 mg/LSB, ±4095 counts) and external-mic captures (32 kHz, 8192 samples, 12-bit
SAADC steps) → `VibrationAnalyzer` + `AcousticAnalyzer` → `Diagnoser`. The configs come from
`makeAnalysisConfig()` on a `Settings` struct with the registry defaults: auto speed with a 1480 RPM ±20 % hint,
ISO class I, `diag.minconf` 40 %, envelope bands 150–380 Hz and 2–8 kHz, and the default alarm thresholds. The
mic gets the ADXL speed only at confidence ≥ 0.5, as in `App::runAnalysis()`. Each scenario is run at the
default 800 Hz × 2048 and at 3200 Hz × 4096. Every realisation draws a new machine: shaft speed 1400–1550 RPM
(1400–1490 RPM for the induction motor with an electrical fault, which cannot reach its 1500 RPM synchronous
speed), fault amplitudes ±30 % around a nominal value, healthy background amplitudes, ADXL345 noise density
(430 µg/√Hz on Z, 290 on X/Y) × 0.8–1.5, speed wander up to 0.1 %, resonance frequencies, damping, and all phases.

**Criteria.** A fault counts as *detected* when it is the top finding (findings are sorted by severity, then
confidence), or the second finding when the top one is a listed sibling that the same evidence supports equally:
bent shaft ↔ angular misalignment (no phase reference), and unbalance for the resonance scenario (the resonance
amplifies a 1X). Healthy machines must never reach WARNING (no finding and no overall level), and the level
WATCH is allowed in ≤ 5 % of the runs. The unit test asserts this with 20 realisations per scenario
(`MM_E2E_N` raises the count; `MM_E2E_DUMP=<name>` or `*` prints the individual runs). The table below was
measured with `MM_E2E_N=100`, i.e. 100 realisations per scenario and rate (2,400 diagnoses per rate, plus 10
baseline captures for each baseline realisation).

**Healthy machines** (motor with a 6205 bearing configured, pump with 7 vanes, fan with 6 blades, gearbox with
23 teeth, and a motor scored against its own learned baseline):

| Machine | 800 Hz: WATCH / ≥ WARNING | 3200 Hz: WATCH / ≥ WARNING |
|---------|:---:|:---:|
| Motor, 6205 configured | 0 % / 0 % | 0 % / 0 % |
| Pump | 0 % / 0 % | 0 % / 0 % |
| Fan | 0 % / 0 % | 0 % / 0 % |
| Gearbox | 0 % / 0 % | 0 % / 0 % |
| Motor vs its own baseline | 0 % / 0 % | 0 % / 0 % |

Healthy machines still list INFO findings, mostly "Unbalance" at 75–95 % confidence (every machine is
1X-dominant). They stay INFO because the vibration is in zone A, which is the intended meaning of the
significance gate.

**Faults** (detection rate, accelerometer + external mic, 100 realisations each):

| Scenario | Signal model (nominal ±30 %) | 800 Hz | 3200 Hz |
|----------|------------------------------|:---:|:---:|
| Unbalance | radial 1X 3 mm/s, axial 10–35 % of it | 100 % | 100 % |
| Parallel misalignment | 1X 1.5 mm/s, 2X 80–150 %, 3X 20–45 %, axial low | 100 % | 100 % |
| Angular misalignment | axial 1X 70–110 % of radial, axial 2X 50–100 % of axial 1X | 100 % | 100 % |
| Bent shaft | 1X 2 mm/s, axial 1X 80–120 % of radial, axial 2X < 25 % | 99 % | 97 % |
| Looseness | 2X–10X at 10–80 % of 1X, half orders, raised floor, rattle impacts | 94 % | 96 % |
| Outer race, 6205 configured | impacts at BPFO: weak 200–340 Hz mode (4–40 mg), 0.6–1.3 kHz mode, 2.5–6.5 kHz housing ring at 0.7–2 × the mic background | 100 % | 100 % |
| Inner race, 6205 configured | the same at BPFI, amplitude-modulated at 1X (load zone) | 100 % | 98 % |
| Bearing without geometry → bearing wear | the outer-race signals, no bearing configured | 99 % | 99 % |
| Cavitation (pump) | crackling 1.5–14 kHz noise at 2.5–6 × the HF background, accelerometer HF floor up | 100 % | 100 % |
| Electrical 2×LF (motor) | 100 Hz line 1.4 mm/s, hum +10–18 dB | 100 % | 100 % |
| Gear mesh (23 teeth) | GMF 1.2 mm/s with ±1X/±2X sidebands, whine +12–20 dB with sidebands | 72 % ¹ | 100 % |
| Blade pass (fan) | 6X line 2 mm/s, tone +10–16 dB | 100 % | 100 % |
| Rub | 0.5X 25–50 %, 1.5X, 2.5X, 2X–3X, squeal tone 1.5–6 kHz | 99 % | 96 % |
| Sub-synchronous | line at 0.38–0.47X, 60–140 % of a 1 mm/s 1X | 100 % | 98 % |
| Resonance (bump test) | 1X 3 mm/s, natural frequency within ±6 % of 1X from a simulated 3-hit bump test | 100 % ² | 100 % ² |
| Anomaly vs baseline | broadband floor × 2.5–4, sound +4–7 dB and brighter, lines unchanged | 99 % | 96 % |

¹ Sensor limit, not asserted by the test: at 800 Hz ODR the 568 Hz GMF lies above the accelerometer's
bandwidth, so only the microphone judges it, and a healthy gearbox whines too. The finding comes when the
modulation sidebands are listed; with sidebands 6–16 dB below the whine, that is the case in about 3 of 4 runs.
At 3200 Hz the accelerometer sees the GMF directly.
² Unbalance was the top finding and resonance second in about half of the runs (accepted sibling).

**What the accelerometer alone can do for bearings** (sensor limits, reported but not asserted):

| Scenario | 800 Hz | 3200 Hz |
|----------|:---:|:---:|
| Outer race, accelerometer only (default envelope band 150–380 Hz) | 38 % | 64 % |
| Inner race, accelerometer only | 14 % | 20 % |
| Outer race, accelerometer only, `enva` 500–1400 Hz | 42 % (band clamped to 360 Hz) | 100 % |

At 800 Hz ODR the accelerometer sees a bearing defect only if the impacts excite a structural mode below
360 Hz. That mode is an assumption of the model, drawn over a decade (4–40 mg per impact). **Bearing diagnosis
at 800 Hz therefore relies on the external microphone.** At 3200 Hz, with the envelope band raised to the
0.6–1.3 kHz modes, the accelerometer alone detected every outer-race case of the model. Inner-race defects are
weaker in the accelerometer envelope (the load zone modulates half of the impacts away), and the microphone
remains the better sensor for them.

**What the campaign changed.** The first run of the campaign, before any tuning, found these problems:
* bearing "harmonics" counted in loose ±2 % windows, and a 7-bin floor median near DC, produced WATCH cage and
  inner-race findings on healthy motors;
* the sub-synchronous rule used the band RMS. That is mostly 1/f-integrated sensor noise, so healthy machines
  showed "sub-synchronous" at 50–80 % confidence, while real lines below the 10 Hz band edge were invisible
  (45–60 % detected);
* bearing wear without geometry was detected in 0–15 % of the runs, because nothing looked at envelope lines;
* electrical faults were lost whenever 4X sat within 3 bins of 2×LF (85 %);
* unbalance outranked angular misalignment, rub and sub-synchronous faults (70–85 %);
* on quiet machines (weak 1X, speed confidence 0.4) clear bearing series were scaled down by the speed factor
  and outranked by the generic wear finding (85 %);
* the baseline's non-synchronous feature raised a false anomaly WARNING on a healthy motor.

Sections 3, 5 and 7 describe the fixes; each one is explained where it is made in the code.

**Limitations of this validation.**
* **The data are synthetic.** The models are physically motivated (ADXL345 noise density, CWRU 6205 defect
  orders, ISO zone levels, SKF CM5003 patterns, octave-band machine noise with a −3 to −7 dB/octave slope), but
  they are the project's own models, and the rules were tuned on them. The rates show that the rules are
  consistent with the stated signatures at the stated strengths. They do **not** show field accuracy.
  **No field data have been evaluated yet.** The next step is a replay of public datasets (CWRU bearing data,
  MIMII sounds) and captures from real machines.
* The fault strengths are clearly developed faults: zone B/C velocities and stage-3 bearing defects audible
  next to the housing. Weaker or earlier faults are detected less often; the campaign does not measure where
  the detection fades.
* Each realisation has one fault on an otherwise healthy machine. Combined faults, changing speed during a
  capture, other machines nearby, mounting resonances and handling noise are not simulated.
* The ADXL345 is modelled as white noise with ideal anti-aliasing, and the microphone as a calibrated pressure
  sensor with SAADC quantisation. Capsule response, wind, reflections and clipping are not modelled.
* 100 realisations give about ±2–3 % (1 sigma) on rates near 95 %.

---

## 11. Tests

* `firmware/tests/test_diagnosis.cpp`: one test per fault on hand-built feature structs. It also covers a
  healthy machine (nothing above WATCH), not-assessable bits, fusion raising the confidence, clipping, custom
  thresholds, the tables and sorting.
* `firmware/tests/test_diagnosis_e2e.cpp`: synthetic machines run through the real `VibrationAnalyzer` and
  `AcousticAnalyzer` before the diagnosis (healthy, unbalance, misalignment, looseness, outer-race defect).
* `firmware/tests/test_e2e_robustness.cpp`: the Monte-Carlo campaign of section 10 (20 realisations per
  scenario and rate by default, about 4 s).
* `firmware/tests/test_acoustic.cpp`: calibrated levels, IEC A-weighting, octave bands, hum, cavitation vs
  tonal sound, squeal vs gear whine, an envelope at BPFO, the audio arena's record lengths (12288 / 8192 / 4096 /
  2048 samples), clipping.
* `firmware/tests/test_baseline.cpp`: healthy < 2 vs faulty > 3, the SD floor, CRC and validity.
* `firmware/tests/test_bands.cpp`: the six-band method (section "Manual analysis: the six-band method").
* `firmware/tests/test_autodiag.cpp`: the Auto setup assumes nothing about the machine (tachless 1X, the
  bearing, gear, blade and rotor-bar rules not assessable), Auto and Machine details on the same capture, and
  every manual-analysis value computed without a diagnosis.
