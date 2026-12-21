#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
P2P_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
REPO_ROOT="$(cd "$P2P_DIR/.." && pwd)"

DATA_ROOT="${VEECO_DATA_ROOT:-$REPO_ROOT/.runtime}"
MAC_BIN_DIR="$DATA_ROOT/bin"
IOS_VENDOR_DIR="$REPO_ROOT/ios/VeecoMobile/Vendor"

mkdir -p "$MAC_BIN_DIR" "$IOS_VENDOR_DIR"

echo "[veeco-p2p] Building macOS sidecar binary (veeco-p2p-helper)..."
cargo build --manifest-path "$P2P_DIR/Cargo.toml" --release --bin veeco-p2p-helper
cp "$P2P_DIR/target/release/veeco-p2p-helper" "$MAC_BIN_DIR/veeco-p2p-helper"
chmod 755 "$MAC_BIN_DIR/veeco-p2p-helper"
ls -lh "$MAC_BIN_DIR/veeco-p2p-helper"

echo "[veeco-p2p] Building iOS arm64 static library (libveeco_p2p.a)..."
export DEVELOPER_DIR="${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer}"
export IPHONEOS_DEPLOYMENT_TARGET="${IPHONEOS_DEPLOYMENT_TARGET:-17.0}"
cargo build --manifest-path "$P2P_DIR/Cargo.toml" --release --target aarch64-apple-ios --lib
cp "$P2P_DIR/target/aarch64-apple-ios/release/libveeco_p2p.a" "$IOS_VENDOR_DIR/libveeco_p2p.a"
ls -lh "$IOS_VENDOR_DIR/libveeco_p2p.a"

echo "[veeco-p2p] Build complete."
