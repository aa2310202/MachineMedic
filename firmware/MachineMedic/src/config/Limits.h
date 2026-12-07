// =============================================================================
//  MachineMedic - Limits.h
//  Buffer sizes, RAM budget and flash layout.  Pure C++ (no Arduino include)
//  so the DSP/analysis engine can be compiled and unit-tested on a PC.
//  nRF52840: 256 KB RAM (mbed OS + BLE stack + 32 KB main stack ~= 72 KB).
//  Tune here if the linker reports a RAM overflow.
//
//  Budget rule: the linker's "Global variables" figure must stay <= ~219 KB,
//  leaving >= ~43 KB for the heap (ArduinoBLE thread stack + GATT objects,
//  mbed driver objects, U8g2, the PDM library's two halves) and the 1 KB
//  interrupt stack.  The full table is in docs/architecture.md ("Memory
//  budget").
//
//  v1.0 sizing decisions (each one keeps the default configuration intact):
//   * MM_FFT_MAX_N 4096 (was 8192): no firmware path runs an FFT longer than
//     4096 points (ADXL record <= 4096, audio segment <= 4096); the vibration
//     envelope builds its base band in place over the spectrum, so 4096
//     floats of work buffer A are enough.  Saves 16 KB of workA plus 4 KB of
//     sine table (which now lives in flash anyway).
//   * MM_AUDIO_ARENA_N 12288 (was 16384, then 8192): the external mic - the
//     better acoustic channel (mic module close to the machine, 32 kHz) - has
//     priority.  With both mics on it gets min(xmic.n, 8192) at the start of
//     the arena and the onboard PDM mic min(pdm.n, the rest); one mic alone
//     may use all 12288 samples (0.38 s at 32 kHz, 0.77 s at 16 kHz).  The
//     defaults xmic.n 8192 + pdm.n 4096 fill it exactly; larger requests are
//     clamped by Acquisition.  Part of the extra 8 KB is paid back by the bump
//     test, which records no audio and keeps its 4 KB spectrum average in the
//     arena (Acquisition::borrowAudioArena()); the BLE TX ring is 6 KB.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once

#define MM_ACC_MAX_N          4096    // ADXL samples per axis per capture (power of 2)
#define MM_IMU_MAX_N          1024    // onboard IMU samples per axis per capture
#define MM_AUDIO_ARENA_N      12288   // int16 samples shared by PDM + external mic
                                      // (one mic -> up to 12288; both -> ext mic first)
#define MM_AUDIO_XMIC_SHARE_N 8192    // ext mic maximum while the PDM mic records too
#define MM_FFT_MAX_N          4096    // largest FFT, real (work buffer A = N floats; also the
                                      // angular resolution of the flash sine table)
#define MM_AUDIO_FFT_MAX_N    4096    // largest audio FFT segment (Welch averaging)
#define MM_ACC_MAX_BINS       (MM_ACC_MAX_N / 2 + 1)
#define MM_IMU_MAX_BINS       (MM_IMU_MAX_N / 2 + 1)
#define MM_AUDIO_MAX_BINS     (MM_AUDIO_FFT_MAX_N / 2 + 1)
#define MM_ENV_MAX_N          2048    // envelope time samples after decimation
#define MM_ENV_MAX_BINS       (MM_ENV_MAX_N / 2 + 1)
#define MM_WORKB_N            ((MM_AUDIO_MAX_BINS > MM_ENV_MAX_N) ? MM_AUDIO_MAX_BINS : MM_ENV_MAX_N)

// Flash storage: top 64 KB of the 1 MB flash (sketch must end below it)
#define MM_FLASH_REGION_START 0x000F0000UL
#define MM_FLASH_REGION_SIZE  0x00010000UL
#define MM_FLASH_PAGE         4096UL
