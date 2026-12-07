#!/usr/bin/env bash
# =============================================================================
#  MachineMedic - firmware/tests/comms_golden/build.sh
#  Builds the golden-frame generator with g++ or clang++ (Linux, macOS,
#  MSYS2), runs it and writes the golden frames + expected.json (README.md).
#
#  Usage:  bash build.sh [output dir]      default: firmware/tests/comms_golden/frames
#  Env:    CXX           compiler (default: g++, else clang++)
#          CXXFLAGS      extra flags (e.g. -fsanitize=address,undefined -g)
#          MM_BUILD_DIR  binary folder (default firmware/tests/out/comms_golden, git-ignored)
#  Exit code: 0 = built, every self-check passed, files written.
#
#  SPDX-License-Identifier: MIT
# =============================================================================
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fw="$(cd "$here/../.." && pwd)"
root="$(cd "$fw/.." && pwd)"
out="${MM_BUILD_DIR:-$fw/tests/out/comms_golden}"
dest="${1:-$here/frames}"

cxx="${CXX:-}"
if [ -z "$cxx" ]; then
  if command -v g++ >/dev/null 2>&1; then cxx=g++
  elif command -v clang++ >/dev/null 2>&1; then cxx=clang++
  else echo "build.sh: no C++ compiler found (install g++ or clang++, or set CXX)" >&2; exit 2
  fi
fi

src="$fw/MachineMedic/src"
shopt -s nullglob
# The comms layer, the settings registry and the analysis/DSP tables are the
# firmware sources; only the transports and App / Acquisition / storage /
# Power are host stand-ins (host_*.cpp).
srcs=("$here/golden.cpp" "$here/host_links.cpp" "$here/host_fakes.cpp"
      "$src/comms/Comms.cpp" "$src/comms/Commands.cpp" "$src/comms/Payloads.cpp"
      "$src/comms/JsonWriter.cpp" "$src/comms/Protocol.cpp" "$src/core/Settings.cpp"
      "$src"/analysis/*.cpp "$src"/dsp/*.cpp)
mkdir -p "$out" "$dest"
echo "Building golden with $cxx -> $out/golden"
# -Wno-date-time: __DATE__/__TIME__ are intended (the "build" field) and
# golden.cpp normalises them; some clang builds make -Wdate-time an error.
# shellcheck disable=SC2086
"$cxx" -std=c++14 -O1 -Wall -Wno-unused-parameter -Wno-date-time -D_USE_MATH_DEFINES ${CXXFLAGS:-} \
  -I "$here/shim" -I "$fw/MachineMedic" -I "$here" "${srcs[@]}" -o "$out/golden" -lm

"$out/golden" "$dest"
