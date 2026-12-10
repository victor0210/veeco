#!/usr/bin/env bash
set -euo pipefail

if [ "$(uname -s)" != "Darwin" ]; then
  echo "[macos-fullscreen-edge] Skipping native addon build on non-Darwin host ($(uname -s))."
  exit 0
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ELECTRON_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
SRC="$ELECTRON_DIR/native/macos_fullscreen_edge.mm"
OUT="$ELECTRON_DIR/native/macos_fullscreen_edge.node"

TARGET_ARCH="universal"
for ((i=1; i<=$#; i++)); do
  arg="${!i}"
  if [ "$arg" = "--arch" ]; then
    next_idx=$((i + 1))
    TARGET_ARCH="${!next_idx:-$TARGET_ARCH}"
  elif [[ "$arg" == --arch=* ]]; then
    TARGET_ARCH="${arg#--arch=}"
  fi
done

ARCH_FLAGS=()
case "$TARGET_ARCH" in
  universal|all) ARCH_FLAGS=(-arch arm64 -arch x86_64) ;;
  arm64|aarch64) ARCH_FLAGS=(-arch arm64) ;;
  x64|x86_64) ARCH_FLAGS=(-arch x86_64) ;;
  *)
    echo "[macos-fullscreen-edge] Unsupported arch: $TARGET_ARCH" >&2
    exit 1
    ;;
esac

NODE_BIN="${NODE:-$(command -v node || true)}"
NODE_INCLUDE=""
if [ -n "$NODE_BIN" ]; then
  CAND="$(dirname "$NODE_BIN")/../include/node"
  if [ -f "$CAND/node_api.h" ]; then
    NODE_INCLUDE="$(cd "$CAND" && pwd)"
  fi
fi

if [ -z "$NODE_INCLUDE" ]; then
  for cand in /usr/local/include/node /opt/homebrew/include/node; do
    if [ -f "$cand/node_api.h" ]; then
      NODE_INCLUDE="$cand"
      break
    fi
  done
fi

if [ -z "$NODE_INCLUDE" ]; then
  echo "[macos-fullscreen-edge] Could not locate node_api.h; skipping native build." >&2
  exit 1
fi

TMP_OUT="${OUT}.tmp.$$"
trap 'rm -f "$TMP_OUT"' EXIT

clang++ \
  -std=c++17 \
  -ObjC++ \
  -fobjc-arc \
  -O2 \
  "${ARCH_FLAGS[@]}" \
  -mmacosx-version-min=13.0 \
  -DNAPI_VERSION=8 \
  -I"$NODE_INCLUDE" \
  -bundle \
  -undefined dynamic_lookup \
  -framework AppKit \
  -framework Foundation \
  "$SRC" \
  -o "$TMP_OUT"

mv -f "$TMP_OUT" "$OUT"
echo "[macos-fullscreen-edge] Built $OUT ($TARGET_ARCH)"
