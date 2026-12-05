#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJ="$ROOT/android/VeecoMobile"

# Auto-locate Android SDK
if [ -z "${ANDROID_HOME:-}" ]; then
  for cand in "$HOME/development/android-sdk" "$HOME/Library/Android/sdk" "/opt/homebrew/share/android-commandlinetools"; do
    if [ -d "$cand" ]; then
      export ANDROID_HOME="$cand"
      break
    fi
  done
fi

if [ -z "${ANDROID_HOME:-}" ] || [ ! -d "$ANDROID_HOME" ]; then
  echo "Android SDK not found. Please set ANDROID_HOME." >&2
  exit 1
fi

printf "sdk.dir=%s\n" "$ANDROID_HOME" > "$PROJ/local.properties"

CMD="${1:-debug}"
cd "$PROJ"

case "$CMD" in
  debug)
    ./gradlew :app:assembleDebug
    APK="$PROJ/app/build/outputs/apk/debug/app-debug.apk"
    echo "Debug APK ready: $APK"
    ;;
  release)
    ./gradlew :app:assembleRelease
    APK="$PROJ/app/build/outputs/apk/release/app-release-unsigned.apk"
    echo "Release APK ready: $APK"
    ;;
  install)
    ./gradlew :app:assembleDebug
    APK="$PROJ/app/build/outputs/apk/debug/app-debug.apk"
    "$ANDROID_HOME/platform-tools/adb" install -r "$APK"
    echo "Installed $APK"
    ;;
  *)
    echo "Usage: $0 [debug|release|install]" >&2
    exit 2
    ;;
esac
