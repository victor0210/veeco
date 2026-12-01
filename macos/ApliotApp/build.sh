#!/usr/bin/env bash
set -eu

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "${HERE}/../.." && pwd)"
BUILD_DIR="${ROOT}/macos/build"
APP_DIR="${BUILD_DIR}/Veeco.app"
CONTENTS="${APP_DIR}/Contents"
MACOS_DIR="${CONTENTS}/MacOS"
RES_DIR="${CONTENTS}/Resources"
APP_ICON_SRC="${HERE}/Resources/AppIcon.icns"

rm -rf "${APP_DIR}" "${BUILD_DIR}/Veeto.app" "${BUILD_DIR}/Apliot.app"
mkdir -p "${MACOS_DIR}" "${RES_DIR}"

echo "[1/4] Compiling Veeco.app (arm64 macOS Swift)..."
swiftc -O \
  -framework AppKit \
  -framework WebKit \
  -framework Quartz \
  -framework UserNotifications \
  "${HERE}/Sources/PathGuard.swift" \
  "${HERE}/Sources/BackendSupervisor.swift" \
  "${HERE}/Sources/QuickLookController.swift" \
  "${HERE}/Sources/NotchPetController.swift" \
  "${HERE}/Sources/EmbeddedBrowserController.swift" \
  "${HERE}/Sources/NativeBridge.swift" \
  "${HERE}/Sources/AppDelegate.swift" \
  "${HERE}/Sources/main.swift" \
  -o "${MACOS_DIR}/Veeco"

echo "[2/4] Installing AppIcon.icns & copying Info.plist..."
if [ ! -f "${APP_ICON_SRC}" ]; then
  echo "Missing ${APP_ICON_SRC}" >&2
  exit 1
fi
cp "${HERE}/Info.plist" "${CONTENTS}/Info.plist"
cp "${APP_ICON_SRC}" "${RES_DIR}/AppIcon.icns"

echo "[3/4] Ad-hoc signing Veeco.app..."
codesign --force --deep --sign - "${APP_DIR}"

echo "[4/4] Verifying bundle signature..."
codesign --verify --deep --strict "${APP_DIR}"
echo "Built & verified: ${APP_DIR}"
