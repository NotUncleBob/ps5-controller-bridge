#!/bin/bash
# Builds rp against chiaki-ng's library at a fixed commit and installs it (default /usr/local/bin/rp).
# Needs: a C toolchain, cmake, git, pkg-config, FFmpeg (avcodec, swscale, avutil), Opus, OpenSSL, protobuf + its
# Python module, and Tesseract (runtime, for OCR). Usage: rp/build.sh [install dir]
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
dest=${1:-/usr/local/bin}
CHIAKI_COMMIT=${CHIAKI_COMMIT:-43728af2e639fecb8a7af1cd68c29820a40de973}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
git init -q "$work/chiaki"
git -C "$work/chiaki" remote add origin https://github.com/streetpea/chiaki-ng.git
git -C "$work/chiaki" fetch -q --depth 1 origin "$CHIAKI_COMMIT"
git -C "$work/chiaki" checkout -q FETCH_HEAD
git -C "$work/chiaki" submodule update -q --init --depth 1 third-party/nanopb third-party/jerasure third-party/gf-complete
cmake -S "$here" -B "$work/build" -DCHIAKI_NG="$work/chiaki" -DCMAKE_BUILD_TYPE=Release -Dnanopb_BUILD_GENERATOR=OFF
make -C "$work/build" -j"$(nproc)" rp rp_unit rp_title_unit rp_row_unit rp_home_tab_unit rp_home_name_unit
"$work/build/rp_unit"
"$work/build/rp_title_unit"
"$work/build/rp_row_unit"
"$work/build/rp_home_tab_unit"
"$work/build/rp_home_name_unit"
install -m 755 "$work/build/rp" "$dest/rp"
echo "rp installed in $dest"
