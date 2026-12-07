// =============================================================================
//  MachineMedic - host unit-test harness (no external dependencies)
//
//  Every test file just includes this header and defines tests with MM_TEST;
//  tests self-register and test_main.cpp runs them all.
//
//    MM_TEST(fft_sine_amplitude) {
//      ...
//      CHECK_REL(amp, 1.0f, 0.01f);
//    }
//
//  Build: run_tests.sh (g++/clang++) or run_tests.bat (MSVC).  The build
//  compiles firmware/MachineMedic/src/dsp/*.cpp + src/analysis/*.cpp and every
//  firmware/tests/*.cpp file, with -I firmware/MachineMedic.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#pragma once
#include <cmath>
#include <cstdio>
#include <cstdint>
#include <vector>

namespace mmtest {

struct TestCase {
  const char* name;
  void (*fn)();
};

std::vector<TestCase>& registry();

struct Registrar {
  Registrar(const char* name, void (*fn)()) { registry().push_back({name, fn}); }
};

extern int g_checks;
extern int g_failures;
extern const char* g_current;

void fail(const char* file, int line, const char* expr, const char* detail);
void note(const char* fmt, ...);   // informational line inside the report

// Deterministic PRNG (xorshift32) + Gaussian (Box-Muller) for reproducible signals
struct Rng {
  uint32_t s;
  explicit Rng(uint32_t seed = 0x12345678u) : s(seed ? seed : 1u) {}
  uint32_t next() { s ^= s << 13; s ^= s >> 17; s ^= s << 5; return s; }
  float uniform() { return (next() >> 8) * (1.0f / 16777216.0f); }      // [0,1)
  float gauss() {
    float u1 = uniform(); if (u1 < 1e-7f) u1 = 1e-7f;
    float u2 = uniform();
    return std::sqrt(-2.0f * std::log(u1)) * std::cos(6.28318530718f * u2);
  }
};

} // namespace mmtest

#define MM_TEST(name)                                                   \
  static void name();                                                   \
  static mmtest::Registrar name##_registrar(#name, &name);             \
  static void name()

#define CHECK(cond)                                                     \
  do { ++mmtest::g_checks;                                              \
       if (!(cond)) mmtest::fail(__FILE__, __LINE__, #cond, ""); } while (0)

#define CHECK_MSG(cond, msg)                                            \
  do { ++mmtest::g_checks;                                              \
       if (!(cond)) mmtest::fail(__FILE__, __LINE__, #cond, (msg)); } while (0)

#define CHECK_NEAR(a, b, tol)                                           \
  do { ++mmtest::g_checks; double _a = (double)(a), _b = (double)(b);   \
       if (!(std::fabs(_a - _b) <= (double)(tol))) {                    \
         char _m[160]; std::snprintf(_m, sizeof _m,                     \
           "got %.6g expected %.6g (tol %.3g)", _a, _b, (double)(tol)); \
         mmtest::fail(__FILE__, __LINE__, #a " ~ " #b, _m); } } while (0)

#define CHECK_REL(a, b, rel)                                            \
  do { ++mmtest::g_checks; double _a = (double)(a), _b = (double)(b);   \
       double _t = std::fabs(_b) * (double)(rel);                       \
       if (!(std::fabs(_a - _b) <= _t)) {                               \
         char _m[160]; std::snprintf(_m, sizeof _m,                     \
           "got %.6g expected %.6g (rel %.3g)", _a, _b, (double)(rel)); \
         mmtest::fail(__FILE__, __LINE__, #a " ~ " #b, _m); } } while (0)
