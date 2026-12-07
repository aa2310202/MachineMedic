#!/usr/bin/env sh
# =============================================================================
#  MachineMedic - firmware/tests/ui_snapshots/build.sh
#  Builds the OLED / TFT snapshot program with g++/clang (Linux/macOS), runs
#  it twice (OLED, then the 1.44" TFT) and converts the frames to PNG
#  (Python 3 + Pillow).
#  Usage: ./build.sh [--docs]      (--docs refreshes docs/images/oled and docs/images/tft)
#  Environment: U8G2_SRC (U8g2 library src folder, default
#  ~/Arduino/libraries/U8g2/src), MM_BUILD_DIR (default firmware/tests/out/
#  ui_snapshots), CC / CXX / AR / PYTHON.
#
#  SPDX-License-Identifier: MIT
# =============================================================================
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
FW=$(cd "$HERE/../.." && pwd)
ROOT=$(cd "$FW/.." && pwd)
U8G2_SRC=${U8G2_SRC:-"$HOME/Arduino/libraries/U8g2/src"}
OUT=${MM_BUILD_DIR:-"$FW/tests/out/ui_snapshots"}
CC=${CC:-cc}
CXX=${CXX:-c++}
AR=${AR:-ar}
PY=${PYTHON:-python3}
[ -f "$U8G2_SRC/U8g2lib.h" ] || { echo "U8g2 not found in $U8G2_SRC - set U8G2_SRC"; exit 2; }
mkdir -p "$OUT/u8g2" "$OUT/pbm" "$OUT/ppm"
if [ ! -f "$OUT/u8g2/libu8g2.a" ]; then
  echo "Compiling U8g2 ..."
  for f in "$U8G2_SRC"/clib/*.c; do
    "$CC" -c -O1 -w -DARDUINO=10819 -I"$U8G2_SRC" "$f" -o "$OUT/u8g2/$(basename "$f" .c).o"
  done
  "$AR" rcs "$OUT/u8g2/libu8g2.a" "$OUT"/u8g2/*.o
fi
SRC="$FW/MachineMedic/src"
echo "Building ui_snapshots ..."
"$CXX" -std=c++14 -O1 -Wall -Wno-date-time -DARDUINO=10819 -I"$HERE/shim" -I"$U8G2_SRC" \
  "$SRC"/ui/*.cpp "$SRC/drivers/Display.cpp" "$SRC/core/Settings.cpp" "$SRC/core/SettingsRecord.cpp" \
  "$SRC"/analysis/*.cpp "$SRC"/dsp/*.cpp "$HERE/host_fakes.cpp" "$HERE/snapshots.cpp" \
  "$OUT/u8g2/libu8g2.a" -lm -o "$OUT/ui_snapshots"
"$OUT/ui_snapshots" "$OUT/pbm"
"$OUT/ui_snapshots" "$OUT/ppm" --tft
if [ "${1:-}" = "--docs" ]; then
  "$PY" "$HERE/make_png.py" "$OUT/pbm" "$OUT/png" --docs "$ROOT/docs/images/oled"
  "$PY" "$HERE/make_png.py" "$OUT/ppm" "$OUT/png_tft" --docs "$ROOT/docs/images/tft"
else
  "$PY" "$HERE/make_png.py" "$OUT/pbm" "$OUT/png"
  "$PY" "$HERE/make_png.py" "$OUT/ppm" "$OUT/png_tft"
fi
