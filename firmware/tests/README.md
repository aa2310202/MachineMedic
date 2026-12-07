# MachineMedic host unit tests

The signal-processing and diagnosis code in `firmware/MachineMedic/src/dsp/` and
`src/analysis/` has no Arduino dependency. These tests build it on a PC and run it
on synthetic signals with known answers. You need no hardware, no board package and
no external test framework.

## Running

```sh
cd firmware/tests && bash run_tests.sh          # Linux / macOS / MSYS2 (g++ or clang++)
firmware\tests\run_tests.bat                    # Windows (MSVC Build Tools, any directory)
```

Arguments are passed to the test runner:

| Argument | Effect |
|----------|--------|
| `-l` | list the registered tests |
| `-q` | quiet: hide the `.` note lines of passing tests (failures always show them) |
| `vib_ speed_` | run only the tests whose name contains one of the substrings |

Exit code: `0` means all selected tests passed, `1` means at least one failure, and `2`
means no test matched the filters. CI (`.github/workflows/firmware.yml`) runs
`bash run_tests.sh` on every push.

Environment variables:

* `CXX` and `CXXFLAGS` (shell script only). For example,
  `CXXFLAGS="-fsanitize=address,undefined -g" bash run_tests.sh` is worth doing
  before a release.
* `MM_BUILD_DIR` sets the output directory. The default is `firmware/tests/out/`,
  which is git-ignored.

## What is built

`src/dsp/*.cpp` + `src/analysis/*.cpp` + `src/core/SettingsRecord.cpp` + `tests/*.cpp`,
with `-I firmware/MachineMedic` and `-I firmware/tests`. Tool code in subfolders, such
as `ui_snapshots/`, is not part of the test binary.

| File | Contents |
|------|----------|
| `TestHarness.h` | `MM_TEST`, `CHECK`, `CHECK_NEAR`, `CHECK_REL`, `mmtest::note()`, seeded `Rng` |
| `test_main.cpp` | registry, runner, report |
| `SignalGen.*` | deterministic signal generator (double precision, independent of `dsp::`) |
| `test_dsp.cpp` | FFT, windows, amplitude conventions, statistics, filters, envelope, peaks, centi-dB |
| `test_speed.cpp` | running-speed estimator (vibration and acoustic) |
| `test_vibration_support.cpp` | bearing library, ISO zones, `AnalysisConfig`, `SpectrumStore` |
| `test_vibration.cpp` | `VibrationAnalyzer` on synthetic 3-axis captures (fault scenarios) |
| `test_bump.cpp` | impact test: natural frequencies and damping |
| `test_acoustic*.cpp`, `test_diagnosis*.cpp`, `test_baseline*.cpp` | acoustic analysis, rule engine, baseline model |
| `test_bands.cpp` | six-band method: `dsp::bandRmsPeak`, band placement at orders of 1X, `Σ band² = velRms²`, band 6 up to `vib.hi`, edges sorted, no speed = no bands |
| `test_autodiag.cpp` | Automatic Diagnostic setups: Auto assumes no machine data (tachless 1X, bearing / gear / blade / rotor-bar rules not assessable), Auto vs Machine details on one capture, manual values without a diagnosis |
| `test_settings_record.cpp` | settings migration: a v2 record built from the 1.3 layout (`SettingsV2` replica) loads with calibration, profiles and the rest intact; v1 also switches Auto record off; damaged / mismatched records are refused; a v3 record round-trips |
| `test_e2e_robustness.cpp` | Monte-Carlo campaign: the whole chain on randomised synthetic machines (below) |

## Conventions the tests pin down

These are the contracts that the UI, the protocol and the dashboard rely on. If one
changes, a test fails.

* **Spectrum amplitude** is the single-sided RMS amplitude per bin, coherent-gain
  corrected. A 1 g RMS sine at 100 Hz reads 1.000 g (±1 %) with Hann and with
  flat-top, including at the ADXL345's 3.9 mg/LSB.
* **Band power** is computed with the ENBW: `bandRms = sqrt(sum(amp^2)/ENBW)`. On
  white noise it stays within 3 % of the time-domain RMS for every window.
* **Velocity**: 1 g RMS at 159.155 Hz (ω = 1000 rad/s) reads 9.807 mm/s RMS, which
  is 9.807 µm RMS.
* **Statistics**: Gaussian kurtosis is 3.0 ± 0.15, and a sine reads 1.5 with a crest
  factor of √2.
* **FFT**: the complex and real FFTs match a double-precision reference DFT to
  better than 1e-4 of the maximum, up to the largest supported size
  (`MM_FFT_MAX_N` = 4096 real points, 2048 complex); larger sizes are rejected
  as a no-op.
* **Filters**: the `BandPass4` edges sit at −3 dB ±0.3 dB, with about 24 dB/octave
  outside the band.
* **Envelope**: impacts at 87 Hz that ring a 5 kHz resonance (fs 32 kHz) give an
  87 Hz line more than 20 dB above the floor. The noise-only control shows none.
* **Centi-dB** (`dsp::ampToCdb`): `cdb → amp → cdb` is exact for every code, and
  `amp → cdb → amp` is good to 0.06 %.

## Synthetic machines (`sig::Machine3`)

