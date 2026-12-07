#!/usr/bin/env bash
# =============================================================================
#  MachineMedic - run_tests.sh
#  Builds and runs the host unit tests with g++ or clang++ (Linux, macOS,
#  MSYS2/MinGW).  The test binary is made of
#    firmware/MachineMedic/src/dsp/*.cpp       (DSP primitives)
#    firmware/MachineMedic/src/analysis/*.cpp  (analysis + diagnosis engine)
#    firmware/MachineMedic/src/core/SettingsRecord.cpp  (settings records, migration)
#    firmware/tests/*.cpp                      (harness, signal generator, tests)
#  ui_snapshots/ is a separate tool and is not part of it.
#
#  Usage:  bash run_tests.sh [runner args]   e.g.  bash run_tests.sh -q vib_ speed_
#          (runner args: -l list, -q quiet, substrings select tests)
#  Env:    CXX           compiler (default: g++, else clang++)
#          CXXFLAGS      extra flags (e.g. -fsanitize=address,undefined -g)
#          MM_BUILD_DIR  output directory (default: firmware/tests/out, git-ignored)
#  Exit code: that of the runner (0 = all passed).
#
#  SPDX-License-Identifier: MIT
# =============================================================================
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fw="$(cd "$here/.." && pwd)"
out="${MM_BUILD_DIR:-$here/out}"

cxx="${CXX:-}"
if [ -z "$cxx" ]; then
  if command -v g++ >/dev/null 2>&1; then
    cxx=g++
  elif command -v clang++ >/dev/null 2>&1; then
    cxx=clang++
  else
    echo "run_tests.sh: no C++ compiler found (install g++ or clang++, or set CXX)" >&2
    exit 2
  fi
fi

shopt -s nullglob
srcs=("$fw"/MachineMedic/src/dsp/*.cpp "$fw"/MachineMedic/src/analysis/*.cpp
      "$fw"/MachineMedic/src/core/SettingsRecord.cpp "$here"/*.cpp)
mkdir -p "$out"

# Same language level as the firmware (gnu++14); float-only code, so no
# -ffast-math (NaN checks must survive).  Warnings on, not fatal.
echo "Building ${#srcs[@]} source files with $cxx -> $out/mm_tests"
# shellcheck disable=SC2086
"$cxx" -std=c++14 -O2 -g -Wall -Wextra -Wno-unused-parameter ${CXXFLAGS:-} \
  -I "$fw/MachineMedic" -I "$here" "${srcs[@]}" -o "$out/mm_tests" -lm

"$out/mm_tests" "$@"
