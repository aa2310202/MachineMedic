// =============================================================================
//  MachineMedic - test_main.cpp
//  Runner for the host unit tests (see TestHarness.h).  Every test file
//  registers its cases with MM_TEST(); this file owns the registry and the
//  counters, runs the selected tests and prints a PASS/FAIL report.
//
//  Usage:  mm_tests [-l] [-q] [filter ...]
//    -l       list the registered tests and exit
//    -q       quiet: hide note() lines of passing tests
//    filter   run only tests whose name contains one of the substrings
//  Exit code: 0 = all selected tests passed, 1 = at least one failure,
//             2 = nothing matched the filters.
//
//  SPDX-License-Identifier: MIT
// =============================================================================
#include "TestHarness.h"
#include <algorithm>
#include <chrono>
#include <cstdarg>
#include <cstring>
#include <string>

namespace mmtest {

std::vector<TestCase>& registry() {
  // Function-local static: safe to use from the static Registrar objects of
  // other translation units regardless of their initialisation order.
  static std::vector<TestCase> r;
  return r;
}

int g_checks = 0;
int g_failures = 0;
const char* g_current = "";

namespace {
// Notes are buffered per test so that a quiet run can drop them for passing
// tests but still show them (they usually explain the numbers) for failures.
std::vector<std::string> s_lines;
int s_testFailures = 0;

const char* baseName(const char* path) {
  const char* b = path;
  for (const char* p = path; *p; ++p)
    if (*p == '/' || *p == '\\') b = p + 1;
  return b;
}
} // namespace

void fail(const char* file, int line, const char* expr, const char* detail) {
  ++g_failures;
  ++s_testFailures;
  char buf[512];
  std::snprintf(buf, sizeof buf, "    FAIL %s:%d: %s%s%s", baseName(file), line, expr,
                (detail && *detail) ? "  -- " : "", detail ? detail : "");
  s_lines.push_back(buf);
}

void note(const char* fmt, ...) {
  char buf[512];
  va_list ap;
  va_start(ap, fmt);
  std::vsnprintf(buf, sizeof buf, fmt, ap);
  va_end(ap);
  s_lines.push_back(std::string("    . ") + buf);
}

} // namespace mmtest

int main(int argc, char** argv) {
  using namespace mmtest;
  bool list = false, quiet = false;
  std::vector<std::string> filters;
  for (int i = 1; i < argc; ++i) {
    if (!std::strcmp(argv[i], "-l")) list = true;
    else if (!std::strcmp(argv[i], "-q")) quiet = true;
    else filters.push_back(argv[i]);
  }

  // Registration order depends on the link order of the translation units;
  // sort by name so the report is identical on every compiler.
  std::vector<TestCase> tests = registry();
  std::sort(tests.begin(), tests.end(), [](const TestCase& a, const TestCase& b) {
    return std::strcmp(a.name, b.name) < 0;
  });

  if (list) {
    for (const TestCase& t : tests) std::printf("%s\n", t.name);
    return 0;
  }

  int run = 0, passed = 0;
  std::vector<std::string> failedNames;
  const auto t0 = std::chrono::steady_clock::now();

  for (const TestCase& t : tests) {
    if (!filters.empty()) {
      bool match = false;
      for (const std::string& f : filters)
        if (std::strstr(t.name, f.c_str())) { match = true; break; }
      if (!match) continue;
    }
    ++run;
    g_current = t.name;
    s_lines.clear();
    s_testFailures = 0;
    const int checksBefore = g_checks;
    const auto a = std::chrono::steady_clock::now();
    t.fn();
    const double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - a).count();
    const int checks = g_checks - checksBefore;
    const bool ok = (s_testFailures == 0);
    if (ok) ++passed; else failedNames.push_back(t.name);
    std::printf("[%s] %-44s %4d checks %8.1f ms\n", ok ? " PASS " : "*FAIL*", t.name, checks, ms);
    if (!ok || !quiet)
      for (const std::string& l : s_lines) std::printf("%s\n", l.c_str());
    std::fflush(stdout);
  }
  g_current = "";

  const double totalMs =
      std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
  std::printf("\n==============================================================\n");
  if (run == 0) {
    std::printf("No test matched the filter(s).\n");
    return 2;
  }
  std::printf("%d test(s) run, %d passed, %d failed; %d checks, %d failed check(s); %.0f ms\n",
              run, passed, run - passed, g_checks, g_failures, totalMs);
  if (!failedNames.empty()) {
    std::printf("Failed tests:\n");
    for (const std::string& n : failedNames) std::printf("  %s\n", n.c_str());
    std::printf("RESULT: FAIL\n");
    return 1;
  }
  std::printf("RESULT: PASS\n");
  return 0;
}