The test machine is an ADXL345 on the mounting nut: Z is normal to the face and
radial, Y is radial, and X runs along the shaft. Gravity sits mostly on Z, the
sensor noise is 3 mg RMS per axis, and captures are interleaved x,y,z int16 frames
at 3.9 mg/LSB, clipped at ±4095 counts (±16 g). Synchronous components are
specified as **velocity** RMS at multiples of the shaft speed. In most scenarios
that is a 4-pole motor at 1476 rpm (24.6 Hz) with a nominal speed of 1480 rpm ±20 %.

| Scenario | Signature (velocity, mm/s RMS) | Asserted features |
|----------|-------------------------------|-------------------|
| healthy | 1X 0.4 radial | zone A, no harmonics, envelope defect SNR < 10 dB, every field computed |
| unbalance (800 Hz) | 1X 3.5 / 3.0 radial, small 2X, a 2xLF line | 1X ±3 %, 2X/1X < 0.1, axial/radial < 0.3, zone C, p-p displacement, 2xLF resolved |
| parallel misalignment | radial 2X > 1X | 2X/1X > 1.2, low axial, 2-3 harmonics |
| angular misalignment | axial 1X + 2X | axial/radial 1X > 1.2, axial 2X/1X > 0.5; the ISO overall uses radial axes only |
| bent shaft | axial 1X dominant | axial/radial 1X > 1.4, axial 2X/1X < 0.25 |
| looseness | 1X…6X + 0.5X, 1.5X, 2.5X, 3.5X | ≥ 4 harmonics and ≥ 3 half-harmonics above 20 % of 1X and 3x floor |
| outer race | 6205 BPFO impacts (88.2 Hz) ringing a 1 kHz / 280 Hz resonance | BPFO envelope SNR > 12 dB with ≥ 2 harmonics, BPFI ≥ 15 dB lower, envelope top line at BPFO, impulsive waveform |
| inner race | BPFI impacts (133.2 Hz) modulated at 1X | BPFI SNR > 12 dB, ±1X sidebands > 6 dB, 1X envelope line, BPFO ≥ 15 dB lower |

The bearing cases run at 3200 Hz, with the resonance in a custom envelope band, and
at the I2C default of 800 Hz with the default band (clamped to 150…360 Hz). The
speed estimator tests cover harmonic series in noise (±0.5 %), a strong 2xLF line
that must not be taken for the shaft, a missing fundamental, a wrong hint (the
fallback gives lower confidence), noise only (no speed) and an acoustic tonal comb.

Signals are seeded, so every run and every compiler produces the same numbers. The
`.` note lines in the report print the measured values next to the expected ones.

## Robustness campaign (`test_e2e_robustness.cpp`)

`e2e_robustness_800hz` and `e2e_robustness_3200hz` run the complete chain
(`VibrationAnalyzer` + `AcousticAnalyzer` + `Diagnoser`, configs from
`makeAnalysisConfig()` on registry-default `Settings`) on randomised machines: 5 healthy
variants, 16 faults and 3 accelerometer-only bearing cases, each 20 times per sample
rate (800 Hz x 2048 and 3200 Hz x 4096, external mic 32 kHz x 8192). Every realisation
draws the speed (1400-1550 rpm), fault amplitudes (+/-30 %), background, noise levels,
resonances and phases. The tests assert a detection rate of at least 90 % for every
detectable fault, and no WARNING (WATCH in at most 5 % of runs) on the healthy machines.
Rows marked `[limit]` document sensor limits and are not asserted. The models, criteria
and the measured table are in `docs/diagnostics.md`, section 10.

| Variable | Effect |
|----------|--------|
| `MM_E2E_N=100` | realisations per scenario (default 20; 100 takes about 20 s) |
| `MM_E2E_DUMP=rub` | print every run of the scenarios whose name contains `rub` |
| `MM_E2E_DUMP=*` | print every miss and every healthy WATCH/WARNING |
| `MM_E2E_SPEC=1` | with a dump: also the first 40 bins of both envelope spectra |

## Writing a test

```cpp
#include "TestHarness.h"
#include "SignalGen.h"
#include "src/analysis/VibrationAnalyzer.h"

MM_TEST(vib_my_fault) {                       // name prefix = area (dsp_, vib_, speed_ ...)
  sig::Machine3 m(3200.0f, 4096, 24.6f);
  mmtest::Rng rng(1);
  m.gravity(0, 0, 1).noise(0.003f, rng).order(2 /*Z*/, 1.0f, 3.5f);
  const std::vector<int16_t> q = m.capture();
  mm::VibrationResult r;
  mm::VibrationAnalyzer va;
  CHECK(va.analyze(mm::SENSOR_ADXL, q.data(), 4096, 7, 3200.0f, 0.0039f, 4095,
                   mm::defaultAnalysisConfig(), 1, 0, r));
  CHECK_REL(r.axis[2].orders[mm::ORD_1X], 3.5, 0.03);
  mmtest::note("1X = %.3f mm/s", r.axis[2].orders[mm::ORD_1X]);
}
```

Assert physical features with tolerances that the physics justifies. Add a `note()`
with the measured value, so that a near miss is easy to judge. Every new diagnosis
rule needs a synthetic scenario (see `CONTRIBUTING.md`).
