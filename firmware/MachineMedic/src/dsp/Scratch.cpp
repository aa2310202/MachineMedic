// =============================================================================
//  MachineMedic - Scratch.cpp
//  The two shared DSP work buffers (static, 24 KB together).  The analyzers
//  run one after another from the main loop, so a single pair of buffers is
//  enough; each analyze() call borrows them for its own duration only and
//  never expects their content to survive into the next call.
//
//  workA: MM_FFT_MAX_N floats (16 KB) - FFT input/output and spectra
//  workB: MM_WORKB_N  floats ( 8 KB) - envelope time signal, Welch
//         accumulator, median/sort scratch
//
//  Outside an analysis the buffers hold nothing, so the audio drivers also
//  use workB for their raw-stream buffers while a PDM / external-mic stream
//  runs - the PDM ring the first 4 KB, the SAADC ping-pong the second 4 KB
//  (drivers/AudioStreamBuf.h) - App never analyses during a stream
//  (MODE_STREAM owns the acquisition).
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "Dsp.h"

namespace mm {
namespace dsp {

// Sizing rules the analyzers rely on (see config/Limits.h):
static_assert(MM_ACC_MAX_N <= MM_FFT_MAX_N, "workA must hold the longest vibration record");
static_assert(MM_AUDIO_FFT_MAX_N <= MM_FFT_MAX_N, "workA must hold the longest audio FFT segment");
static_assert(2 * MM_ENV_MAX_N <= MM_FFT_MAX_N, "workA must hold the complex envelope base band");
static_assert(MM_ACC_MAX_BINS <= MM_WORKB_N, "workB must hold one vibration spectrum (speed backup)");

// 8-byte alignment lets the FFT treat (re,im) pairs as naturally aligned
// complex values (LDRD/VLDM friendly on the Cortex-M4F).
alignas(8) static float s_workA[MM_FFT_MAX_N];
alignas(8) static float s_workB[MM_WORKB_N];

float* workA() { return s_workA; }
float* workB() { return s_workB; }

} // namespace dsp
} // namespace mm
